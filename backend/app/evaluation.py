from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import math

from app.matching import MATCH_FEATURE_NAMES


@dataclass(frozen=True)
class RankingEvaluation:
    """Mean ranking quality across queries that contain relevant jobs."""

    ndcg_at_k: float | None
    precision_at_k: float | None
    recall_at_k: float | None
    evaluated_queries: int
    skipped_queries: int
    k: int


@dataclass(frozen=True)
class GroupMeanScore:
    """Per-group mean of user-level average recommendation scores."""

    group: str
    mean_score: float
    user_count: int


@dataclass(frozen=True)
class GroupScoreGap:
    """Descriptive score difference across audit groups, not a fairness verdict."""

    groups: tuple[GroupMeanScore, ...]
    max_mean_score_gap: float | None


def _finite_number(value: object, field_name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be a finite number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field_name} must be a finite number") from None
    if not math.isfinite(number):
        raise ValueError(f"{field_name} must be a finite number")
    return number


def _relevance(value: object) -> int:
    relevance = _finite_number(value, "label")
    if not relevance.is_integer() or not 0 <= relevance <= 4:
        raise ValueError("labels must be integer relevance grades from 0 to 4")
    return int(relevance)


def evaluate_ranking(
    records: Iterable[Mapping[str, object]],
    *,
    query_column: str = "user_id",
    job_column: str = "job_id",
    label_column: str = "label",
    score_column: str = "score",
    k: int = 10,
    relevant_threshold: int = 1,
) -> RankingEvaluation:
    """Compute NDCG@k, precision@k, and recall@k for per-user job rankings.

    Queries without any relevant jobs are excluded from all three means and
    included in ``skipped_queries``. Precision divides by the available number
    of jobs up to k, and relevance grades use exponential NDCG gain.
    """
    if k < 1:
        raise ValueError("k must be at least 1")
    if not 1 <= relevant_threshold <= 4:
        raise ValueError("relevant_threshold must be between 1 and 4")

    grouped: dict[str, list[tuple[str, int, float]]] = defaultdict(list)
    seen_jobs: set[tuple[str, str]] = set()
    required = (query_column, job_column, label_column, score_column)
    for row in records:
        missing = [column for column in required if column not in row]
        if missing:
            raise ValueError(f"evaluation data is missing columns: {missing}")
        query_id = row[query_column]
        job_id = row[job_column]
        if query_id is None or not str(query_id).strip():
            raise ValueError(f"{query_column} must not be empty")
        if job_id is None or not str(job_id).strip():
            raise ValueError(f"{job_column} must not be empty")

        query_key = str(query_id)
        job_key = str(job_id)
        pair = (query_key, job_key)
        if pair in seen_jobs:
            raise ValueError("each query and job pair must be unique")
        seen_jobs.add(pair)
        grouped[query_key].append(
            (
                job_key,
                _relevance(row[label_column]),
                _finite_number(row[score_column], score_column),
            )
        )

    ndcg_scores: list[float] = []
    precision_scores: list[float] = []
    recall_scores: list[float] = []
    skipped_queries = 0
    for rows in grouped.values():
        relevant_count = sum(
            label >= relevant_threshold for _, label, _ in rows
        )
        if not relevant_count:
            skipped_queries += 1
            continue

        ranked = sorted(rows, key=lambda row: (-row[2], row[0]))
        top_rows = ranked[:k]
        hits = sum(label >= relevant_threshold for _, label, _ in top_rows)
        precision_scores.append(hits / len(top_rows))
        recall_scores.append(hits / relevant_count)

        ideal_labels = sorted((label for _, label, _ in rows), reverse=True)[:k]
        dcg = sum(
            (2**label - 1) / math.log2(rank + 2)
            for rank, (_, label, _) in enumerate(top_rows)
        )
        ideal_dcg = sum(
            (2**label - 1) / math.log2(rank + 2)
            for rank, label in enumerate(ideal_labels)
        )
        ndcg_scores.append(dcg / ideal_dcg if ideal_dcg else 0.0)

    evaluated_queries = len(ndcg_scores)
    if not evaluated_queries:
        return RankingEvaluation(
            ndcg_at_k=None,
            precision_at_k=None,
            recall_at_k=None,
            evaluated_queries=0,
            skipped_queries=skipped_queries,
            k=k,
        )
    return RankingEvaluation(
        ndcg_at_k=sum(ndcg_scores) / evaluated_queries,
        precision_at_k=sum(precision_scores) / evaluated_queries,
        recall_at_k=sum(recall_scores) / evaluated_queries,
        evaluated_queries=evaluated_queries,
        skipped_queries=skipped_queries,
        k=k,
    )


def score_gap_by_group(
    records: Iterable[Mapping[str, object]],
    *,
    group_column: str = "audit_group",
    user_column: str = "user_id",
    score_column: str = "score",
) -> GroupScoreGap:
    """Report a descriptive max/min gap in mean user-level scores.

    Group membership is audit-only. It is rejected when named as a matching
    feature, and users with more job rows do not receive extra group weight.
    """
    if group_column in MATCH_FEATURE_NAMES:
        raise ValueError("audit group columns must not be model features")

    user_groups: dict[str, str] = {}
    user_scores: dict[str, list[float]] = defaultdict(list)
    required = (group_column, user_column, score_column)
    for row in records:
        missing = [column for column in required if column not in row]
        if missing:
            raise ValueError(f"audit data is missing columns: {missing}")
        raw_group = row[group_column]
        raw_user = row[user_column]
        if raw_group is None or not str(raw_group).strip():
            raise ValueError(f"{group_column} must not be empty")
        if raw_user is None or not str(raw_user).strip():
            raise ValueError(f"{user_column} must not be empty")
        group = str(raw_group).strip()
        user = str(raw_user)
        existing_group = user_groups.setdefault(user, group)
        if existing_group != group:
            raise ValueError("each user must have exactly one audit group")
        user_scores[user].append(_finite_number(row[score_column], score_column))

    scores_by_group: dict[str, list[float]] = defaultdict(list)
    for user, scores in user_scores.items():
        scores_by_group[user_groups[user]].append(sum(scores) / len(scores))
    summaries = tuple(
        GroupMeanScore(
            group=group,
            mean_score=sum(scores) / len(scores),
            user_count=len(scores),
        )
        for group, scores in sorted(scores_by_group.items())
    )
    gap = (
        max(item.mean_score for item in summaries)
        - min(item.mean_score for item in summaries)
        if len(summaries) >= 2
        else None
    )
    return GroupScoreGap(groups=summaries, max_mean_score_gap=gap)
