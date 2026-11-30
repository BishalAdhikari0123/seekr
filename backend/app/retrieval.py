from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from sqlalchemy import Select, select
from sqlalchemy.orm import Session, selectinload

from app.models.entities import EMBEDDING_DIMENSIONS, Job


@dataclass(frozen=True)
class RetrievedJob:
    job: Job
    similarity: float


def build_retrieval_statement(
    query_embedding: Sequence[float],
    *,
    model_name: str,
    limit: int = 50,
) -> Select[tuple[Job, float]]:
    """Build a model-scoped cosine-nearest-neighbor query for pgvector."""
    if not model_name.strip():
        raise ValueError("model_name must be non-empty")
    if limit < 1 or limit > 1000:
        raise ValueError("limit must be between 1 and 1000")
    vector = [float(value) for value in query_embedding]
    if len(vector) != EMBEDDING_DIMENSIONS:
        raise ValueError(
            f"query embedding must contain {EMBEDDING_DIMENSIONS} dimensions"
        )
    if any(not math.isfinite(value) for value in vector):
        raise ValueError("query embedding values must be finite")
    if not any(vector):
        raise ValueError("query embedding must have non-zero magnitude")

    distance = Job.embedding.cosine_distance(vector).label("cosine_distance")
    return (
        select(Job, distance)
        .options(selectinload(Job.skills))
        .where(
            Job.embedding.is_not(None),
            Job.embedding_model == model_name.strip(),
        )
        .order_by(distance)
        .limit(limit)
    )


def retrieve_similar_jobs(
    session: Session,
    query_embedding: Sequence[float],
    *,
    model_name: str,
    limit: int = 50,
) -> list[RetrievedJob]:
    """Retrieve the closest jobs embedded by the same model as the query."""
    statement = build_retrieval_statement(
        query_embedding,
        model_name=model_name,
        limit=limit,
    )
    rows = session.execute(statement).all()
    return [
        RetrievedJob(job=job, similarity=1.0 - float(distance))
        for job, distance in rows
    ]
