import importlib.util
from pathlib import Path

import pandas as pd


MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "ml" / "02_generate_eda.py"
SPEC = importlib.util.spec_from_file_location("generate_eda", MODULE_PATH)
assert SPEC is not None
assert SPEC.loader is not None
generate_eda_module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(generate_eda_module)


def test_generate_eda_writes_class_feature_and_correlation_outputs(
    tmp_path: Path,
) -> None:
    frame = pd.DataFrame(
        {
            "age_years": [20, 35, 40],
            "systolic_bp_mmhg": [110, 125, 145],
            "diastolic_bp_mmhg": [70, 80, 95],
            "blood_sugar_mg_dl": [90, 140, 240],
            "body_temp_c": [36.5, 37.0, 38.0],
            "heart_rate_bpm": [65, 75, 85],
            "risk_level": ["low", "medium", "high"],
        }
    )
    data_path = tmp_path / "benchmark.csv"
    output_dir = tmp_path / "eda"
    frame.to_csv(data_path, index=False)

    report = generate_eda_module.generate_eda(data_path, output_dir)

    assert report["row_count"] == 3
    assert report["class_distribution"] == {"low": 1, "medium": 1, "high": 1}
    assert (output_dir / "class_distribution.png").is_file()
    assert (output_dir / "feature_distributions_by_class.png").is_file()
    assert (output_dir / "feature_correlations.png").is_file()
