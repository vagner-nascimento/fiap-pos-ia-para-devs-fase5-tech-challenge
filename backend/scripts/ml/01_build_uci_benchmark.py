from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd


BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE = BACKEND_DIR / "datasets" / "ml" / "raw" / "Maternal Health Risk Data Set.csv"
DEFAULT_OUTPUT_DIR = BACKEND_DIR / "datasets" / "ml" / "processed" / "uci_benchmark"

SOURCE_FEATURES = {
    "Age": "age_years",
    "SystolicBP": "systolic_bp_mmhg",
    "DiastolicBP": "diastolic_bp_mmhg",
    "BS": "blood_sugar_mg_dl",
    "BodyTemp": "body_temp_c",
    "HeartRate": "heart_rate_bpm",
}
SOURCE_TARGET = "RiskLevel"
TARGET_LABELS = {
    "low risk": "low",
    "mid risk": "medium",
    "high risk": "high",
}


def _read_source(source_path: Path) -> tuple[pd.DataFrame, list[str]]:
    frame = pd.read_csv(source_path, sep=None, engine="python", skipinitialspace=True)
    frame.columns = [str(column).strip().lstrip("\ufeff").strip() for column in frame.columns]
    required_columns = [*SOURCE_FEATURES, SOURCE_TARGET]
    missing_columns = sorted(set(required_columns) - set(frame.columns))
    if missing_columns:
        raise ValueError(f"UCI CSV is missing required columns: {', '.join(missing_columns)}")

    ignored_columns = [column for column in frame.columns if column not in required_columns]
    frame = frame[required_columns].copy()
    frame.insert(0, "source_row_number", range(2, len(frame) + 2))

    for source_column in SOURCE_FEATURES:
        converted = pd.to_numeric(frame[source_column], errors="coerce")
        invalid_rows = frame.loc[converted.isna(), "source_row_number"].tolist()
        if invalid_rows:
            raise ValueError(
                f"Non-numeric values in {source_column} at CSV rows {invalid_rows[:10]}"
            )
        frame[source_column] = converted

    normalized_targets = frame[SOURCE_TARGET].astype("string").str.strip().str.casefold()
    unknown_labels = sorted(set(normalized_targets.dropna()) - set(TARGET_LABELS))
    if normalized_targets.isna().any() or unknown_labels:
        raise ValueError(
            "Invalid UCI target labels: "
            f"missing={int(normalized_targets.isna().sum())}, unknown={unknown_labels}"
        )
    frame["risk_level"] = normalized_targets.map(TARGET_LABELS)

    frame = frame.rename(columns=SOURCE_FEATURES)
    frame["blood_sugar_mg_dl"] = frame["blood_sugar_mg_dl"] * 18.0182
    frame["body_temp_c"] = (frame["body_temp_c"] - 32.0) * (5.0 / 9.0)
    return frame, ignored_columns


def _class_distribution(frame: pd.DataFrame) -> dict[str, int]:
    return {
        str(label): int(count)
        for label, count in frame["risk_level"].value_counts().sort_index().items()
    }


def _iqr_review_flags(frame: pd.DataFrame) -> pd.DataFrame:
    flags: list[dict[str, Any]] = []
    feature_columns = list(SOURCE_FEATURES.values())
    for feature in feature_columns:
        q1 = frame[feature].quantile(0.25)
        q3 = frame[feature].quantile(0.75)
        iqr = q3 - q1
        if iqr == 0:
            continue
        lower_bound = q1 - 1.5 * iqr
        upper_bound = q3 + 1.5 * iqr
        flagged = frame.loc[
            (frame[feature] < lower_bound) | (frame[feature] > upper_bound),
            ["source_row_numbers", "risk_level", feature],
        ]
        for _, row in flagged.iterrows():
            flags.append(
                {
                    "source_row_numbers": row["source_row_numbers"],
                    "feature": feature,
                    "value": float(row[feature]),
                    "target": row["risk_level"],
                    "iqr_lower_bound": float(lower_bound),
                    "iqr_upper_bound": float(upper_bound),
                    "action": "review_only",
                }
            )
    return pd.DataFrame(flags)


def build_uci_benchmark(source_path: Path, output_dir: Path) -> dict[str, Any]:
    frame, ignored_columns = _read_source(source_path)
    features = list(SOURCE_FEATURES.values())
    clean_records = []
    conflict_records = []
    conflict_group_count = 0

    for _, group in frame.groupby(features, dropna=False, sort=False):
        labels = sorted(group["risk_level"].unique().tolist())
        source_rows = ",".join(str(value) for value in group["source_row_number"].tolist())
        if len(labels) > 1:
            conflict_group_count += 1
            for _, row in group.iterrows():
                conflict_records.append(
                    {
                        **{feature: row[feature] for feature in features},
                        "risk_level": row["risk_level"],
                        "source_row_number": int(row["source_row_number"]),
                        "feature_group_labels": "|".join(labels),
                        "exclusion_reason": "Identical predictor values have conflicting target labels.",
                    }
                )
            continue

        row = group.iloc[0]
        clean_records.append(
            {
                **{feature: float(row[feature]) for feature in features},
                "risk_level": labels[0],
                "source_row_numbers": source_rows,
                "source_row_count": int(len(group)),
            }
        )

    clean = pd.DataFrame(clean_records)
    conflicts = pd.DataFrame(conflict_records)
    if clean.empty:
        raise ValueError("No unambiguous records remain after grouping predictor values.")

    output_dir.mkdir(parents=True, exist_ok=True)
    clean.to_csv(output_dir / "uci_benchmark.csv", index=False)
    conflicts.to_csv(output_dir / "quarantined_conflicting_labels.csv", index=False)
    _iqr_review_flags(clean).to_csv(output_dir / "iqr_review_flags.csv", index=False)

    manifest = {
        "source_file": source_path.name,
        "source_sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
        "raw_row_count": int(len(frame)),
        "raw_class_distribution": _class_distribution(frame),
        "unambiguous_unique_feature_rows": int(len(clean)),
        "prepared_class_distribution": _class_distribution(clean),
        "quarantined_conflicting_rows": int(len(conflicts)),
        "quarantined_conflicting_feature_groups": conflict_group_count,
        "ignored_source_columns": ignored_columns,
        "feature_columns": features,
        "target_column": "risk_level",
        "unit_conversions": {
            "blood_sugar_mg_dl": "BS assumed mmol/L; multiply by 18.0182.",
            "body_temp_c": "BodyTemp assumed Fahrenheit; (value - 32) * 5 / 9.",
        },
        "duplicate_policy": (
            "Collapse repeated rows with identical predictors and the same label. "
            "Quarantine all rows in a predictor group when labels conflict."
        ),
        "iqr_policy": "Statistical outliers are recorded for review and are not removed automatically.",
        "training_status": "exploratory benchmark; not clinically validated",
    }
    (output_dir / "preparation_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build a conservative, deduplicated UCI benchmark without merging other sources."
    )
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    manifest = build_uci_benchmark(args.source, args.output_dir)
    print(
        f"Prepared {manifest['unambiguous_unique_feature_rows']} unambiguous rows; "
        f"quarantined {manifest['quarantined_conflicting_rows']} conflicting rows. "
        f"Outputs: {args.output_dir}"
    )


if __name__ == "__main__":
    main()
