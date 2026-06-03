"""Structured graph queries for code-memory benchmarks."""

from __future__ import annotations

from .graph import InMemoryKG, KGNode


class CodeRelationQuery:
    """Query code graph relationships without asking an LLM to infer them."""

    def __init__(self, graph: InMemoryKG) -> None:
        self.graph = graph

    def find_symbols(self, name: str) -> list[KGNode]:
        return [
            node for node in self.graph.nodes.values()
            if node.name == name or node.name.endswith(f".{name}") or node.metadata.get("external_id") == name
        ]

    def callers_of(self, name: str) -> list[KGNode]:
        targets = {node.id for node in self.find_symbols(name)}
        return self._sources("CALLS", targets)

    def callees_of(self, name: str) -> list[KGNode]:
        sources = {node.id for node in self.find_symbols(name)}
        return self._destinations("CALLS", sources)

    def type_refs_of(self, name: str) -> list[KGNode]:
        sources = {node.id for node in self.find_symbols(name)}
        return self._destinations("TYPE_REF", sources)

    def imports_from(self, file_external_id: str) -> list[KGNode]:
        node = self.graph.get_by_external_id(file_external_id)
        if node is None:
            return []
        return self._destinations("IMPORTS", {node.id})

    def _sources(self, edge_type: str, targets: set[str]) -> list[KGNode]:
        nodes = [
            self.graph.nodes[edge.src]
            for edge in self.graph.edges.values()
            if edge.type == edge_type and edge.dst in targets and edge.src in self.graph.nodes
        ]
        return sorted(nodes, key=lambda node: node.name)

    def _destinations(self, edge_type: str, sources: set[str]) -> list[KGNode]:
        nodes = [
            self.graph.nodes[edge.dst]
            for edge in self.graph.edges.values()
            if edge.type == edge_type and edge.src in sources and edge.dst in self.graph.nodes
        ]
        return sorted(nodes, key=lambda node: node.name)
