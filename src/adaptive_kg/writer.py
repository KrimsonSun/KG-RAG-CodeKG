"""Incremental graph writer that merges extracted candidates."""

from __future__ import annotations

import time

from .ema import AdaptiveEMAUpdater
from .encoder import TextEncoder, expanded_code_tokens
from .extractor import EdgeCandidate, NodeCandidate
from .graph import InMemoryKG, KGNode

LEXICAL_TOKENS_META = "_lexical_tokens"
LEXICAL_INDEX_META = "_lexical_index"
LEXICAL_INDEX_NODE_TOKENS_META = "_lexical_index_tokens"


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
        prepared = []
        missing_texts: list[str] = []
        missing_indexes: list[int] = []

        for index, candidate in enumerate(nodes):
            metadata = _metadata_with_lexical_tokens(
                candidate.name,
                candidate.description,
                candidate.metadata,
            )
            embedding = candidate.embedding
            if embedding is None:
                embedding_text = metadata.get("embedding_text")
                if embedding_text is None and candidate.external_id is not None and candidate.type in {"Module", "Type"}:
                    embedding_text = candidate.name
                missing_indexes.append(index)
                missing_texts.append(embedding_text or candidate.description or candidate.name)
            prepared.append([candidate, metadata, embedding])

        if missing_texts:
            embeddings = _encode_many(self.encoder, missing_texts)
            for index, embedding in zip(missing_indexes, embeddings):
                prepared[index][2] = embedding

        for candidate, metadata, embedding in prepared:
            node = None
            if candidate.external_id is not None:
                node = self.graph.get_by_external_id(candidate.external_id)
            if node is None and candidate.external_id is None:
                node, _score = self.graph.find_similar(
                    embedding,
                    type=candidate.type,
                    threshold=self.match_threshold,
                )

            old_index_tokens: set[str] = set()
            if node is not None:
                old_index_tokens = _node_index_tokens(node)

            if node is None:
                node = self.graph.add_node(
                    candidate.type,
                    candidate.name,
                    candidate.description,
                    embedding,
                    external_id=candidate.external_id,
                    importance_score=candidate.importance_score,
                    metadata=metadata,
                )
            else:
                self.updater.update(node.memory, embedding)
                node.name = candidate.name or node.name
                node.description = candidate.description or node.description
                node.importance_score = max(node.importance_score, candidate.importance_score)
                node.metadata.update(metadata)
                if candidate.external_id is not None:
                    self.graph.external_index[candidate.external_id] = node.id
                    node.metadata["external_id"] = candidate.external_id
                node.last_updated_at = time.time()

            _update_lexical_index(self.graph, node, old_index_tokens)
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


def _encode_many(encoder: TextEncoder, texts: list[str]):
    encode_many = getattr(encoder, "encode_many", None)
    if callable(encode_many):
        return encode_many(texts)
    return [encoder.encode(text) for text in texts]


def _metadata_with_lexical_tokens(name: str, description: str, metadata: dict) -> dict:
    enriched = dict(metadata)
    path = str(enriched.get("path", ""))
    lexical_tokens = {
        "name": sorted(expanded_code_tokens(name)),
        "path": sorted(expanded_code_tokens(path)),
        "description": sorted(expanded_code_tokens(description)),
    }
    enriched[LEXICAL_TOKENS_META] = lexical_tokens
    index_tokens: set[str] = set()
    for tokens in lexical_tokens.values():
        index_tokens.update(tokens)
    enriched[LEXICAL_INDEX_NODE_TOKENS_META] = sorted(index_tokens)
    return enriched


def _node_index_tokens(node: KGNode) -> set[str]:
    tokens = node.metadata.get(LEXICAL_INDEX_NODE_TOKENS_META, [])
    if isinstance(tokens, (list, set, tuple)):
        return set(tokens)
    return set()


def _update_lexical_index(graph: InMemoryKG, node: KGNode, old_tokens: set[str]) -> None:
    index = graph.metadata.setdefault(LEXICAL_INDEX_META, {})
    if not isinstance(index, dict):
        index = {}
        graph.metadata[LEXICAL_INDEX_META] = index
    new_tokens = _node_index_tokens(node)
    for token in old_tokens - new_tokens:
        ids = index.get(token)
        if isinstance(ids, set):
            ids.discard(node.id)
            if not ids:
                index.pop(token, None)
        elif isinstance(ids, list):
            remaining = [node_id for node_id in ids if node_id != node.id]
            if remaining:
                index[token] = remaining
            else:
                index.pop(token, None)
    for token in new_tokens:
        ids = index.setdefault(token, set())
        if isinstance(ids, set):
            ids.add(node.id)
        elif isinstance(ids, list):
            if node.id not in ids:
                ids.append(node.id)
