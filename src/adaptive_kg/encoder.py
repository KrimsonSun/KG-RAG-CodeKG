"""Small offline encoders used by tests and local KG scaffolds.

The project will eventually wrap sentence-transformers here, but the graph
and retrieval layers need a zero-network encoder so tests can run anywhere.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Iterable, Protocol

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
