from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns


BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_RAW_DIR = BACKEND_DIR / "datasets" / "ml" / "raw"
DEFAULT_REPORT_DIR = BACKEND_DIR / "datasets" / "ml" / "reports" / "eda"
TARGET_PRIORITY = ("risklevel", "status")
TARGET_DERIVED_HEADERS = {"risklevelencoded"}
IDENTIFIER_HEADERS = {"id", "patientid", "name"}


def normalize_header(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", header.casefold())


def find_target_column(columns: list[str]) -> str | None:
    normalized = {normalize_header(column): column for column in columns}
    for candidate in TARGET_PRIORITY:
        if candidate in normalized:
            return normalized[candidate]
    return None


def profile_source(csv_path: Path) -> dict[str, Any]:
    frame = pd.read_csv(csv_path, sep=None, engine="python", skipinitialspace=True)
    frame.columns = [str(column).strip().lstrip("\ufeff").strip() for column in frame.columns]
    target_column = find_target_column(list(frame.columns))
    normalized_target = normalize_header(target_column) if target_column else None

    column_profiles = []
    warnings = []
    for column in frame.columns:
        series = frame[column]
        normalized = normalize_header(column)
        numeric = pd.to_numeric(series, errors="coerce")
        numeric_values = numeric.dropna()
        numeric_summary = None
        if not numeric_values.empty and numeric_values.size == series.notna().sum():
            numeric_summary = {
                "min": float(numeric_values.min()),
                "p01": float(numeric_values.quantile(0.01)),
                "median": float(numeric_values.median()),
                "p99": float(numeric_values.quantile(0.99)),
                "max": float(numeric_values.max()),
            }

        column_profiles.append(
            {
                "name": column,
                "normalized_name": normalized,
                "dtype": str(series.dtype),
                "missing_count": int(series.isna().sum()),
                "unique_count": int(series.nunique(dropna=True)),
                "numeric_summary": numeric_summary,
            }
        )

        if normalized in IDENTIFIER_HEADERS:
            warnings.append(
                {
                    "type": "possible_identifier",
                    "column": column,
                    "message": "Review this field; identifiers and names must not be model features.",
                }
            )
        if normalized in TARGET_DERIVED_HEADERS:
            warnings.append(
                {
                    "type": "possible_target_leakage",
                    "column": column,
                    "message": "Review whether this field encodes the target; exclude it from predictors unless proven otherwise.",
                }
            )

    if target_column is None:
        warnings.append(
            {
                "type": "target_not_detected",
                "column": None,
                "message": "No recognized target column was found; confirm the target mapping before training.",
            }
        )
        class_distribution = []
    else:
        target = frame[target_column]
        counts = target.value_counts(dropna=False)
        total = len(frame)
        class_distribution = [
            {
                "label": "<missing>" if pd.isna(label) else str(label),
                "count": int(count),
                "fraction": float(count / total) if total else 0.0,
            }
            for label, count in counts.items()
        ]
        observed_classes = int(target.nunique(dropna=True))
        if target.isna().any():
            warnings.append(
                {
                    "type": "missing_target",
                    "column": target_column,
                    "message": f"{int(target.isna().sum())} rows have no target label.",
                }
            )
        if observed_classes != 3:
            warnings.append(
                {
                    "type": "class_count_differs_from_three",
                    "column": target_column,
                    "message": f"Found {observed_classes} observed target classes; do not infer missing classes.",
                }
            )

    duplicate_count = int(frame.duplicated().sum())
    if duplicate_count:
        warnings.append(
            {
                "type": "exact_duplicate_rows",
                "column": None,
                "message": f"Found {duplicate_count} exact duplicate rows; investigate before splitting data.",
            }
        )

    return {
        "source_file": csv_path.name,
        "row_count": int(len(frame)),
        "column_count": int(len(frame.columns)),
        "target_column": target_column,
        "target_derived_columns": [
            column
            for column in frame.columns
            if normalize_header(column) in TARGET_DERIVED_HEADERS
        ],
        "exact_duplicate_rows": duplicate_count,
        "class_distribution": class_distribution,
        "columns": column_profiles,
        "warnings": warnings,
    }


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")
    return slug or "dataset"


def _plot_class_distributions(profiles: list[dict[str, Any]], output_dir: Path) -> None:
    labeled = [profile for profile in profiles if profile["class_distribution"]]
    if not labeled:
        return

    figure_height = max(3.0, 2.8 * len(labeled))
    figure, axes = plt.subplots(len(labeled), 1, figsize=(10, figure_height), squeeze=False)
    for axis, profile in zip(axes[:, 0], labeled):
        labels = [entry["label"] for entry in profile["class_distribution"]]
        counts = [entry["count"] for entry in profile["class_distribution"]]
        axis.barh(labels, counts, color=sns.color_palette("colorblind", n_colors=len(labels)))
        axis.set_title(profile["source_file"])
        axis.set_xlabel("Registros")
        axis.set_ylabel("Rótulo original")
        axis.grid(axis="x", alpha=0.25)
        for index, count in enumerate(counts):
            axis.text(count, index, f" {count}", va="center")

    figure.suptitle("Distribuição dos rótulos originais por fonte", y=1.0)
    figure.tight_layout()
    figure.savefig(output_dir / "target_distribution_by_source.png", dpi=160, bbox_inches="tight")
    plt.close(figure)


def _plot_missingness(profiles: list[dict[str, Any]], output_dir: Path) -> None:
    records = []
    for profile in profiles:
        row_count = profile["row_count"]
        for column in profile["columns"]:
            fraction = column["missing_count"] / row_count if row_count else 0.0
            records.append(
                {
                    "source": profile["source_file"],
                    "feature": column["name"],
                    "missing_fraction": fraction,
                }
            )
    if not records:
        return

    matrix = pd.DataFrame(records).pivot(
        index="source",
        columns="feature",
        values="missing_fraction",
    )
    figure_width = max(10.0, min(22.0, 0.55 * len(matrix.columns)))
    figure_height = max(3.0, 0.65 * len(matrix.index) + 2.0)
    figure, axis = plt.subplots(figsize=(figure_width, figure_height))
    sns.heatmap(
        matrix,
        cmap="mako",
        vmin=0,
        vmax=1,
        annot=matrix.shape[1] <= 20,
        fmt=".0%",
        cbar_kws={"label": "Fração ausente"},
        ax=axis,
    )
    axis.set_title("Valores ausentes por fonte e coluna")
    axis.set_xlabel("Coluna original")
    axis.set_ylabel("Fonte")
    figure.tight_layout()
    figure.savefig(output_dir / "missingness_by_source.png", dpi=160, bbox_inches="tight")
    plt.close(figure)


def _plot_numeric_distributions(
    raw_dir: Path,
    profiles: list[dict[str, Any]],
    output_dir: Path,
) -> None:
    for profile in profiles:
        csv_path = raw_dir / profile["source_file"]
        frame = pd.read_csv(csv_path, sep=None, engine="python", skipinitialspace=True)
        frame.columns = [
            str(column).strip().lstrip("\ufeff").strip() for column in frame.columns
        ]
        excluded = set(profile["target_derived_columns"])
        numeric_columns = [
            column
            for column in frame.select_dtypes(include="number").columns
            if column not in excluded
            and normalize_header(column) not in IDENTIFIER_HEADERS
            and column != profile["target_column"]
        ]
        if not numeric_columns:
            continue

        columns_per_row = 3
        rows = (len(numeric_columns) + columns_per_row - 1) // columns_per_row
        figure, axes = plt.subplots(
            rows,
            columns_per_row,
            figsize=(5 * columns_per_row, 3.4 * rows),
            squeeze=False,
        )
        for axis, column in zip(axes.flat, numeric_columns):
            sns.histplot(frame[column].dropna(), bins="auto", ax=axis)
            axis.set_title(column)
            axis.set_xlabel("Valor original")
            axis.set_ylabel("Frequência")
        for axis in list(axes.flat)[len(numeric_columns) :]:
            axis.set_visible(False)

        figure.suptitle(f"Distribuições numéricas — {profile['source_file']}", y=1.0)
        figure.tight_layout()
        figure.savefig(
            output_dir / f"numeric_distributions_{_slug(profile['source_file'])}.png",
            dpi=160,
            bbox_inches="tight",
        )
        plt.close(figure)


def generate_report(raw_dir: Path, output_dir: Path) -> dict[str, Any]:
    csv_paths = sorted(raw_dir.glob("*.csv"))
    if not csv_paths:
        raise FileNotFoundError(f"No CSV source files found in {raw_dir}")

    profiles = [profile_source(csv_path) for csv_path in csv_paths]
    output_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "source_directory": raw_dir.name,
        "dataset_count": len(profiles),
        "profiles": profiles,
    }

    (output_dir / "source_profile.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )

    summary_rows = []
    for profile in profiles:
        summary_rows.append(
            {
                "source_file": profile["source_file"],
                "row_count": profile["row_count"],
                "column_count": profile["column_count"],
                "target_column": profile["target_column"],
                "exact_duplicate_rows": profile["exact_duplicate_rows"],
                "warning_count": len(profile["warnings"]),
            }
        )
    pd.DataFrame(summary_rows).to_csv(output_dir / "source_summary.csv", index=False)
    pd.DataFrame(
        [
            {
                "source_file": profile["source_file"],
                "target_column": profile["target_column"],
                **distribution,
            }
            for profile in profiles
            for distribution in profile["class_distribution"]
        ]
    ).to_csv(output_dir / "target_distribution.csv", index=False)
    pd.DataFrame(
        [
            {
                "source_file": profile["source_file"],
                **column,
                "numeric_summary": json.dumps(column["numeric_summary"]),
            }
            for profile in profiles
            for column in profile["columns"]
        ]
    ).to_csv(output_dir / "column_profile.csv", index=False)
    pd.DataFrame(
        [
            {
                "source_file": profile["source_file"],
                **warning,
            }
            for profile in profiles
            for warning in profile["warnings"]
        ]
    ).to_csv(output_dir / "data_warnings.csv", index=False)

    _plot_class_distributions(profiles, output_dir)
    _plot_missingness(profiles, output_dir)
    _plot_numeric_distributions(raw_dir, profiles, output_dir)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Profile raw ML datasets without merging or changing source files."
    )
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_REPORT_DIR)
    args = parser.parse_args()

    report = generate_report(args.raw_dir, args.output_dir)
    warning_count = sum(len(profile["warnings"]) for profile in report["profiles"])
    print(
        f"Profiled {report['dataset_count']} dataset(s); "
        f"wrote reports to {args.output_dir} with {warning_count} warning(s)."
    )


if __name__ == "__main__":
    main()
