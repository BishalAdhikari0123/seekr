"""Train a grouped LightGBM LambdaRank model from labeled job matches.

Expected labels are ordinal relevance grades from 0 to 4. `user_id` is used
only to group and split queries; it is never passed as a model feature.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Sequence

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import ndcg_score
from sklearn.model_selection import GroupShuffleSplit

from app.matching import MATCH_FEATURE_NAMES

_REQUIRED_COLUMNS = {"user_id", "job_id", "label", *MATCH_FEATURE_NAMES}


def _ordered_groups(frame: pd.DataFrame) -> tuple[pd.DataFrame, list[int]]:
    ordered = frame.sort_values(["user_id", "job_id"], kind="stable")
    group_sizes = ordered.groupby("user_id", sort=False).size().tolist()
    return ordered, group_sizes


def mean_ndcg_at_10(labels: np.ndarray, predictions: np.ndarray, groups: Sequence[int]) -> float:
    scores: list[float] = []
    offset = 0
    for group_size in groups:
        if group_size > 0:
            group_labels = labels[offset : offset + group_size]
            group_predictions = predictions[offset : offset + group_size]
            scores.append(
                float(
                    ndcg_score(
                        [group_labels],
                        [group_predictions],
                        k=min(10, group_size),
                    )
                )
            )
        offset += group_size
    return sum(scores) / len(scores) if scores else 0.0


def train_reranker(
    input_path: Path,
    output_path: Path,
    *,
    test_size: float = 0.2,
    random_state: int = 42,
    n_estimators: int = 200,
) -> dict[str, float]:
    """Train and save a LambdaRank model while splitting on user groups."""
    if not 0 < test_size < 1:
        raise ValueError("test_size must be between 0 and 1")
    frame = pd.read_csv(input_path)
    missing = _REQUIRED_COLUMNS - set(frame.columns)
    if missing:
        raise ValueError(f"training data is missing columns: {sorted(missing)}")
    if frame.empty:
        raise ValueError("training data must contain at least one labeled row")
    if frame[list(MATCH_FEATURE_NAMES)].isnull().any().any():
        raise ValueError("model feature values must not be null")
    if frame["label"].isnull().any():
        raise ValueError("labels must not be null")
    try:
        labels = pd.to_numeric(frame["label"], errors="raise")
    except (TypeError, ValueError):
        raise ValueError("labels must be numeric relevance grades") from None
    if not labels.between(0, 4).all() or not np.equal(labels, np.floor(labels)).all():
        raise ValueError("labels must be integer relevance grades from 0 to 4")
    frame["label"] = labels
    if frame[["user_id", "job_id"]].isnull().any().any():
        raise ValueError("user_id and job_id must not be null")
    if frame["user_id"].nunique() < 2:
        raise ValueError("at least two distinct users are required for grouped validation")
    if not np.isfinite(frame[list(MATCH_FEATURE_NAMES)].to_numpy(dtype=float)).all():
        raise ValueError("model feature values must be finite")

    splitter = GroupShuffleSplit(
        n_splits=1,
        test_size=test_size,
        random_state=random_state,
    )
    train_indices, test_indices = next(
        splitter.split(frame, frame["label"], groups=frame["user_id"])
    )
    train_frame, train_groups = _ordered_groups(frame.iloc[train_indices])
    test_frame, test_groups = _ordered_groups(frame.iloc[test_indices])

    model = lgb.LGBMRanker(
        objective="lambdarank",
        n_estimators=n_estimators,
        learning_rate=0.05,
        num_leaves=31,
        random_state=random_state,
        verbosity=-1,
    )
    model.fit(
        train_frame[list(MATCH_FEATURE_NAMES)],
        train_frame["label"].astype(int),
        group=train_groups,
    )
    predictions = model.predict(test_frame[list(MATCH_FEATURE_NAMES)])
    ndcg = mean_ndcg_at_10(
        test_frame["label"].to_numpy(dtype=int),
        predictions,
        test_groups,
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {
            "model": model,
            "features": list(MATCH_FEATURE_NAMES),
            "ndcg_at_10": ndcg,
            "random_state": random_state,
        },
        output_path,
    )
    return {"ndcg_at_10": ndcg}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Labeled match CSV")
    parser.add_argument("--output", type=Path, required=True, help="Model artifact path")
    parser.add_argument("--test-size", type=float, default=0.2)
    parser.add_argument("--random-state", type=int, default=42)
    parser.add_argument("--n-estimators", type=int, default=200)
    args = parser.parse_args(argv)
    metrics = train_reranker(
        args.input,
        args.output,
        test_size=args.test_size,
        random_state=args.random_state,
        n_estimators=args.n_estimators,
    )
    print(json.dumps(metrics, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
