"""Train the churn model on the dataset the job is given and log it to MLflow.

On MiniBricks the job's dataset is downloaded to MB_DATASET_PATH, --param values arrive as MB_PARAM_*,
and the MLflow run is already open (MLFLOW_RUN_ID), so everything below is logged to it. Locally:
    MB_DATASET_PATH=data/churn.csv MLFLOW_TRACKING_URI=... python train.py
"""

import os

import mlflow
import pandas as pd
from sklearn.metrics import accuracy_score, f1_score, roc_auc_score
from sklearn.model_selection import train_test_split

from src.model import build_model

TARGET = os.environ.get("MB_PARAM_TARGET", "churned")


def main() -> None:
    df = pd.read_csv(os.environ.get("MB_DATASET_PATH", "data/churn.csv"))
    y = df.pop(TARGET)
    X_train, X_test, y_train, y_test = train_test_split(df, y, test_size=0.25, random_state=7, stratify=y)

    params = {
        "n_estimators": int(os.environ.get("MB_PARAM_N_ESTIMATORS", "200")),
        "max_depth": int(os.environ.get("MB_PARAM_MAX_DEPTH", "6")),
    }
    model = build_model(df, **params).fit(X_train, y_train)

    proba = model.predict_proba(X_test)[:, 1]
    pred = (proba >= 0.5).astype(int)
    metrics = {
        "accuracy": accuracy_score(y_test, pred),
        "f1": f1_score(y_test, pred),
        "roc_auc": roc_auc_score(y_test, proba),
    }
    mlflow.log_params(params)
    mlflow.log_metrics(metrics)
    # Tree models are saved with skops; trusting their node storage is explicit and recorded with the model.
    mlflow.sklearn.log_model(
        model, name="model", input_example=X_test.head(3), skops_trusted_types=["sklearn.tree._tree.Tree"]
    )
    print("metrics", {name: round(value, 4) for name, value in metrics.items()})


if __name__ == "__main__":
    main()
