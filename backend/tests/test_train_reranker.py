import joblib
import pandas as pd

from app.matching import MATCH_FEATURE_NAMES
from scripts.train_reranker import train_reranker


def test_training_script_splits_by_user_and_saves_model(tmp_path) -> None:
    rows = []
    for user_number in range(10):
        for job_number, label in enumerate((4, 2, 1, 0)):
            row = {
                "user_id": f"user-{user_number}",
                "job_id": f"job-{job_number}",
                "label": label,
            }
            row.update({name: 0.5 for name in MATCH_FEATURE_NAMES})
            row["skill_overlap"] = label / 4
            row["missing_critical_skill_ratio"] = 1 - label / 4
            rows.append(row)

    training_file = tmp_path / "training.csv"
    model_file = tmp_path / "models" / "reranker.joblib"
    pd.DataFrame(rows).to_csv(training_file, index=False)

    metrics = train_reranker(
        training_file,
        model_file,
        test_size=0.2,
        random_state=7,
        n_estimators=5,
    )
    artifact = joblib.load(model_file)

    assert model_file.exists()
    assert 0.0 <= metrics["ndcg_at_10"] <= 1.0
    assert artifact["features"] == list(MATCH_FEATURE_NAMES)
