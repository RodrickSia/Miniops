"""The model: one-hot encode text columns, pass numbers through, then a random forest."""

import pandas as pd
from sklearn.compose import make_column_transformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import OneHotEncoder


def build_model(features: pd.DataFrame, n_estimators: int = 200, max_depth: int = 6) -> Pipeline:
    categorical = features.select_dtypes(include=["object", "string", "category"]).columns.tolist()
    encode = make_column_transformer(
        (OneHotEncoder(handle_unknown="ignore"), categorical), remainder="passthrough"
    )
    forest = RandomForestClassifier(n_estimators=n_estimators, max_depth=max_depth, random_state=7)
    return make_pipeline(encode, forest)
