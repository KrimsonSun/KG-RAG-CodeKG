"""Shared ignore rules for repo indexing, baselines, and benchmarks."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from pathlib import Path


IGNORE_FILE_NAME = ".adaptive_kgignore"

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


@dataclass(frozen=True)
class IgnoreRules:
    root: Path
    ignore_dirs: set[str]
    patterns: tuple[str, ...]

    def ignores(self, path: Path, *, is_dir: bool | None = None) -> bool:
        try:
            rel = path.relative_to(self.root).as_posix()
        except ValueError:
            return False
        if not rel or rel == ".":
            return False
        parts = rel.split("/")
        if any(part in self.ignore_dirs or part.startswith(".codex") for part in parts):
            return True
        return any(_matches_pattern(rel, pattern, is_dir=is_dir) for pattern in self.patterns)


def load_ignore_rules(root: str | Path, *, ignore_dirs: set[str] | None = None) -> IgnoreRules:
    root_path = Path(root).resolve()
    patterns = _read_ignore_file(root_path / IGNORE_FILE_NAME)
    return IgnoreRules(
        root=root_path,
        ignore_dirs=set(ignore_dirs or DEFAULT_IGNORE_DIRS),
        patterns=tuple(patterns),
    )


def _read_ignore_file(path: Path) -> list[str]:
    if not path.exists():
        return []
    patterns: list[str] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        patterns.append(line)
    return patterns


def _matches_pattern(rel: str, pattern: str, *, is_dir: bool | None) -> bool:
    normalized = pattern.strip().replace("\\", "/")
    if not normalized:
        return False
    if normalized.startswith("!"):
        # Negation is intentionally not supported yet; keep behavior simple and
        # predictable for a destructive indexing filter.
        return False
    directory_pattern = normalized.endswith("/")
    normalized = normalized.strip("/")
    if not normalized:
        return False
    parts = rel.split("/")
    if "/" not in normalized:
        if any(fnmatch.fnmatch(part, normalized) for part in parts):
            return True
        if directory_pattern and normalized in parts:
            return True
    anchored = pattern.startswith("/")
    candidate = rel if anchored else rel
    if fnmatch.fnmatch(candidate, normalized):
        return True
    if not anchored and fnmatch.fnmatch(Path(rel).name, normalized):
        return True
    if directory_pattern or is_dir:
        return rel == normalized or rel.startswith(f"{normalized}/")
    return False
