"""Vector plumbing for embeddings-based memory recall (future-scope item 4).

This module is deliberately model-free. Tara currently ships no local
text-embedding model or runtime (requirements.txt is certifi /
faster-whisper / Pillow; sherpa-onnx is an optional, user-installed
*speaker* embedding engine; Ollama is wired for chat only), so nothing
here pretends to produce semantic vectors. It provides only:

- the ``EmbeddingProvider`` contract a real model adapter must satisfy,
- validation / float32 packing of vectors supplied by such a provider
  (or injected by tests), and
- cosine similarity used by ``Memory.embedding_search``.

``Memory`` gates every automatic use behind a feature flag that is OFF
by default (``TARA_MEMORY_EMBEDDINGS=1`` or the ``embeddings_enabled``
constructor argument) and a provider must also be injected before any
text is embedded or any semantic ranking happens. With the flag off,
``relevant_memories`` is exactly the previous FTS5 / token-overlap
behaviour. In Tauri mode the Rust storage broker has no text-embedding
operation, so embeddings are a documented no-op there until the broker
grows one (see ``Memory.store_embedding``).

Wiring a real model later means implementing ``EmbeddingProvider``
(e.g. an Ollama ``/api/embed`` adapter once an embedding model such as
nomic-embed-text is pulled, or a bundled ONNX sentence encoder run
through the same optional-runtime pattern as ``tara/speaker.py``) and
passing it to ``Memory``; no storage or retrieval code changes.
"""

from __future__ import annotations

import math
import struct
from typing import Protocol, Sequence

# Upper bound guards against a misbehaving provider storing unbounded
# blobs; real sentence encoders are 256-4096 dimensional.
MAX_DIMENSION = 8192

EMBEDDING_KINDS = ("teaching", "episode")


class EmbeddingProvider(Protocol):
    """Contract for a local text-embedding model adapter.

    ``model_id`` must change whenever the model (or its dimension)
    changes: stored vectors are keyed by it, and vectors from different
    models are never compared with each other.
    """

    model_id: str

    def embed(self, text: str) -> list[float]:
        """Return the embedding vector for ``text``."""
        ...


def validate_vector(vector: Sequence[float]) -> list[float]:
    """Return ``vector`` as a list of finite floats, or raise ValueError."""
    if isinstance(vector, (str, bytes)) or not hasattr(vector, "__len__"):
        raise ValueError("An embedding must be a sequence of numbers.")
    values = []
    for value in vector:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("An embedding must contain only numbers.")
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("An embedding must contain only finite numbers.")
        values.append(number)
    if not values:
        raise ValueError("An embedding must not be empty.")
    if len(values) > MAX_DIMENSION:
        raise ValueError(f"An embedding must have at most {MAX_DIMENSION} dimensions.")
    if math.sqrt(sum(value * value for value in values)) == 0.0:
        raise ValueError("An embedding must not be the zero vector.")
    return values


def pack_vector(vector: Sequence[float]) -> bytes:
    """Pack a validated vector as little-endian float32."""
    values = validate_vector(vector)
    return struct.pack(f"<{len(values)}f", *values)


def unpack_vector(blob: bytes, dimension: int) -> list[float] | None:
    """Unpack a stored vector; return None if the blob is malformed.

    A malformed or dimension-mismatched row is skipped by retrieval
    rather than failing the whole recall.
    """
    if dimension <= 0 or len(blob) != 4 * dimension:
        return None
    values = list(struct.unpack(f"<{dimension}f", blob))
    if not all(math.isfinite(value) for value in values):
        return None
    return values


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float | None:
    """Cosine similarity, or None when dimensions differ / a norm is 0."""
    if len(left) != len(right) or not left:
        return None
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0.0 or right_norm == 0.0:
        return None
    return dot / (left_norm * right_norm)
