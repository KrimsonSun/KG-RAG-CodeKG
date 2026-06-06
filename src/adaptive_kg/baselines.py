"""Offline retrieval baselines for code-graph tests and diagnostics."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .ema import cosine
from .encoder import HashingTextEncoder, TextEncoder, code_tokens

DEFAULT_IGNORE_DIRS = {
    ".git",
    ".claude",
    ".cache",
    ".adaptive_kg",
    ".mypy_cache",
    ".next",
    ".pytest_cache",
    ".ruff_cache",
    ".turbo",
    ".venv",
    "__pycache__",
    "cache",
    "coverage",
    "dist",
    "build",
    "logs",
    "node_modules",
    "out",
    "output",
    "outputs",
    "results",
}


@dataclass
class Chunk:
    id: str
    text: str


@dataclass
class BaselineHit:
    chunk: Chunk
    score: float


class KeywordChunkRetriever:
    """A tiny grep-like baseline over fixed-size file chunks."""

    def __init__(self, chunks: list[Chunk]) -> None:
        self.chunks = chunks

    @classmethod
    def from_root(cls, root: str | Path, *, max_lines: int = 40) -> "KeywordChunkRetriever":
        return cls(_chunks_from_root(root, max_lines=max_lines))

    def search(self, query: str, *, top_k: int = 5) -> list[BaselineHit]:
        q = set(code_tokens(query))
        hits: list[BaselineHit] = []
        for chunk in self.chunks:
            t = set(code_tokens(chunk.text))
            score = 0.0 if not q else len(q & t) / len(q)
            hits.append(BaselineHit(chunk, score))
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return hits[:top_k]


class FlatVectorChunkRetriever:
    """Vector search over chunks, without graph expansion or symbol nodes."""

    def __init__(self, chunks: list[Chunk], encoder: TextEncoder | None = None) -> None:
        self.chunks = chunks
        self.encoder = encoder or HashingTextEncoder()
        self.embeddings = [self.encoder.encode(chunk.text) for chunk in chunks]

    @classmethod
    def from_root(
        cls,
        root: str | Path,
        *,
        max_lines: int = 40,
        encoder: TextEncoder | None = None,
    ) -> "FlatVectorChunkRetriever":
        return cls(_chunks_from_root(root, max_lines=max_lines), encoder=encoder)

    def search(self, query: str, *, top_k: int = 5) -> list[BaselineHit]:
        q = self.encoder.encode(query)
        hits = [
            BaselineHit(chunk=chunk, score=cosine(q, emb))
            for chunk, emb in zip(self.chunks, self.embeddings)
        ]
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return hits[:top_k]


def _chunks_from_root(root: str | Path, *, max_lines: int) -> list[Chunk]:
    root_path = Path(root)
    chunks: list[Chunk] = []
    paths: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root_path):
        dirnames[:] = [
            name for name in dirnames
            if name not in DEFAULT_IGNORE_DIRS and not name.startswith(".codex")
        ]
        base = Path(dirpath)
        for filename in filenames:
            path = base / filename
            if path.suffix in {".py", ".md", ".txt", ".toml", ".yaml", ".yml", ".json", ".js", ".jsx", ".cjs", ".mjs", ".ts", ".tsx", ".java"}:
                paths.append(path)
    for path in sorted(paths):
        rel = path.relative_to(root_path).as_posix()
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for start in range(0, len(lines), max_lines):
            end = min(start + max_lines, len(lines))
            body = "\n".join(lines[start:end])
            chunks.append(Chunk(id=f"{rel}:{start + 1}-{end}", text=f"{rel}:{start + 1}-{end}\n{body}"))
    return chunks
