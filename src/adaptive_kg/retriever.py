"""Graph retrieval over the in-memory KG."""

from __future__ import annotations

from dataclasses import dataclass

from .ema import cosine
from .encoder import TextEncoder, expanded_code_tokens
from .graph import InMemoryKG, KGNode, Subgraph

LEXICAL_TOKENS_META = "_lexical_tokens"
LEXICAL_INDEX_META = "_lexical_index"
QUERY_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "for",
    "how",
    "in",
    "is",
    "of",
    "or",
    "the",
    "to",
    "what",
    "when",
    "where",
    "which",
    "who",
    "with",
}


@dataclass
class RetrievalHit:
    node: KGNode
    score: float


class GraphRetriever:
    def __init__(self, graph: InMemoryKG, encoder: TextEncoder, *, lexical_prefilter: int | None = None) -> None:
        self.graph = graph
        self.encoder = encoder
        self.lexical_prefilter = lexical_prefilter

    def search(
        self,
        query: str,
        *,
        top_k: int = 5,
        node_types: set[str] | None = None,
    ) -> list[RetrievalHit]:
        candidates = [
            node for node in self.graph.nodes.values()
            if node_types is None or node.type in node_types
        ]
        query_tokens = _query_tokens(query)
        token_cache: dict[tuple[str, str], set[str]] = {}
        if self.lexical_prefilter is not None and len(candidates) > self.lexical_prefilter:
            indexed_candidates = self._indexed_candidates(query_tokens, node_types=node_types)
            if indexed_candidates:
                candidates = indexed_candidates
            if len(candidates) > self.lexical_prefilter:
                candidates = _prefilter_nodes(query_tokens, candidates, self.lexical_prefilter, token_cache)

        q = self.encoder.encode(query)
        hits: list[RetrievalHit] = []
        for node in candidates:
            name_bonus = _node_lexical_bonus(query_tokens, node, "name", token_cache)
            path_bonus = _node_lexical_bonus(query_tokens, node, "path", token_cache)
            text_bonus = _node_lexical_bonus(query_tokens, node, "description", token_cache)
            score = (
                0.45 * cosine(q, node.memory.embedding)
                + 0.30 * name_bonus
                + 0.20 * path_bonus
                + 0.05 * text_bonus
            )
            hits.append(RetrievalHit(node=node, score=score))
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return hits[:top_k]

    def _indexed_candidates(self, query_tokens: set[str], *, node_types: set[str] | None) -> list[KGNode]:
        index = self.graph.metadata.get(LEXICAL_INDEX_META)
        if not isinstance(index, dict):
            return []
        node_ids: set[str] = set()
        for token in query_tokens:
            ids = index.get(token)
            if isinstance(ids, (set, list, tuple)):
                node_ids.update(ids)
        return [
            node for node_id in node_ids
            if (node := self.graph.nodes.get(node_id)) is not None
            and (node_types is None or node.type in node_types)
        ]

    def retrieve(
        self,
        query: str,
        *,
        top_k: int = 5,
        hops: int = 1,
        node_types: set[str] | None = None,
    ) -> Subgraph:
        hits = self.search(query, top_k=top_k, node_types=node_types)
        seed_ids = [hit.node.id for hit in hits]
        expanded = self.graph.neighbors(seed_ids, hops=hops)
        return self.graph.induced_subgraph(
            expanded,
            seed_scores={hit.node.id: hit.score for hit in hits},
        )


def _lexical_bonus(query_tokens: set[str], text_tokens: set[str]) -> float:
    if not query_tokens:
        return 0.0
    return len(query_tokens & text_tokens) / len(query_tokens)


def _query_tokens(query: str) -> set[str]:
    tokens = expanded_code_tokens(query)
    filtered = {token for token in tokens if token not in QUERY_STOPWORDS}
    return filtered or tokens


def _prefilter_nodes(
    query_tokens: set[str],
    nodes: list[KGNode],
    limit: int,
    token_cache: dict[tuple[str, str], set[str]],
) -> list[KGNode]:
    scored = []
    for node in nodes:
        score = (
            0.50 * _node_lexical_bonus(query_tokens, node, "name", token_cache)
            + 0.35 * _node_lexical_bonus(query_tokens, node, "path", token_cache)
            + 0.15 * _node_lexical_bonus(query_tokens, node, "description", token_cache)
        )
        scored.append((score, node))
    scored.sort(key=lambda item: item[0], reverse=True)
    selected = [node for score, node in scored[:limit] if score > 0]
    if len(selected) < min(limit, 64):
        selected_ids = {node.id for node in selected}
        selected.extend(node for _score, node in scored[:limit] if node.id not in selected_ids)
    return selected[:limit]


def _node_lexical_bonus(
    query_tokens: set[str],
    node: KGNode,
    field: str,
    token_cache: dict[tuple[str, str], set[str]],
) -> float:
    return _lexical_bonus(query_tokens, _node_field_tokens(node, field, token_cache))


def _node_field_tokens(
    node: KGNode,
    field: str,
    token_cache: dict[tuple[str, str], set[str]],
) -> set[str]:
    cache_key = (node.id, field)
    cached = token_cache.get(cache_key)
    if cached is not None:
        return cached
    precomputed = node.metadata.get(LEXICAL_TOKENS_META)
    if isinstance(precomputed, dict):
        values = precomputed.get(field)
        if isinstance(values, (list, set, tuple)):
            tokens = set(values)
            token_cache[cache_key] = tokens
            return tokens
    if field == "name":
        text = node.name
    elif field == "path":
        text = str(node.metadata.get("path", ""))
    elif field == "description":
        text = node.description
    else:
        text = ""
    tokens = expanded_code_tokens(text)
    token_cache[cache_key] = tokens
    return tokens
