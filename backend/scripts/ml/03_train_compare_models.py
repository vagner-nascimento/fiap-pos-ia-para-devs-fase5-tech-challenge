from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
import shap
import sklearn
import xgboost
from scipy.stats import loguniform
from sklearn.base import BaseEstimator, clone
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    precision_recall_curve,
    precision_score,
    recall_score,
)
from sklearn.model_selection import RandomizedSearchCV, StratifiedKFold, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import LabelEncoder
from sklearn.ensemble import RandomForestClassifier
from src.ml.model_components import BalancedXGBClassifier


BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATA = (
    BACKEND_DIR
    / "datasets"
    / "ml"
    / "processed"
    / "uci_benchmark"
    / "uci_benchmark.csv"
)
DEFAULT_REPORTS_DIR = BACKEND_DIR / "datasets" / "ml" / "reports" / "model_evaluation"
DEFAULT_ARTIFACTS_DIR = BACKEND_DIR / "artifacts" / "ml" / "maternal-risk"
FEATURE_COLUMNS = [
    "age_years",
    "systolic_bp_mmhg",
    "diastolic_bp_mmhg",
    "blood_sugar_mg_dl",
    "body_temp_c",
    "heart_rate_bpm",
]


def _single_class_recall(y_true: Any, y_pred: Any, *, class_id: int) -> float:
    return float(
        recall_score(
            y_true,
            y_pred,
            labels=[class_id],
            average="macro",
            zero_division=0,
        )
    )


def _single_class_precision(y_true: Any, y_pred: Any, *, class_id: int) -> float:
    return float(
        precision_score(
            y_true,
            y_pred,
            labels=[class_id],
            average="macro",
            zero_division=0,
        )
    )


def _refit_by_recall_then_f1(cv_results: dict[str, Any]) -> int:
    recalls = cv_results["mean_test_high_risk_recall"]
    macro_f1 = cv_results["mean_test_macro_f1"]
    precision = cv_results["mean_test_high_risk_precision"]
    return max(
        range(len(recalls)),
        key=lambda index: (
            float(recalls[index]),
            float(macro_f1[index]),
            float(precision[index]),
        ),
    )


def _numeric_features(frame: pd.DataFrame, feature_columns: list[str]) -> pd.DataFrame:
    missing_columns = sorted(set(feature_columns) - set(frame.columns))
    if missing_columns:
        raise ValueError(f"Dataset is missing required features: {', '.join(missing_columns)}")

    features = frame[feature_columns].copy()
    for column in feature_columns:
        original_nonmissing = features[column].notna()
        converted = pd.to_numeric(features[column], errors="coerce")
        invalid = original_nonmissing & converted.isna()
        if invalid.any():
            raise ValueError(f"Feature {column} contains non-numeric values.")
        if not np.isfinite(converted.dropna()).all():
            raise ValueError(f"Feature {column} contains infinite values.")
        features[column] = converted

    if features.duplicated().any():
        raise ValueError(
            "Duplicate predictor rows remain. Run the preparation step and resolve "
            "duplicate/conflicting labels before model evaluation."
        )
    return features


def _make_pipeline(estimator: BaseEstimator, feature_columns: list[str]) -> Pipeline:
    preprocessor = ColumnTransformer(
        transformers=[
            (
                "numeric",
                SimpleImputer(strategy="median", add_indicator=True),
                feature_columns,
            )
        ],
        remainder="drop",
    )
    return Pipeline(
        steps=[
            ("preprocessor", preprocessor),
            ("classifier", estimator),
        ]
    )


def _search_spaces(seed: int) -> dict[str, tuple[BaseEstimator, dict[str, Any]]]:
    random_forest = RandomForestClassifier(random_state=seed, n_jobs=1)
    random_forest_space = {
        "classifier__n_estimators": [200, 300, 500, 700, 1000],
        "classifier__max_depth": [None, 4, 6, 8, 12, 16, 24],
        "classifier__min_samples_split": [2, 3, 5, 8, 12, 16],
        "classifier__min_samples_leaf": [1, 2, 3, 4, 6, 8],
        "classifier__max_features": ["sqrt", "log2", 0.5, 0.75, 1.0],
        "classifier__class_weight": [None, "balanced", "balanced_subsample"],
    }

    xgboost = BalancedXGBClassifier(random_state=seed)
    xgboost_space = {
        "classifier__n_estimators": [100, 150, 250, 400, 600, 800],
        "classifier__max_depth": [2, 3, 4, 5, 6, 8],
        "classifier__learning_rate": loguniform(0.01, 0.3),
        "classifier__min_child_weight": [1, 2, 3, 5, 7, 10],
        "classifier__subsample": [0.6, 0.7, 0.8, 0.9, 1.0],
        "classifier__colsample_bytree": [0.6, 0.7, 0.8, 0.9, 1.0],
        "classifier__gamma": [0.0, 0.1, 0.25, 0.5, 1.0, 2.0],
        "classifier__reg_alpha": [0.0, 0.01, 0.1, 1.0, 5.0],
        "classifier__reg_lambda": [0.1, 1.0, 3.0, 10.0, 20.0],
    }
    return {
        "random_forest": (random_forest, random_forest_space),
        "xgboost": (xgboost, xgboost_space),
    }


def _fit_search(
    estimator: BaseEstimator,
    parameter_space: dict[str, Any],
    X_train: pd.DataFrame,
    y_train: np.ndarray,
    cv_splits: list[tuple[np.ndarray, np.ndarray]],
    high_class_id: int,
    n_iter: int,
    seed: int,
) -> RandomizedSearchCV:
    scoring = {
        "high_risk_recall": lambda estimator, X, y: _single_class_recall(
            y,
            estimator.predict(X),
            class_id=high_class_id,
        ),
        "macro_f1": "f1_macro",
        "high_risk_precision": lambda estimator, X, y: _single_class_precision(
            y,
            estimator.predict(X),
            class_id=high_class_id,
        ),
    }
    search = RandomizedSearchCV(
        estimator=_make_pipeline(estimator, list(X_train.columns)),
        param_distributions=parameter_space,
        n_iter=n_iter,
        scoring=scoring,
        refit=_refit_by_recall_then_f1,
        cv=cv_splits,
        random_state=seed,
        n_jobs=1,
        return_train_score=False,
        error_score="raise",
        verbose=0,
    )
    search.fit(X_train, y_train)
    return search


def _evaluate_model(
    estimator: Pipeline,
    X_test: pd.DataFrame,
    y_test: np.ndarray,
    class_names: list[str],
    high_class_id: int,
) -> tuple[dict[str, Any], np.ndarray, np.ndarray, dict[str, Any]]:
    predictions = estimator.predict(X_test)
    probabilities = estimator.predict_proba(X_test)
    labels = np.arange(len(class_names))
    report = classification_report(
        y_test,
        predictions,
        labels=labels,
        target_names=class_names,
        output_dict=True,
        zero_division=0,
    )
    metrics = {
        "accuracy": float(accuracy_score(y_test, predictions)),
        "balanced_accuracy": float(balanced_accuracy_score(y_test, predictions)),
        "macro_f1": float(f1_score(y_test, predictions, average="macro", zero_division=0)),
        "weighted_f1": float(f1_score(y_test, predictions, average="weighted", zero_division=0)),
        "high_risk_recall": _single_class_recall(
            y_test,
            predictions,
            class_id=high_class_id,
        ),
        "high_risk_precision": _single_class_precision(
            y_test,
            predictions,
            class_id=high_class_id,
        ),
        "test_size": int(len(y_test)),
    }
    return metrics, predictions, probabilities, report


def _save_evaluation_outputs(
    report_dir: Path,
    model_results: dict[str, dict[str, Any]],
    y_test: np.ndarray,
    class_names: list[str],
    high_class_id: int,
) -> None:
    report_dir.mkdir(parents=True, exist_ok=True)
    labels = np.arange(len(class_names))
    metrics_rows = []
    report_json = {}

    for model_name, result in model_results.items():
        metrics = result["metrics"]
        metrics_rows.append(
            {
                "model": model_name,
                **metrics,
                "cv_high_risk_recall_mean": result["cv_high_risk_recall_mean"],
                "cv_high_risk_recall_std": result["cv_high_risk_recall_std"],
                "cv_high_risk_precision_mean": result["cv_high_risk_precision_mean"],
                "cv_high_risk_precision_std": result["cv_high_risk_precision_std"],
                "cv_macro_f1_mean": result["cv_macro_f1_mean"],
                "cv_macro_f1_std": result["cv_macro_f1_std"],
                "best_parameters": json.dumps(result["best_parameters"], default=str),
            }
        )
        report_json[model_name] = {
            "test_metrics": metrics,
            "classification_report": result["classification_report"],
            "cv_metrics": {
                "high_risk_recall_mean": result["cv_high_risk_recall_mean"],
                "high_risk_recall_std": result["cv_high_risk_recall_std"],
                "high_risk_precision_mean": result["cv_high_risk_precision_mean"],
                "high_risk_precision_std": result["cv_high_risk_precision_std"],
                "macro_f1_mean": result["cv_macro_f1_mean"],
                "macro_f1_std": result["cv_macro_f1_std"],
            },
            "best_parameters": result["best_parameters"],
            "test_support": int(len(y_test)),
        }

    metrics_frame = pd.DataFrame(metrics_rows)
    metrics_frame.to_csv(report_dir / "metrics_by_model.csv", index=False)
    (report_dir / "classification_report.json").write_text(
        json.dumps(report_json, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )

    plot_metrics = [
        "accuracy",
        "balanced_accuracy",
        "macro_f1",
        "weighted_f1",
        "high_risk_recall",
        "high_risk_precision",
    ]
    figure, axis = plt.subplots(figsize=(11, 6))
    metrics_frame.set_index("model")[plot_metrics].plot(kind="bar", ax=axis)
    axis.set_ylim(0, 1.05)
    axis.set_ylabel("Score")
    axis.set_title("Comparação dos modelos no teste intocado")
    axis.tick_params(axis="x", rotation=0)
    axis.grid(axis="y", alpha=0.25)
    axis.legend(
        [
            "Accuracy",
            "Balanced accuracy",
            "Macro-F1",
            "Weighted-F1",
            "Recall alto risco",
            "Precision alto risco",
        ],
        loc="lower right",
    )
    figure.tight_layout()
    figure.savefig(report_dir / "model_comparison.png", dpi=160, bbox_inches="tight")
    plt.close(figure)

    per_class_rows = []
    for model_name, result in model_results.items():
        for class_name in class_names:
            class_metrics = result["classification_report"][class_name]
            per_class_rows.append(
                {
                    "model": model_name,
                    "class": class_name,
                    "precision": class_metrics["precision"],
                    "recall": class_metrics["recall"],
                    "f1-score": class_metrics["f1-score"],
                    "support": class_metrics["support"],
                }
            )
    per_class_frame = pd.DataFrame(per_class_rows)
    figure, axes = plt.subplots(1, 3, figsize=(16, 5), sharey=True)
    for axis, metric in zip(axes, ["precision", "recall", "f1-score"]):
        sns.barplot(
            data=per_class_frame,
            x="class",
            y=metric,
            hue="model",
            order=class_names,
            ax=axis,
        )
        axis.set_ylim(0, 1.05)
        axis.set_title(metric.replace("-", " ").title())
        axis.set_xlabel("Classe")
        axis.set_ylabel("Score")
        axis.tick_params(axis="x", rotation=25)
    figure.suptitle("Métricas por classe no teste intocado")
    figure.tight_layout()
    figure.savefig(report_dir / "per_class_metrics.png", dpi=160, bbox_inches="tight")
    plt.close(figure)

    for model_name, result in model_results.items():
        matrix = confusion_matrix(y_test, result["predictions"], labels=labels)
        normalized = confusion_matrix(
            y_test,
            result["predictions"],
            labels=labels,
            normalize="true",
        )
        figure, axes = plt.subplots(1, 2, figsize=(12, 5))
        sns.heatmap(
            matrix,
            annot=True,
            fmt="d",
            cmap="Blues",
            xticklabels=class_names,
            yticklabels=class_names,
            ax=axes[0],
        )
        axes[0].set_title("Contagens")
        sns.heatmap(
            normalized,
            annot=True,
            fmt=".2f",
            cmap="Blues",
            vmin=0,
            vmax=1,
            xticklabels=class_names,
            yticklabels=class_names,
            ax=axes[1],
        )
        axes[1].set_title("Normalizada por classe real")
        for axis in axes:
            axis.set_xlabel("Classe prevista")
            axis.set_ylabel("Classe real")
        figure.suptitle(f"Matriz de confusão — {model_name}")
        figure.tight_layout()
        figure.savefig(
            report_dir / f"confusion_matrix_{model_name}.png",
            dpi=160,
            bbox_inches="tight",
        )
        plt.close(figure)

    figure, axis = plt.subplots(figsize=(8, 6))
    for model_name, result in model_results.items():
        precision, recall, _ = precision_recall_curve(
            y_test == high_class_id,
            result["probabilities"][:, high_class_id],
        )
        axis.plot(recall, precision, label=model_name)
    axis.set_xlabel("Recall de alto risco")
    axis.set_ylabel("Precision de alto risco")
    axis.set_title(f"Curva precision-recall — alto risco (n={len(y_test)})")
    axis.set_xlim(0, 1)
    axis.set_ylim(0, 1.05)
    axis.grid(alpha=0.25)
    axis.legend()
    figure.tight_layout()
    figure.savefig(report_dir / "high_risk_precision_recall.png", dpi=160, bbox_inches="tight")
    plt.close(figure)

    figure, axis = plt.subplots(figsize=(8, 5))
    for model_name, result in model_results.items():
        cv_results = result["cv_results"]
        scores = cv_results["mean_test_high_risk_recall"]
        axis.plot(np.arange(1, len(scores) + 1), np.maximum.accumulate(scores), label=model_name)
    axis.set_xlabel("Tentativa aleatória")
    axis.set_ylabel("Melhor recall CV acumulado")
    axis.set_title("Evolução da busca aleatória")
    axis.set_ylim(0, 1.05)
    axis.grid(alpha=0.25)
    axis.legend()
    figure.tight_layout()
    figure.savefig(report_dir / "search_convergence.png", dpi=160, bbox_inches="tight")
    plt.close(figure)


def _save_shap_outputs(
    report_dir: Path,
    estimator: Pipeline,
    X_test: pd.DataFrame,
    y_test: np.ndarray,
    predictions: np.ndarray,
    probabilities: np.ndarray,
    high_class_id: int,
    class_names: list[str],
) -> None:
    classifier = estimator.named_steps["classifier"]
    if isinstance(classifier, BalancedXGBClassifier):
        classifier = classifier.estimator_

    transformed_values = estimator.named_steps["preprocessor"].transform(X_test)
    feature_names = [
        name.split("__", maxsplit=1)[-1]
        for name in estimator.named_steps["preprocessor"].get_feature_names_out()
    ]
    transformed = pd.DataFrame(
        transformed_values,
        columns=feature_names,
        index=X_test.index,
    )
    explanation = shap.TreeExplainer(classifier)(transformed)
    values = np.asarray(explanation.values)
    if values.ndim != 3:
        raise ValueError(f"Expected multiclass SHAP values, got shape {values.shape}.")
    high_risk_values = values[:, :, high_class_id]

    shap.summary_plot(
        high_risk_values,
        transformed,
        feature_names=feature_names,
        show=False,
        max_display=len(feature_names),
    )
    plt.gcf().savefig(
        report_dir / "shap_summary_high_risk.png",
        dpi=160,
        bbox_inches="tight",
    )
    plt.close()

    shap.summary_plot(
        high_risk_values,
        transformed,
        feature_names=feature_names,
        plot_type="bar",
        show=False,
        max_display=len(feature_names),
    )
    plt.gcf().savefig(
        report_dir / "shap_global_importance_high_risk.png",
        dpi=160,
        bbox_inches="tight",
    )
    plt.close()

    high_indices = np.flatnonzero((y_test == high_class_id) & (predictions == high_class_id))
    if high_indices.size == 0:
        high_indices = np.flatnonzero(y_test == high_class_id)
    if high_indices.size == 0:
        raise ValueError("No high-risk test example is available for SHAP explanation.")
    case_index = int(high_indices[0])
    class_explanation = explanation[:, :, high_class_id]
    shap.plots.waterfall(
        class_explanation[case_index],
        max_display=len(feature_names),
        show=False,
    )
    plt.gcf().savefig(
        report_dir / "shap_case_high_risk.png",
        dpi=160,
        bbox_inches="tight",
    )
    plt.close()

    (report_dir / "shap_case_high_risk.json").write_text(
        json.dumps(
            {
                "test_position": case_index,
                "actual_class": class_names[int(y_test[case_index])],
                "predicted_class": class_names[int(predictions[case_index])],
                "predicted_probabilities": {
                    class_names[class_id]: float(probabilities[case_index, class_id])
                    for class_id in range(len(class_names))
                },
                "features": {
                    str(feature): float(value)
                    for feature, value in X_test.iloc[case_index].items()
                },
                "explanation_target_class": class_names[high_class_id],
            },
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        ),
        encoding="utf-8",
    )


def train_compare_models(
    data_path: Path,
    report_root: Path,
    artifact_root: Path,
    n_iter: int = 30,
    cv_folds: int = 5,
    test_size: float = 0.2,
    seed: int = 42,
    run_id: str | None = None,
) -> dict[str, Any]:
    resolved_run_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    report_dir = report_root / resolved_run_id
    artifact_dir = artifact_root / resolved_run_id
    if report_dir.exists() or artifact_dir.exists():
        raise FileExistsError(f"Run output already exists: {resolved_run_id}")

    frame = pd.read_csv(data_path)
    required = {"risk_level", *FEATURE_COLUMNS}
    missing_columns = sorted(required - set(frame.columns))
    if missing_columns:
        raise ValueError(
            "Training input must be the prepared UCI benchmark and include: "
            + ", ".join(sorted(required))
        )

    features = _numeric_features(frame, FEATURE_COLUMNS)
    target_text = frame["risk_level"].astype("string").str.strip().str.casefold()
    if target_text.isna().any():
        raise ValueError("Target column risk_level contains missing labels.")
    label_encoder = LabelEncoder()
    y = label_encoder.fit_transform(target_text)
    class_names = [str(label) for label in label_encoder.classes_]
    normalized_high_label = "high"
    if normalized_high_label not in class_names:
        raise ValueError(f"Expected target class '{normalized_high_label}' was not found.")
    high_class_id = class_names.index(normalized_high_label)

    class_counts = pd.Series(y).value_counts()
    if class_counts.min() < cv_folds + 1:
        raise ValueError(
            f"Smallest class has {class_counts.min()} rows; reduce cv_folds from {cv_folds}."
        )
    X_train, X_test, y_train, y_test = train_test_split(
        features,
        y,
        test_size=test_size,
        random_state=seed,
        stratify=y,
    )
    train_class_counts = pd.Series(y_train).value_counts()
    actual_cv_folds = min(cv_folds, int(train_class_counts.min()))
    if actual_cv_folds < 2:
        raise ValueError("Not enough training examples per class for cross-validation.")

    splitter = StratifiedKFold(
        n_splits=actual_cv_folds,
        shuffle=True,
        random_state=seed,
    )
    cv_splits = list(splitter.split(X_train, y_train))
    searches = {}
    for model_name, (estimator, parameter_space) in _search_spaces(seed).items():
        searches[model_name] = _fit_search(
            estimator=estimator,
            parameter_space=parameter_space,
            X_train=X_train,
            y_train=y_train,
            cv_splits=cv_splits,
            high_class_id=high_class_id,
            n_iter=n_iter,
            seed=seed,
        )

    model_results = {}
    for model_name, search in searches.items():
        best_index = int(search.best_index_)
        best_estimator = search.best_estimator_
        metrics, predictions, probabilities, report = _evaluate_model(
            estimator=best_estimator,
            X_test=X_test,
            y_test=y_test,
            class_names=class_names,
            high_class_id=high_class_id,
        )
        model_results[model_name] = {
            "metrics": metrics,
            "predictions": predictions,
            "probabilities": probabilities,
            "classification_report": report,
            "best_parameters": search.best_params_,
            "cv_high_risk_recall_mean": float(
                search.cv_results_["mean_test_high_risk_recall"][best_index]
            ),
            "cv_high_risk_recall_std": float(
                search.cv_results_["std_test_high_risk_recall"][best_index]
            ),
            "cv_high_risk_precision_mean": float(
                search.cv_results_["mean_test_high_risk_precision"][best_index]
            ),
            "cv_high_risk_precision_std": float(
                search.cv_results_["std_test_high_risk_precision"][best_index]
            ),
            "cv_macro_f1_mean": float(search.cv_results_["mean_test_macro_f1"][best_index]),
            "cv_macro_f1_std": float(search.cv_results_["std_test_macro_f1"][best_index]),
            "cv_results": search.cv_results_,
            "best_estimator": best_estimator,
        }

    winner = max(
        model_results,
        key=lambda model_name: (
            model_results[model_name]["cv_high_risk_recall_mean"],
            model_results[model_name]["cv_macro_f1_mean"],
            model_results[model_name]["cv_high_risk_precision_mean"],
        ),
    )
    report_dir.mkdir(parents=True, exist_ok=True)
    artifact_dir.mkdir(parents=True, exist_ok=True)

    _save_evaluation_outputs(
        report_dir=report_dir,
        model_results=model_results,
        y_test=y_test,
        class_names=class_names,
        high_class_id=high_class_id,
    )
    _save_shap_outputs(
        report_dir=report_dir,
        estimator=model_results[winner]["best_estimator"],
        X_test=X_test,
        y_test=y_test,
        predictions=model_results[winner]["predictions"],
        probabilities=model_results[winner]["probabilities"],
        high_class_id=high_class_id,
        class_names=class_names,
    )
    for model_name, search in searches.items():
        cv_results = pd.DataFrame(search.cv_results_)
        cv_results.insert(0, "model", model_name)
        cv_results.to_csv(report_dir / f"search_results_{model_name}.csv", index=False)

    final_estimator = clone(model_results[winner]["best_estimator"])
    final_estimator.fit(features, y)
    model_path = artifact_dir / "model.joblib"
    joblib.dump(final_estimator, model_path)
    metadata = {
        "run_id": resolved_run_id,
        "model_name": winner,
        "model_path": model_path.name,
        "approval_status": "exploratory_not_clinically_validated",
        "selection_metric": "training CV high-risk recall, then macro-F1",
        "selected_cv_metrics": {
            "high_risk_recall_mean": model_results[winner]["cv_high_risk_recall_mean"],
            "high_risk_recall_std": model_results[winner]["cv_high_risk_recall_std"],
            "high_risk_precision_mean": model_results[winner][
                "cv_high_risk_precision_mean"
            ],
            "high_risk_precision_std": model_results[winner][
                "cv_high_risk_precision_std"
            ],
            "macro_f1_mean": model_results[winner]["cv_macro_f1_mean"],
            "macro_f1_std": model_results[winner]["cv_macro_f1_std"],
        },
        "held_out_test_metrics": model_results[winner]["metrics"],
        "class_names": class_names,
        "class_code_mapping": [
            {"code": index, "label": label}
            for index, label in enumerate(class_names)
        ],
        "high_risk_class": normalized_high_label,
        "feature_columns": FEATURE_COLUMNS,
        "feature_units": {
            "age_years": "years",
            "systolic_bp_mmhg": "mmHg",
            "diastolic_bp_mmhg": "mmHg",
            "blood_sugar_mg_dl": "mg/dL",
            "body_temp_c": "degrees Celsius",
            "heart_rate_bpm": "beats per minute",
        },
        "training_rows": int(len(features)),
        "held_out_test_rows": int(len(y_test)),
        "cv_folds": actual_cv_folds,
        "random_seed": seed,
        "runtime_versions": {
            "python": sys.version.split()[0],
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "scikit_learn": sklearn.__version__,
            "xgboost": xgboost.__version__,
        },
        "search_iterations_per_model": n_iter,
        "best_parameters": model_results[winner]["best_parameters"],
        "training_data_sha256": hashlib.sha256(data_path.read_bytes()).hexdigest(),
        "validation_note": (
            "This artifact is for an exploratory benchmark only and must not be used "
            "for clinical decisions or loaded by a production service without review."
        ),
    }
    (artifact_dir / "metadata.json").write_text(
        json.dumps(
            metadata,
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
            default=lambda value: value.item() if isinstance(value, np.generic) else str(value),
        ),
        encoding="utf-8",
    )
    return {
        "run_id": resolved_run_id,
        "winner": winner,
        "report_dir": report_dir,
        "artifact_dir": artifact_dir,
        "model_results": model_results,
        "metadata": metadata,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Tune and compare Random Forest and XGBoost on a prepared benchmark CSV."
    )
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--reports-dir", type=Path, default=DEFAULT_REPORTS_DIR)
    parser.add_argument("--artifacts-dir", type=Path, default=DEFAULT_ARTIFACTS_DIR)
    parser.add_argument("--n-iter", type=int, default=30)
    parser.add_argument("--cv-folds", type=int, default=5)
    parser.add_argument("--test-size", type=float, default=0.2)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    if args.n_iter < 1:
        parser.error("--n-iter must be positive")
    if args.cv_folds < 2:
        parser.error("--cv-folds must be at least 2")
    if not 0 < args.test_size < 1:
        parser.error("--test-size must be between 0 and 1")

    result = train_compare_models(
        data_path=args.data,
        report_root=args.reports_dir,
        artifact_root=args.artifacts_dir,
        n_iter=args.n_iter,
        cv_folds=args.cv_folds,
        test_size=args.test_size,
        seed=args.seed,
    )
    print(
        f"Selected exploratory candidate: {result['winner']}; "
        f"reports: {result['report_dir']}; artifact: {result['artifact_dir']}"
    )


if __name__ == "__main__":
    main()
