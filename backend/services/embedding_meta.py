"""Embedding model metadata stored with vectors.

Changing GEMINI_EMBEDDING_MODEL (or tenant embedding provider) requires re-indexing
all knowledge documents and identity vectors for that tenant.
"""

from __future__ import annotations

from dataclasses import dataclass

from config import settings


DEFAULT_EMBEDDING_DIMENSIONS = 768


@dataclass(frozen=True)
class EmbeddingRecord:
    vector: list[float]
    model: str
    dimensions: int
    provider: str


class VectorDimensionError(RuntimeError):
    """Query vector length does not match stored index dimension."""


def expected_embedding_dimensions() -> int:
    return DEFAULT_EMBEDDING_DIMENSIONS


def assert_query_dimensions(vector: list[float], *, stored_dimensions: int, model: str | None = None) -> None:
    if not vector:
        return
    if len(vector) != stored_dimensions:
        hint = f" (index model={model})" if model else ""
        raise VectorDimensionError(
            f"Query embedding has dimension {len(vector)} but stored index uses {stored_dimensions}{hint}. "
            "Re-index tenant knowledge after changing the embedding model."
        )