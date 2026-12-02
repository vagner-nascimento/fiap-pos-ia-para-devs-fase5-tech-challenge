import importlib.util
import json
from pathlib import Path

import pandas as pd


MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "ml" / "01_build_uci_benchmark.py"
SPEC = importlib.util.spec_from_file_location("build_uci_benchmark", MODULE_PATH)
assert SPEC is not None
assert SPEC.loader is not None
build_uci_benchmark_module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build_uci_benchmark_module)


def test_build_uci_benchmark_converts_units_and_quarantines_conflicts(
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "uci.csv"
    output_dir = tmp_path / "processed"
    pd.DataFrame(
        {
            "Age": [20, 20, 20, 30, 30],
            "SystolicBP": [120, 120, 120, 130, 130],
            "DiastolicBP": [80, 80, 80, 85, 85],
            "BS": [7.0, 7.0, 7.0, 8.0, 8.0],
            "BodyTemp": [98.6, 98.6, 98.6, 99.0, 99.0],
            "HeartRate": [70, 70, 70, 75, 75],
            "RiskLevel": ["low risk", "low risk", "mid risk", "high risk", "high risk"],
        }
    ).to_csv(source_path, index=False, encoding="utf-8-sig")

    manifest = build_uci_benchmark_module.build_uci_benchmark(source_path, output_dir)
    prepared = pd.read_csv(output_dir / "uci_benchmark.csv")
    quarantined = pd.read_csv(output_dir / "quarantined_conflicting_labels.csv")
    prepared_manifest = json.loads(
        (output_dir / "preparation_manifest.json").read_text(encoding="utf-8")
    )

    assert len(prepared) == 1
    assert prepared.loc[0, "risk_level"] == "high"
    assert prepared.loc[0, "source_row_count"] == 2
    assert abs(prepared.loc[0, "blood_sugar_mg_dl"] - 8.0 * 18.0182) < 1e-8
    assert abs(prepared.loc[0, "body_temp_c"] - ((99.0 - 32.0) * 5 / 9)) < 1e-8
    assert len(quarantined) == 3
    assert manifest["quarantined_conflicting_rows"] == 3
    assert prepared_manifest["training_status"] == "exploratory benchmark; not clinically validated"


def test_build_uci_benchmark_rejects_unknown_labels(tmp_path: Path) -> None:
    source_path = tmp_path / "uci.csv"
    pd.DataFrame(
        {
            "Age": [20],
            "SystolicBP": [120],
            "DiastolicBP": [80],
            "BS": [7.0],
            "BodyTemp": [98.6],
            "HeartRate": [70],
            "RiskLevel": ["urgent"],
        }
    ).to_csv(source_path, index=False)

    try:
        build_uci_benchmark_module.build_uci_benchmark(source_path, tmp_path / "processed")
    except ValueError as error:
        assert "unknown=['urgent']" in str(error)
    else:
        raise AssertionError("Unknown target labels should be rejected.")
