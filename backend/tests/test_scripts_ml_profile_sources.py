import importlib.util
from pathlib import Path

import pandas as pd


MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "ml" / "00_profile_sources.py"
SPEC = importlib.util.spec_from_file_location("profile_sources", MODULE_PATH)
assert SPEC is not None
assert SPEC.loader is not None
profile_sources = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(profile_sources)


def test_profile_source_detects_target_and_reports_missing_classes(tmp_path: Path) -> None:
    csv_path = tmp_path / "source.csv"
    pd.DataFrame(
        {
            "Age": [28, 34, 34],
            "Risk Level": ["Low", "High", None],
            "RiskLevelencoded": [0, 1, None],
        }
    ).to_csv(csv_path, index=False)

    profile = profile_sources.profile_source(csv_path)

    assert profile["target_column"] == "Risk Level"
    assert profile["row_count"] == 3
    assert profile["exact_duplicate_rows"] == 0
    assert profile["target_derived_columns"] == ["RiskLevelencoded"]
    assert {entry["label"]: entry["count"] for entry in profile["class_distribution"]} == {
        "Low": 1,
        "High": 1,
        "<missing>": 1,
    }
    assert {warning["type"] for warning in profile["warnings"]} == {
        "possible_target_leakage",
        "missing_target",
        "class_count_differs_from_three",
    }


def test_generate_report_writes_profiles_and_charts(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    output_dir = tmp_path / "reports"
    raw_dir.mkdir()
    pd.DataFrame(
        {
            "Age": [20, 30, 40],
            "BodyTemp": [36.5, 37.0, 38.0],
            "RiskLevel": ["low", "medium", "high"],
        }
    ).to_csv(raw_dir / "sample.csv", index=False)

    report = profile_sources.generate_report(raw_dir, output_dir)

    assert report["dataset_count"] == 1
    assert (output_dir / "source_profile.json").is_file()
    assert (output_dir / "target_distribution.csv").is_file()
    assert (output_dir / "target_distribution_by_source.png").is_file()
    assert (output_dir / "missingness_by_source.png").is_file()
    assert list(output_dir.glob("numeric_distributions_*.png"))
