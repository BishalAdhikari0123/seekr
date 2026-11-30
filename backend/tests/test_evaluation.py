import pytest

from app.evaluation import evaluate_ranking, score_gap_by_group


def test_evaluate_ranking_reports_metrics_and_skips_queries_without_relevance() -> None:
    result = evaluate_ranking(
        [
            {"user_id": "u1", "job_id": "j1", "label": 4, "score": 0.9},
            {"user_id": "u1", "job_id": "j2", "label": 2, "score": 0.8},
            {"user_id": "u1", "job_id": "j3", "label": 0, "score": 0.1},
            {"user_id": "u2", "job_id": "j1", "label": 0, "score": 0.7},
        ],
        k=1,
    )

    assert result.ndcg_at_k == 1.0
    assert result.precision_at_k == 1.0
    assert result.recall_at_k == 0.5
    assert result.evaluated_queries == 1
    assert result.skipped_queries == 1


def test_evaluate_ranking_validates_duplicate_pairs_and_grades() -> None:
    duplicate = [
        {"user_id": "u1", "job_id": "j1", "label": 2, "score": 0.9},
        {"user_id": "u1", "job_id": "j1", "label": 1, "score": 0.8},
    ]
    with pytest.raises(ValueError, match="must be unique"):
        evaluate_ranking(duplicate)

    invalid_grade = [
        {"user_id": "u1", "job_id": "j1", "label": 5, "score": 0.9},
    ]
    with pytest.raises(ValueError, match="grades from 0 to 4"):
        evaluate_ranking(invalid_grade)


def test_score_gap_weights_users_equally_and_keeps_groups_audit_only() -> None:
    result = score_gap_by_group(
        [
            {"user_id": "u1", "audit_group": "A", "score": 0.9},
            {"user_id": "u1", "audit_group": "A", "score": 0.7},
            {"user_id": "u2", "audit_group": "A", "score": 0.6},
            {"user_id": "u3", "audit_group": "B", "score": 0.4},
            {"user_id": "u4", "audit_group": "B", "score": 0.2},
        ]
    )

    assert result.max_mean_score_gap == pytest.approx(0.4)
    assert [(group.group, group.user_count) for group in result.groups] == [
        ("A", 2),
        ("B", 2),
    ]
    with pytest.raises(ValueError, match="must not be model features"):
        score_gap_by_group(
            [
                {
                    "user_id": "u1",
                    "embedding_similarity": "group-a",
                    "score": 0.9,
                }
            ],
            group_column="embedding_similarity",
        )


def test_score_gap_rejects_conflicting_user_group_assignments() -> None:
    with pytest.raises(ValueError, match="exactly one audit group"):
        score_gap_by_group(
            [
                {"user_id": "u1", "audit_group": "A", "score": 0.8},
                {"user_id": "u1", "audit_group": "B", "score": 0.6},
            ]
        )
