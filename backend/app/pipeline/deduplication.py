from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Mapping, Sequence

from rapidfuzz.fuzz import token_set_ratio

from app.pipeline.cleaning import CleanedJob


@dataclass(frozen=True)
class DuplicateMatch:
    canonical_key: str
    duplicate_key: str
    title_similarity: float
    embedding_similarity: float | None


@dataclass(frozen=True)
class DeduplicationResult:
    unique_jobs: list[CleanedJob]
    duplicates: list[DuplicateMatch]


@dataclass(frozen=True)
class DeduplicationConfig:
    title_similarity_threshold: float = 93.0
    embedding_similarity_threshold: float = 0.96
    location_similarity_threshold: float = 85.0

    def __post_init__(self) -> None:
        for field_name in (
            "title_similarity_threshold",
            "location_similarity_threshold",
        ):
            value = getattr(self, field_name)
            if not 0 <= value <= 100:
                raise ValueError(f"{field_name} must be between 0 and 100")
        if not -1 <= self.embedding_similarity_threshold <= 1:
            raise ValueError("embedding_similarity_threshold must be between -1 and 1")


def job_key(job: CleanedJob) -> str:
    return f"{job.source}:{job.source_job_id}"


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float | None:
    """Return cosine similarity, or None for a zero-length vector."""
    if len(left) != len(right):
        raise ValueError("embedding vectors must have equal dimensions")
    if not left:
        return None
    if any(not math.isfinite(value) for value in (*left, *right)):
        raise ValueError("embedding vectors must contain only finite values")
    dot_product = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        return None
    return max(-1.0, min(1.0, dot_product / (left_norm * right_norm)))


def _locations_compatible(
    left: CleanedJob,
    right: CleanedJob,
    threshold: float,
) -> bool:
    if left.work_mode and right.work_mode:
        known_modes = {"remote", "hybrid", "on_site"}
        if (
            left.work_mode in known_modes
            and right.work_mode in known_modes
            and left.work_mode != right.work_mode
        ):
            return False
    if not left.location or not right.location:
        return True
    if left.location.casefold() == right.location.casefold():
        return True
    return token_set_ratio(left.location.casefold(), right.location.casefold()) >= threshold


def _duplicate_score(
    left: CleanedJob,
    right: CleanedJob,
    embeddings: Mapping[str, Sequence[float]],
    config: DeduplicationConfig,
) -> tuple[bool, float, float | None]:
    title_score = token_set_ratio(left.normalized_title, right.normalized_title)
    if left.canonical_url and left.canonical_url == right.canonical_url:
        return True, 100.0, None
    if left.company_key != right.company_key:
        return False, title_score, None
    if not _locations_compatible(
        left, right, config.location_similarity_threshold
    ):
        return False, title_score, None

    left_embedding = embeddings.get(job_key(left))
    right_embedding = embeddings.get(job_key(right))
    embedding_score = (
        cosine_similarity(left_embedding, right_embedding)
        if left_embedding is not None and right_embedding is not None
        else None
    )
    is_duplicate = (
        title_score >= config.title_similarity_threshold
        or (
            embedding_score is not None
            and embedding_score >= config.embedding_similarity_threshold
        )
    )
    return is_duplicate, title_score, embedding_score


def deduplicate_jobs(
    jobs: list[CleanedJob],
    *,
    embeddings: Mapping[str, Sequence[float]] | None = None,
    config: DeduplicationConfig | None = None,
) -> DeduplicationResult:
    """Keep the freshest posting in each fuzzy/embedding-matched duplicate set."""
    selected_config = config or DeduplicationConfig()
    job_embeddings = embeddings or {}
    ordered = sorted(
        enumerate(jobs),
        key=lambda item: (item[1].fetched_at, -item[0]),
        reverse=True,
    )
    selected: list[tuple[int, CleanedJob]] = []
    selected_by_company: dict[str, list[CleanedJob]] = {}
    selected_by_url: dict[str, list[CleanedJob]] = {}
    duplicate_matches: list[DuplicateMatch] = []

    for original_index, candidate in ordered:
        match: tuple[CleanedJob, float, float | None] | None = None
        candidates = (
            selected_by_url.get(candidate.canonical_url, [])
            if candidate.canonical_url
            else []
        )
        if not candidates:
            candidates = selected_by_company.get(candidate.company_key, [])
        for canonical in candidates:
            is_duplicate, title_score, embedding_score = _duplicate_score(
                canonical,
                candidate,
                job_embeddings,
                selected_config,
            )
            if is_duplicate:
                match = (canonical, title_score, embedding_score)
                break
        if match is None:
            selected.append((original_index, candidate))
            selected_by_company.setdefault(candidate.company_key, []).append(candidate)
            if candidate.canonical_url:
                selected_by_url.setdefault(candidate.canonical_url, []).append(candidate)
            continue
        canonical, title_score, embedding_score = match
        duplicate_matches.append(
            DuplicateMatch(
                canonical_key=job_key(canonical),
                duplicate_key=job_key(candidate),
                title_similarity=title_score,
                embedding_similarity=embedding_score,
            )
        )

    unique_jobs = [job for _, job in sorted(selected, key=lambda item: item[0])]
    return DeduplicationResult(
        unique_jobs=unique_jobs,
        duplicates=duplicate_matches,
    )
