"""Small offline encoders used by tests and local KG scaffolds.

The project will eventually wrap sentence-transformers here, but the graph
and retrieval layers need a zero-network encoder so tests can run anywhere.
"""

from __future__ import annotations

import json
import hashlib
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Protocol
from urllib import request

import numpy as np

from .ema import _l2_normalize


class TextEncoder(Protocol):
    """Minimal interface for anything that maps text to a vector."""

    dim: int

    def encode(self, text: str) -> np.ndarray:
        ...


_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[\u4e00-\u9fff]+|\d+")
_CAMEL_BOUNDARY_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def code_tokens(text: str) -> list[str]:
    """Tokenize natural language mixed with code identifiers."""

    tokens: list[str] = []
    for raw in _TOKEN_RE.findall(text):
        for part in raw.replace("_", " ").replace("-", " ").split():
            for split in _CAMEL_BOUNDARY_RE.sub(" ", part).split():
                token = split.lower()
                if token:
                    tokens.append(token)
    return tokens


def expanded_code_tokens(text: str) -> set[str]:
    """Tokenize code text and add a tiny plural/singular expansion."""

    expanded = set(code_tokens(text))
    for token in list(expanded):
        if len(token) > 3 and token.endswith("s"):
            expanded.add(token[:-1])
        elif len(token) > 3:
            expanded.add(token + "s")
    return expanded


@dataclass
class HashingTextEncoder:
    """Deterministic bag-of-tokens encoder with no learned dependencies.

    It is intentionally simple: good enough for local tests and bootstrapping,
    not a replacement for sentence-transformers in Stage 2.
    """

    dim: int = 256
    binary: bool = False

    def encode(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype=np.float64)
        for token in code_tokens(text):
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            bucket = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            if self.binary:
                v[bucket] = sign
            else:
                v[bucket] += sign
        return _l2_normalize(v)

    def encode_many(self, texts: Iterable[str]) -> list[np.ndarray]:
        return [self.encode(text) for text in texts]

    def profile(self) -> dict[str, object]:
        return {
            "provider": "hashing",
            "model": "deterministic-token-hashing",
            "dim": self.dim,
            "binary": self.binary,
        }


@dataclass
class OpenAICompatibleEmbeddingEncoder:
    """Embedding encoder for OpenAI-compatible `/embeddings` endpoints."""

    provider: str
    base_url: str
    api_key: str
    model: str
    dim: int = 0
    dimensions: int | None = None
    timeout: float = 30.0
    batch_size: int = 96

    def encode(self, text: str) -> np.ndarray:
        return self.encode_many([text])[0]

    def encode_many(self, texts: Iterable[str]) -> list[np.ndarray]:
        items = list(texts)
        if not items:
            return []
        vectors: list[np.ndarray] = []
        for start in range(0, len(items), self.batch_size):
            batch = items[start:start + self.batch_size]
            vectors.extend(self._embed_batch(batch))
        return vectors

    def _embed_batch(self, texts: list[str]) -> list[np.ndarray]:
        payload: dict[str, object] = {
            "model": self.model,
            "input": texts,
            "encoding_format": "float",
        }
        if self.dimensions is not None:
            payload["dimensions"] = self.dimensions
        data = _post_json(
            f"{self.base_url.rstrip('/')}/embeddings",
            payload,
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=self.timeout,
        )
        rows = data.get("data", [])
        if not isinstance(rows, list):
            raise RuntimeError("Embedding response did not include a data list")
        rows = sorted(rows, key=lambda row: row.get("index", 0))
        vectors = []
        for row in rows:
            embedding = row.get("embedding")
            if not isinstance(embedding, list):
                raise RuntimeError("Embedding response did not include data[].embedding")
            vector = _l2_normalize(np.asarray(embedding, dtype=np.float64))
            self.dim = len(vector)
            vectors.append(vector)
        if len(vectors) != len(texts):
            raise RuntimeError(f"Embedding response returned {len(vectors)} vectors for {len(texts)} inputs")
        return vectors

    def profile(self) -> dict[str, object]:
        return {
            "provider": self.provider,
            "base_url": self.base_url.rstrip("/"),
            "model": self.model,
            "dimensions": self.dimensions,
        }


@dataclass
class GeminiEmbeddingEncoder:
    """Embedding encoder for the Gemini `embedContent` API."""

    api_key: str
    model: str = "gemini-embedding-001"
    dim: int = 0
    task_type: str = "SEMANTIC_SIMILARITY"
    timeout: float = 30.0

    def encode(self, text: str) -> np.ndarray:
        model_name = self.model if self.model.startswith("models/") else f"models/{self.model}"
        url_model = model_name.removeprefix("models/")
        data = _post_json(
            f"https://generativelanguage.googleapis.com/v1beta/models/{url_model}:embedContent",
            {
                "model": model_name,
                "content": {"parts": [{"text": text}]},
                "taskType": self.task_type,
            },
            headers={"x-goog-api-key": self.api_key},
            timeout=self.timeout,
        )
        embedding = data.get("embedding", {}).get("values")
        if not isinstance(embedding, list):
            raise RuntimeError("Gemini embedding response did not include embedding.values")
        vector = _l2_normalize(np.asarray(embedding, dtype=np.float64))
        self.dim = len(vector)
        return vector

    def profile(self) -> dict[str, object]:
        return {
            "provider": "gemini",
            "model": self.model,
            "task_type": self.task_type,
        }


def encoder_profile(encoder: TextEncoder) -> dict[str, object]:
    profile_fn = getattr(encoder, "profile", None)
    if callable(profile_fn):
        profile = dict(profile_fn())
    else:
        profile = {
            "provider": encoder.__class__.__name__,
            "model": encoder.__class__.__name__,
            "dim": getattr(encoder, "dim", None),
        }
    profile["profile_id"] = embedding_profile_id(profile)
    return profile


def embedding_profile_id(profile: dict[str, object]) -> str:
    public = {
        key: value for key, value in profile.items()
        if key not in {"profile_id"} and value is not None
    }
    body = json.dumps(public, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


@dataclass
class LocalSentenceTransformerEncoder:
    """Real semantic embeddings from a local sentence-transformers model.

    Free, offline after the first model download, and fast enough on CPU to embed
    a whole repo (no per-token API cost). Default model is the small, ~80 MB
    all-MiniLM-L6-v2 (384-dim). Override with ADAPTIVE_KG_EMBEDDING_MODEL.
    """

    model_name: str = "sentence-transformers/all-MiniLM-L6-v2"
    batch_size: int = 64
    dim: int = field(default=0, init=False)
    _model: object = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        self._ensure_model()

    def _ensure_model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name)
            self.dim = int(self._model.get_sentence_embedding_dimension())
        return self._model

    def encode(self, text: str) -> np.ndarray:
        return self.encode_many([text])[0]

    def encode_many(self, texts: Iterable[str]) -> list[np.ndarray]:
        items = list(texts)
        if not items:
            return []
        model = self._ensure_model()
        vectors = model.encode(
            items,
            batch_size=self.batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return [np.asarray(vec, dtype=np.float64) for vec in vectors]

    def profile(self) -> dict[str, object]:
        self._ensure_model()
        return {"provider": "sentence-transformers", "model": self.model_name, "dim": self.dim}


def create_text_encoder(*, dim: int = 512, provider: str | None = None) -> TextEncoder:
    """Create the repo-memory encoder.

    Default is deterministic and offline. API-backed encoders are opt-in through
    environment variables so normal indexing never spends provider credit.
    """

    _load_dotenv_if_present(Path.cwd() / ".env")
    provider_key = (provider or os.getenv("ADAPTIVE_KG_EMBEDDING_PROVIDER", "hashing")).strip().lower()
    if provider_key in {"", "hash", "hashing", "local"}:
        return HashingTextEncoder(dim=dim)
    dimensions = _optional_int(os.getenv("ADAPTIVE_KG_EMBEDDING_DIMENSIONS"))
    timeout = float(os.getenv("ADAPTIVE_KG_EMBEDDING_TIMEOUT", "30"))
    batch_size = int(os.getenv("ADAPTIVE_KG_EMBEDDING_BATCH_SIZE", "96"))
    model = os.getenv("ADAPTIVE_KG_EMBEDDING_MODEL", "")
    if provider_key in {
        "sentence-transformers", "sentence_transformers", "st", "sbert",
        "huggingface", "hf", "minilm", "local-st", "local_st", "auto",
    }:
        try:
            return LocalSentenceTransformerEncoder(
                model_name=model or "sentence-transformers/all-MiniLM-L6-v2",
                batch_size=batch_size if batch_size and batch_size <= 256 else 64,
            )
        except Exception as exc:  # torch/sentence-transformers not installed
            print(
                f"[adaptive_kg] local embedding model unavailable ({type(exc).__name__}: {exc}); "
                "falling back to the offline hashing encoder. Install the 'embed' extra "
                "(pip install sentence-transformers) for local semantic embeddings.",
                file=sys.stderr,
            )
            return HashingTextEncoder(dim=dim)
    if provider_key == "openai":
        return OpenAICompatibleEmbeddingEncoder(
            provider="openai",
            base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            api_key=_require_env("OPENAI_API_KEY"),
            model=model or os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
            dimensions=dimensions,
            timeout=timeout,
            batch_size=batch_size,
        )
    if provider_key == "openrouter":
        return OpenAICompatibleEmbeddingEncoder(
            provider="openrouter",
            base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
            api_key=_require_env("OPENROUTER_API_KEY"),
            model=model or os.getenv("OPENROUTER_EMBEDDING_MODEL", "openai/text-embedding-3-small"),
            dimensions=dimensions,
            timeout=timeout,
            batch_size=batch_size,
        )
    if provider_key in {"custom", "openai_compatible", "openai-compatible"}:
        return OpenAICompatibleEmbeddingEncoder(
            provider="custom",
            base_url=os.getenv("KG_RAG_EMBEDDING_BASE_URL") or _require_env("KG_RAG_BASE_URL"),
            api_key=_require_env("KG_RAG_API_KEY"),
            model=model or _require_env("KG_RAG_EMBEDDING_MODEL"),
            dimensions=dimensions,
            timeout=timeout,
            batch_size=batch_size,
        )
    if provider_key == "gemini":
        return GeminiEmbeddingEncoder(
            api_key=_require_env("GEMINI_API_KEY"),
            model=model or os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001"),
            task_type=os.getenv("GEMINI_EMBEDDING_TASK_TYPE", "SEMANTIC_SIMILARITY"),
            timeout=timeout,
        )
    raise ValueError(f"Unsupported embedding provider: {provider_key}")


def _post_json(url: str, payload: dict[str, object], *, headers: dict[str, str], timeout: float) -> dict:
    if not url:
        raise RuntimeError("Embedding base URL is required")
    body = json.dumps(payload).encode("utf-8")
    req = request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            **headers,
        },
        method="POST",
    )
    with request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _optional_int(value: str | None) -> int | None:
    if value is None or not value.strip():
        return None
    return int(value)


def _require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"{name} is required for the selected embedding provider.")
    return value


def _load_dotenv_if_present(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key or key in os.environ:
            continue
        os.environ[key] = value.strip().strip('"').strip("'")
