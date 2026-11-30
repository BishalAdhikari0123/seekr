from datetime import datetime, timezone

import pytest

from app.models.entities import EMBEDDING_DIMENSIONS, Job
from app.services.embeddings import EmbeddingService, cache_job_embedding


class FakeEncoder:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def get_sentence_embedding_dimension(self) -> int:
        return EMBEDDING_DIMENSIONS

    def encode(
        self,
        sentences: list[str],
        *,
        convert_to_numpy: bool,
        normalize_embeddings: bool,
        show_progress_bar: bool,
    ) -> list[list[float]]:
        self.calls.append(sentences)
        vectors = []
        for text in sentences:
            vector = [0.0] * EMBEDDING_DIMENSIONS
            vector[0] = float(len(text))
            vector[1] = float(sum(map(ord, text)))
            vectors.append(vector)
        return vectors


def make_job() -> Job:
    return Job(
        source="test",
        source_job_id="1",
        title="Data Scientist",
        company_name="Example",
        description="Build models",
        canonical_url="https://example.test/jobs/1",
        fetched_at=datetime.now(timezone.utc),
    )


def test_embedding_service_reuses_cached_text_and_deduplicates_batch() -> None:
    encoder = FakeEncoder()
    service = EmbeddingService(encoder=encoder)

    results = service.embed_texts(["same text", "same text", "other text"])

    assert len(encoder.calls) == 1
    assert encoder.calls[0] == ["same text", "other text"]
    assert results[0] == results[1]


def test_job_embedding_cache_invalidates_when_content_changes() -> None:
    encoder = FakeEncoder()
    service = EmbeddingService(encoder=encoder)
    job = make_job()

    first = cache_job_embedding(job, service)
    cached = cache_job_embedding(job, service)
    job.description = "Build ranking models"
    refreshed = cache_job_embedding(job, service)

    assert first == cached
    assert first != refreshed
    assert len(encoder.calls) == 2
    assert job.embedding_model == service.model_name
    assert job.embedding_content_hash == service.content_hash(service.job_text(job))


def test_embedding_service_rejects_empty_text_and_wrong_dimensions() -> None:
    service = EmbeddingService(encoder=FakeEncoder())
    with pytest.raises(ValueError, match="non-empty"):
        service.embed_text("  ")

    with pytest.raises(ValueError, match="dimensions"):
        service._validate_vector([1.0])
    with pytest.raises(ValueError, match="non-zero"):
        service._validate_vector([0.0] * EMBEDDING_DIMENSIONS)
