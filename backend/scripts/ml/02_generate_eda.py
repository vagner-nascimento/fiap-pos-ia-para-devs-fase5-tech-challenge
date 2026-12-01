from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns


BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATA = (
    BACKEND_DIR
    / "datasets"
    / "ml"
    / "processed"
    / "uci_benchmark"
    / "uci_benchmark.csv"
)
DEFAULT_OUTPUT_DIR = (
    BACKEND_DIR / "datasets" / "ml" / "reports" / "eda" / "uci_benchmark"
)
FEATURE_COLUMNS = [
    "age_years",
    "systolic_bp_mmhg",
    "diastolic_bp_mmhg",
    "blood_sugar_mg_dl",
    "body_temp_c",
    "heart_rate_bpm",
]
CLASS_ORDER = ["low", "medium", "high"]


def _read_benchmark(data_path: Path) -> pd.DataFrame:
    frame = pd.read_csv(data_path)
    required = {*FEATURE_COLUMNS, "risk_level"}
    missing_columns = sorted(required - set(frame.columns))
    if missing_columns:
        raise ValueError(f"Prepared benchmark is missing columns: {', '.join(missing_columns)}")
    if frame.empty:
        raise ValueError("Prepared benchmark is empty.")
    if frame["risk_level"].isna().any():
        raise ValueError("Prepared benchmark has missing target labels.")
    unknown_classes = sorted(set(frame["risk_level"].astype(str)) - set(CLASS_ORDER))
    if unknown_classes:
        raise ValueError(f"Unexpected target classes: {unknown_classes}")
    return frame


def _class_counts(frame: pd.DataFrame) -> dict[str, int]:
    counts = frame["risk_level"].value_counts()
    return {label: int(counts.get(label, 0)) for label in CLASS_ORDER}


def generate_eda(data_path: Path, output_dir: Path) -> dict[str, Any]:
    frame = _read_benchmark(data_path)
    output_dir.mkdir(parents=True, exist_ok=True)

    class_counts = _class_counts(frame)
    class_frame = pd.DataFrame(
        [
            {
                "class": label,
                "count": class_counts[label],
                "fraction": class_counts[label] / len(frame),
            }
            for label in CLASS_ORDER
        ]
    )
    class_frame.to_csv(output_dir / "class_distribution.csv", index=False)

    figure, axis = plt.subplots(figsize=(8, 5))
    sns.barplot(data=class_frame, x="class", y="count", order=CLASS_ORDER, ax=axis)
    axis.set_title("Distribuição de classes — benchmark UCI preparado")
    axis.set_xlabel("Classe")
    axis.set_ylabel("Registros")
    for index, row in class_frame.iterrows():
        axis.text(index, row["count"], f" {row['count']} ({row['fraction']:.1%})", ha="center")
    figure.tight_layout()
    figure.savefig(output_dir / "class_distribution.png", dpi=160, bbox_inches="tight")
    plt.close(figure)

    figure, axes = plt.subplots(2, 3, figsize=(16, 9))
    for axis, feature in zip(axes.flat, FEATURE_COLUMNS):
        sns.boxplot(
            data=frame,
            x="risk_level",
            y=feature,
            order=CLASS_ORDER,
            ax=axis,
        )
        axis.set_title(feature)
        axis.set_xlabel("Classe")
        axis.set_ylabel("Valor na unidade canônica")
    figure.suptitle("Distribuição das features por classe")
    figure.tight_layout()
    figure.savefig(output_dir / "feature_distributions_by_class.png", dpi=160, bbox_inches="tight")
    plt.close(figure)

    figure, axis = plt.subplots(figsize=(8, 7))
    sns.heatmap(
        frame[FEATURE_COLUMNS].corr(),
        annot=True,
        fmt=".2f",
        cmap="vlag",
        center=0,
        vmin=-1,
        vmax=1,
        square=True,
        ax=axis,
    )
    axis.set_title("Correlação entre features do benchmark")
    figure.tight_layout()
    figure.savefig(output_dir / "feature_correlations.png", dpi=160, bbox_inches="tight")
    plt.close(figure)

    numeric_summary = frame[FEATURE_COLUMNS].describe().to_dict()
    report = {
        "dataset_file": data_path.name,
        "row_count": int(len(frame)),
        "feature_columns": FEATURE_COLUMNS,
        "class_distribution": class_counts,
        "missing_values_by_column": {
            column: int(frame[column].isna().sum())
            for column in [*FEATURE_COLUMNS, "risk_level"]
        },
        "numeric_summary": numeric_summary,
        "note": "EDA describes the prepared UCI benchmark; it does not establish clinical validity.",
    }
    (output_dir / "eda_summary.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate EDA plots for the prepared UCI benchmark."
    )
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()
    report = generate_eda(args.data, args.output_dir)
    print(
        f"Generated EDA for {report['row_count']} rows in "
        f"{args.output_dir}"
    )


if __name__ == "__main__":
    main()
