"""Small offline encoders used by tests and local KG scaffolds.

The project will eventually wrap sentence-transformers here, but the graph
and retrieval layers need a zero-network encoder so tests can run anywhere.
"""

from __future__ import annotations

import json
import hashlib
import os
import re
from dataclasses import dataclass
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


@dataclass
class OpenAICompatibleEmbeddingEncoder:
    """Embedding encoder for OpenAI-compatible `/embeddings` endpoints."""

    base_url: str
    api_key: str
    model: str
    dim: int = 0
    dimensions: int | None = None
    timeout: float = 30.0

    def encode(self, text: str) -> np.ndarray:
        payload: dict[str, object] = {
            "model": self.model,
            "input": text,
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
        embedding = data.get("data", [{}])[0].get("embedding")
        if not isinstance(embedding, list):
            raise RuntimeError("Embedding response did not include data[0].embedding")
        vector = _l2_normalize(np.asarray(embedding, dtype=np.float64))
        self.dim = len(vector)
        return vector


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
    model = os.getenv("ADAPTIVE_KG_EMBEDDING_MODEL", "")
    if provider_key == "openai":
        return OpenAICompatibleEmbeddingEncoder(
            base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            api_key=_require_env("OPENAI_API_KEY"),
            model=model or os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
            dimensions=dimensions,
            timeout=timeout,
        )
    if provider_key == "openrouter":
        return OpenAICompatibleEmbeddingEncoder(
            base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
            api_key=_require_env("OPENROUTER_API_KEY"),
            model=model or os.getenv("OPENROUTER_EMBEDDING_MODEL", "openai/text-embedding-3-small"),
            dimensions=dimensions,
            timeout=timeout,
        )
    if provider_key in {"custom", "openai_compatible", "openai-compatible"}:
        return OpenAICompatibleEmbeddingEncoder(
            base_url=os.getenv("KG_RAG_EMBEDDING_BASE_URL") or _require_env("KG_RAG_BASE_URL"),
            api_key=_require_env("KG_RAG_API_KEY"),
            model=model or _require_env("KG_RAG_EMBEDDING_MODEL"),
            dimensions=dimensions,
            timeout=timeout,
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
