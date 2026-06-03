"""Mockable extraction contracts for KG writer tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable

import numpy as np


@dataclass
class NodeCandidate:
    type: str
    name: str
    description: str
    external_id: str | None = None
    embedding: np.ndarray | None = None
    importance_score: float = 1.0
    metadata: dict = field(default_factory=dict)


@dataclass
class EdgeCandidate:
    src_external_id: str
    dst_external_id: str
    type: str
    confidence: float = 1.0
    description: str = ""
    embedding: np.ndarray | None = None
    metadata: dict = field(default_factory=dict)


class FunctionExtractor:
    """Thin adapter around an injectable LLM or deterministic parser."""

    def __init__(self, extract_fn: Callable[[str], dict]):
        self.extract_fn = extract_fn

    def extract(self, text: str) -> tuple[list[NodeCandidate], list[EdgeCandidate]]:
        payload = self.extract_fn(text)
        nodes = [NodeCandidate(**item) for item in payload.get("nodes", [])]
        edges = [EdgeCandidate(**item) for item in payload.get("edges", [])]
        return nodes, edges


def coerce_candidates(
    nodes: Iterable[NodeCandidate],
    edges: Iterable[EdgeCandidate],
) -> tuple[list[NodeCandidate], list[EdgeCandidate]]:
    return list(nodes), list(edges)
