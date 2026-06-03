"""In-memory knowledge graph primitives for algorithm-first KG-RAG tests."""

from __future__ import annotations

import pickle
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import numpy as np

from .ema import NodeMemory, cosine


@dataclass
class KGNode:
    id: str
    type: str
    name: str
    description: str
    memory: NodeMemory
    created_at: float
    last_updated_at: float
    importance_score: float = 1.0
    metadata: dict = field(default_factory=dict)


@dataclass
class KGEdge:
    id: str
    src: str
    dst: str
    type: str
    confidence: float = 1.0
    valid_from: float = field(default_factory=time.time)
    valid_to: float | None = None
    description: str = ""
    embedding: np.ndarray | None = None
    metadata: dict = field(default_factory=dict)


@dataclass
class Subgraph:
    nodes: list[KGNode]
    edges: list[KGEdge]
    seed_scores: dict[str, float] = field(default_factory=dict)


class InMemoryKG:
    """Tiny graph store with pickle persistence.

    The class deliberately avoids graph DB dependencies. It is the narrow
    contract higher-level algorithms can target before swapping storage later.
    """

    def __init__(self) -> None:
        self.nodes: dict[str, KGNode] = {}
        self.edges: dict[str, KGEdge] = {}
        self.external_index: dict[str, str] = {}
        self.edge_index: dict[tuple[str, str, str], str] = {}
        self.adjacency_index: dict[str, set[str]] = {}
        self.metadata: dict = {}

    def add_node(
        self,
        type: str,
        name: str,
        description: str,
        embedding: np.ndarray,
        *,
        id: str | None = None,
        external_id: str | None = None,
        importance_score: float = 1.0,
        metadata: dict | None = None,
    ) -> KGNode:
        now = time.time()
        node = KGNode(
            id=id or str(uuid.uuid4()),
            type=type,
            name=name,
            description=description,
            memory=NodeMemory(embedding=np.asarray(embedding, dtype=np.float64)),
            created_at=now,
            last_updated_at=now,
            importance_score=importance_score,
            metadata=dict(metadata or {}),
        )
        self.nodes[node.id] = node
        if external_id is not None:
            self.external_index[external_id] = node.id
            node.metadata["external_id"] = external_id
        return node

    def get_by_external_id(self, external_id: str) -> KGNode | None:
        node_id = self.external_index.get(external_id)
        if node_id is None:
            return None
        return self.nodes.get(node_id)

    def remove_node(self, node_id: str) -> bool:
        """Physically remove a node and all incident active/inactive edges."""

        node = self.nodes.pop(node_id, None)
        if node is None:
            return False
        external_id = node.metadata.get("external_id")
        if external_id is not None and self.external_index.get(external_id) == node_id:
            self.external_index.pop(external_id, None)
        for key, indexed_id in list(self.external_index.items()):
            if indexed_id == node_id:
                self.external_index.pop(key, None)
        for edge_id, edge in list(self.edges.items()):
            if edge.src == node_id or edge.dst == node_id:
                self.remove_edge(edge_id)
        return True

    def remove_nodes(self, node_ids: Iterable[str]) -> int:
        removed = 0
        for node_id in list(node_ids):
            removed += int(self.remove_node(node_id))
        return removed

    def remove_nodes_by_path(self, path: str) -> int:
        node_ids = [
            node.id for node in self.nodes.values()
            if node.metadata.get("path") == path
        ]
        return self.remove_nodes(node_ids)

    def find_similar(
        self,
        embedding: np.ndarray,
        *,
        type: str | None = None,
        threshold: float = 0.85,
    ) -> tuple[KGNode | None, float]:
        best_node: KGNode | None = None
        best_score = -1.0
        for node in self.nodes.values():
            if type is not None and node.type != type:
                continue
            score = cosine(node.memory.embedding, embedding)
            if score > best_score:
                best_node = node
                best_score = score
        if best_node is None or best_score < threshold:
            return None, best_score
        return best_node, best_score

    def add_edge(
        self,
        src: str,
        dst: str,
        type: str,
        *,
        confidence: float = 1.0,
        description: str = "",
        embedding: np.ndarray | None = None,
        metadata: dict | None = None,
    ) -> KGEdge:
        if not hasattr(self, "edge_index"):
            self._rebuild_indexes()
        if not hasattr(self, "adjacency_index"):
            self._rebuild_indexes()
        key = (src, dst, type)
        existing_id = self.edge_index.get(key)
        if existing_id is not None and existing_id in self.edges:
            edge = self.edges[existing_id]
            if edge.valid_to is None:
                edge.confidence = max(edge.confidence, confidence)
                edge.description = description or edge.description
                edge.metadata.update(metadata or {})
                return edge

        edge = KGEdge(
            id=str(uuid.uuid4()),
            src=src,
            dst=dst,
            type=type,
            confidence=confidence,
            description=description,
            embedding=embedding,
            metadata=dict(metadata or {}),
        )
        self.edges[edge.id] = edge
        self.edge_index[key] = edge.id
        self._index_edge_adjacency(edge)
        return edge

    def remove_edge(self, edge_id: str) -> bool:
        edge = self.edges.pop(edge_id, None)
        if edge is None:
            return False
        key = (edge.src, edge.dst, edge.type)
        if self.edge_index.get(key) == edge_id:
            self.edge_index.pop(key, None)
        self._remove_edge_adjacency(edge)
        return True

    def remove_edges_by_metadata(self, key: str, value: object) -> int:
        edge_ids = [
            edge.id for edge in self.edges.values()
            if edge.metadata.get(key) == value
        ]
        removed = 0
        for edge_id in edge_ids:
            removed += int(self.remove_edge(edge_id))
        return removed

    def neighbors(self, node_ids: Iterable[str], *, hops: int = 1) -> set[str]:
        frontier = set(node_ids)
        seen = set(frontier)
        for _ in range(hops):
            next_frontier: set[str] = set()
            for node_id in frontier:
                for edge_id in self.adjacency_index.get(node_id, set()):
                    edge = self.edges.get(edge_id)
                    if edge is None or edge.valid_to is not None:
                        continue
                    if edge.src == node_id and edge.dst not in seen:
                        next_frontier.add(edge.dst)
                    if edge.dst == node_id and edge.src not in seen:
                        next_frontier.add(edge.src)
            seen.update(next_frontier)
            frontier = next_frontier
            if not frontier:
                break
        return seen

    def induced_subgraph(self, node_ids: Iterable[str], seed_scores: dict[str, float] | None = None) -> Subgraph:
        ids = set(node_ids)
        edge_ids: set[str] = set()
        for node_id in ids:
            edge_ids.update(self.adjacency_index.get(node_id, set()))
        edges = []
        for edge_id in edge_ids:
            edge = self.edges.get(edge_id)
            if edge is not None and edge.src in ids and edge.dst in ids and edge.valid_to is None:
                edges.append(edge)
        nodes = [self.nodes[node_id] for node_id in ids if node_id in self.nodes]
        return Subgraph(nodes=nodes, edges=edges, seed_scores=dict(seed_scores or {}))

    def save(self, path: str | Path) -> None:
        with Path(path).open("wb") as f:
            pickle.dump(self, f)

    @classmethod
    def load(cls, path: str | Path) -> "InMemoryKG":
        with Path(path).open("rb") as f:
            graph = pickle.load(f)
        if not isinstance(graph, cls):
            raise TypeError(f"Expected {cls.__name__}, got {type(graph)!r}")
        if not hasattr(graph, "metadata"):
            graph.metadata = {}
        if not hasattr(graph, "edge_index"):
            graph._rebuild_indexes()
        if not hasattr(graph, "adjacency_index"):
            graph._rebuild_indexes()
        return graph

    def _rebuild_indexes(self) -> None:
        self.edge_index = {}
        self.adjacency_index = {}
        for edge in self.edges.values():
            if edge.valid_to is not None:
                continue
            self.edge_index[(edge.src, edge.dst, edge.type)] = edge.id
            self._index_edge_adjacency(edge)

    def _index_edge_adjacency(self, edge: KGEdge) -> None:
        if edge.valid_to is not None:
            return
        self.adjacency_index.setdefault(edge.src, set()).add(edge.id)
        self.adjacency_index.setdefault(edge.dst, set()).add(edge.id)

    def _remove_edge_adjacency(self, edge: KGEdge) -> None:
        for node_id in (edge.src, edge.dst):
            edge_ids = self.adjacency_index.get(node_id)
            if edge_ids is None:
                continue
            edge_ids.discard(edge.id)
            if not edge_ids:
                self.adjacency_index.pop(node_id, None)
