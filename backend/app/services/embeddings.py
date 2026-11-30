from __future__ import annotations

import hashlib
import math
import re
import threading
from collections import OrderedDict
from typing import Iterable, Protocol, Sequence

from app.models.entities import EMBEDDING_DIMENSIONS, Job

DEFAULT_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
_WHITESPACE = re.compile(r"\s+")


class _TextEncoder(Protocol):
    def encode(
        self,
        sentences: list[str],
        *,
        convert_to_numpy: bool,
        normalize_embeddings: bool,
        show_progress_bar: bool,
    ) -> Iterable[Sequence[float]]: ...

    def get_sentence_embedding_dimension(self) -> int | None: ...


class _EmbeddableJob(Protocol):
    title: str
    company_name: str
    location: str | None
    description: str


class EmbeddingDependencyError(RuntimeError):
    """Raised when the optional embedding runtime is not installed."""


class EmbeddingService:
    """Create and cache normalized sentence-transformer embeddings."""

    def __init__(
        self,
        *,
        model_name: str = DEFAULT_EMBEDDING_MODEL,
        device: str | None = None,
        cache_size: int = 1024,
        encoder: _TextEncoder | None = None,
    ) -> None:
        if not model_name.strip():
            raise ValueError("model_name must be non-empty")
        if cache_size < 1:
            raise ValueError("cache_size must be positive")
        self.model_name = model_name.strip()
        self._device = device
        self._cache_size = cache_size
        self._encoder = encoder
        self._cache: OrderedDict[str, tuple[float, ...]] = OrderedDict()
        self._lock = threading.RLock()

    def embed_text(self, text: str) -> list[float]:
        """Return the embedding for one non-empty text."""
        return self.embed_texts([text])[0]

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed texts while reusing cached and duplicate-in-batch inputs."""
        normalized_texts = [self._normalize_text(text) for text in texts]
        if any(not text for text in normalized_texts):
            raise ValueError("embedding input text must be non-empty")
        keys = [self.content_hash(text) for text in normalized_texts]

        with self._lock:
            missing: OrderedDict[str, str] = OrderedDict()
            for key, text in zip(keys, normalized_texts):
                if key not in self._cache:
                    missing.setdefault(key, text)
            if missing:
                encoder = self._get_encoder()
                encoded = encoder.encode(
                    list(missing.values()),
                    convert_to_numpy=True,
                    normalize_embeddings=True,
                    show_progress_bar=False,
                )
                vectors = list(encoded)
                if len(vectors) != len(missing):
                    raise RuntimeError("embedding model returned an unexpected batch size")
                for key, vector in zip(missing, vectors):
                    normalized_vector = self._validate_vector(vector)
                    self._cache[key] = normalized_vector
                    self._cache.move_to_end(key)
                while len(self._cache) > self._cache_size:
                    self._cache.popitem(last=False)

            results: list[list[float]] = []
            for key in keys:
                vector = self._cache[key]
                self._cache.move_to_end(key)
                results.append(list(vector))
            return results

    def content_hash(self, text: str) -> str:
        """Hash model identity and normalized text for persistent cache invalidation."""
        normalized_text = self._normalize_text(text)
        digest_input = f"{self.model_name}\0{normalized_text}".encode("utf-8")
        return hashlib.sha256(digest_input).hexdigest()

    def job_text(self, job: _EmbeddableJob) -> str:
        """Build a stable text representation used for job embeddings."""
        title = getattr(job, "normalized_title", job.title)
        fields = (
            f"Title: {title}",
            f"Company: {job.company_name}",
            f"Location: {job.location or ''}",
            f"Description: {job.description}",
        )
        return self._normalize_text("\n".join(fields))

    def _get_encoder(self) -> _TextEncoder:
        if self._encoder is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise EmbeddingDependencyError(
                    "Install backend/requirements-ml.txt to enable embeddings"
                ) from exc
            self._encoder = SentenceTransformer(
                self.model_name,
                device=self._device,
            )
        dimensions = self._encoder.get_sentence_embedding_dimension()
        if dimensions != EMBEDDING_DIMENSIONS:
            raise ValueError(
                f"embedding model must output {EMBEDDING_DIMENSIONS} dimensions; "
                f"got {dimensions}"
            )
        return self._encoder

    @staticmethod
    def _normalize_text(text: str) -> str:
        return _WHITESPACE.sub(" ", text).strip()

    @staticmethod
    def _validate_vector(vector: Sequence[float]) -> tuple[float, ...]:
        values = tuple(float(value) for value in vector)
        if len(values) != EMBEDDING_DIMENSIONS:
            raise ValueError(
                f"embedding must contain {EMBEDDING_DIMENSIONS} dimensions"
            )
        if any(not math.isfinite(value) for value in values):
            raise ValueError("embedding values must be finite")
        norm = math.sqrt(sum(value * value for value in values))
        if norm == 0:
            raise ValueError("embedding vector must have non-zero magnitude")
        return tuple(value / norm for value in values)


def cache_job_embedding(job: Job, service: EmbeddingService) -> list[float]:
    """Assign a current cached embedding to a Job without committing its session."""
    text = service.job_text(job)
    content_hash = service.content_hash(text)
    if (
        job.embedding is not None
        and job.embedding_model == service.model_name
        and job.embedding_content_hash == content_hash
    ):
        return list(job.embedding)

    embedding = service.embed_text(text)
    job.embedding = embedding
    job.embedding_model = service.model_name
    job.embedding_content_hash = content_hash
    return embedding
