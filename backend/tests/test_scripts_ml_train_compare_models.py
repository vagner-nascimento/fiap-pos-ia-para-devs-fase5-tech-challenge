import importlib.util
import json
from pathlib import Path

import numpy as np
import pandas as pd
import joblib
from sklearn.datasets import make_classification
from src.ml.model_components import BalancedXGBClassifier


MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "ml" / "03_train_compare_models.py"
SPEC = importlib.util.spec_from_file_location("train_compare_models", MODULE_PATH)
assert SPEC is not None
assert SPEC.loader is not None
train_compare_module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(train_compare_module)


def test_training_comparison_writes_charts_reports_and_exploratory_artifact(
    tmp_path: Path,
) -> None:
    data, target = make_classification(
        n_samples=120,
        n_features=6,
        n_informative=5,
        n_redundant=0,
        n_classes=3,
        n_clusters_per_class=1,
        weights=[0.5, 0.3, 0.2],
        random_state=7,
    )
    frame = pd.DataFrame(data, columns=train_compare_module.FEATURE_COLUMNS)
    frame["risk_level"] = np.array(["low", "medium", "high"])[target]
    data_path = tmp_path / "benchmark.csv"
    frame.to_csv(data_path, index=False)

    result = train_compare_module.train_compare_models(
        data_path=data_path,
        report_root=tmp_path / "reports",
        artifact_root=tmp_path / "artifacts",
        n_iter=2,
        cv_folds=3,
        test_size=0.25,
        run_id="unit-test",
    )
    report_dir = tmp_path / "reports" / "unit-test"
    artifact_dir = tmp_path / "artifacts" / "unit-test"
    metadata = json.loads((artifact_dir / "metadata.json").read_text(encoding="utf-8"))

    assert result["winner"] in {"random_forest", "xgboost"}
    assert metadata["approval_status"] == "exploratory_not_clinically_validated"
    assert (artifact_dir / "model.joblib").is_file()
    assert (report_dir / "metrics_by_model.csv").is_file()
    assert (report_dir / "classification_report.json").is_file()
    assert (report_dir / "model_comparison.png").is_file()
    assert (report_dir / "per_class_metrics.png").is_file()
    assert (report_dir / "confusion_matrix_random_forest.png").is_file()
    assert (report_dir / "confusion_matrix_xgboost.png").is_file()
    assert (report_dir / "high_risk_precision_recall.png").is_file()
    assert (report_dir / "search_convergence.png").is_file()
    assert (report_dir / "shap_summary_high_risk.png").is_file()
    assert (report_dir / "shap_global_importance_high_risk.png").is_file()
    assert (report_dir / "shap_case_high_risk.png").is_file()
    assert (report_dir / "shap_case_high_risk.json").is_file()


def test_balanced_xgboost_estimator_can_be_loaded_from_saved_artifact(tmp_path: Path) -> None:
    data, target = make_classification(
        n_samples=45,
        n_features=6,
        n_informative=5,
        n_redundant=0,
        n_classes=3,
        n_clusters_per_class=1,
        random_state=11,
    )
    estimator = BalancedXGBClassifier(n_estimators=5, max_depth=2).fit(data, target)
    artifact_path = tmp_path / "xgboost.joblib"
    joblib.dump(estimator, artifact_path)

    loaded = joblib.load(artifact_path)
    predictions = loaded.predict(data[:4])
    probabilities = loaded.predict_proba(data[:4])

    assert predictions.shape == (4,)
    assert probabilities.shape == (4, 3)
    assert np.allclose(probabilities.sum(axis=1), 1.0)
