"""Incremental graph writer that merges extracted candidates."""

from __future__ import annotations

import time

from .ema import AdaptiveEMAUpdater
from .encoder import TextEncoder
from .extractor import EdgeCandidate, NodeCandidate
from .graph import InMemoryKG, KGNode


class GraphWriter:
    """Apply node and edge candidates to an :class:`InMemoryKG`.

    Matching prefers stable ``external_id`` values, then falls back to
    same-type embedding similarity.
    """

    def __init__(
        self,
        graph: InMemoryKG,
        encoder: TextEncoder,
        *,
        updater: AdaptiveEMAUpdater | None = None,
        match_threshold: float = 0.85,
    ) -> None:
        self.graph = graph
        self.encoder = encoder
        self.updater = updater or AdaptiveEMAUpdater()
        self.match_threshold = match_threshold

    def write(
        self,
        nodes: list[NodeCandidate],
        edges: list[EdgeCandidate],
    ) -> tuple[list[KGNode], int]:
        resolved: dict[str, KGNode] = {}
        touched: list[KGNode] = []

        for candidate in nodes:
            embedding = candidate.embedding
            if embedding is None:
                embedding_text = candidate.metadata.get("embedding_text")
                if embedding_text is None and candidate.external_id is not None and candidate.type in {"Module", "Type"}:
                    embedding_text = candidate.name
                embedding = self.encoder.encode(embedding_text or candidate.description or candidate.name)

            node = None
            if candidate.external_id is not None:
                node = self.graph.get_by_external_id(candidate.external_id)
            if node is None and candidate.external_id is None:
                node, _score = self.graph.find_similar(
                    embedding,
                    type=candidate.type,
                    threshold=self.match_threshold,
                )

            if node is None:
                node = self.graph.add_node(
                    candidate.type,
                    candidate.name,
                    candidate.description,
                    embedding,
                    external_id=candidate.external_id,
                    importance_score=candidate.importance_score,
                    metadata=candidate.metadata,
                )
            else:
                self.updater.update(node.memory, embedding)
                node.name = candidate.name or node.name
                node.description = candidate.description or node.description
                node.importance_score = max(node.importance_score, candidate.importance_score)
                node.metadata.update(candidate.metadata)
                if candidate.external_id is not None:
                    self.graph.external_index[candidate.external_id] = node.id
                    node.metadata["external_id"] = candidate.external_id
                node.last_updated_at = time.time()

            if candidate.external_id is not None:
                resolved[candidate.external_id] = node
            touched.append(node)

        edges_written = 0
        for candidate in edges:
            src = resolved.get(candidate.src_external_id) or self.graph.get_by_external_id(candidate.src_external_id)
            dst = resolved.get(candidate.dst_external_id) or self.graph.get_by_external_id(candidate.dst_external_id)
            if src is None or dst is None:
                continue
            before = len(self.graph.edges)
            self.graph.add_edge(
                src.id,
                dst.id,
                candidate.type,
                confidence=candidate.confidence,
                description=candidate.description,
                embedding=candidate.embedding,
                metadata=candidate.metadata,
            )
            if len(self.graph.edges) > before:
                edges_written += 1

        return touched, edges_written
