from __future__ import annotations

from pathlib import Path

from adaptive_kg.baselines import FlatVectorChunkRetriever, KeywordChunkRetriever
from adaptive_kg.code_graph import CodeGraphIndexer
from adaptive_kg.encoder import HashingTextEncoder
from adaptive_kg.agent_export import export_agent_graph
from adaptive_kg.graph import InMemoryKG
from adaptive_kg.retriever import GraphRetriever


def _write_sample_repo(root: Path) -> None:
    pkg = root / "kg_memory"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "memory.py").write_text(
        '''
from math import exp

class AdaptiveEMAUpdater:
    """Adaptive embedding updater for long-term memory nodes."""

    def base_alpha(self, n_obs):
        """Decay learning rate as observations accumulate."""
        return max(0.08, exp(-n_obs / 10.0))

    def surprise_factor(self, diff_sq, var_ema):
        """Boost updates when a new observation is surprising."""
        return diff_sq / (var_ema + 0.001)

    def effective_alpha(self, diff_sq, var_ema, n_obs, emotion, confidence):
        """Combine base_alpha, surprise_factor, emotion_boost, and confidence gating."""
        alpha_eff = self.base_alpha(n_obs) * self.surprise_factor(diff_sq, var_ema)
        alpha_eff *= 1.0 + 0.5 * emotion
        return min(0.95, alpha_eff * confidence)
'''.strip()
        + "\n",
        encoding="utf-8",
    )
    (pkg / "graph_store.py").write_text(
        '''
class InMemoryKG:
    """In-memory graph store for nodes and relationships."""

    def add_node(self, node):
        """Insert a node into the graph."""
        self.nodes[node.id] = node

    def add_edge(self, edge):
        """Deduplicate active relationships before appending a new edge."""
        for existing in self.edges:
            same_pair = existing.src == edge.src and existing.dst == edge.dst
            if same_pair and existing.type == edge.type and existing.valid_to is None:
                return existing
        self.edges.append(edge)
        return edge
'''.strip()
        + "\n",
        encoding="utf-8",
    )
    (pkg / "writer.py").write_text(
        '''
from .graph_store import InMemoryKG

class GraphWriter:
    """Apply extracted node and edge candidates to the graph."""

    def __init__(self, graph: InMemoryKG):
        self.graph = graph

    def write(self, nodes, edges):
        """Merge candidates by external_id, then write relationships."""
        resolved = {}
        for candidate in nodes:
            resolved[candidate.external_id] = self.merge_node(candidate)
        for candidate in edges:
            self.graph.add_edge(candidate)
        return resolved
'''.strip()
        + "\n",
        encoding="utf-8",
    )
    (pkg / "frontend.ts").write_text(
        '''
export function tokenize(query: string) {
  return query.toLowerCase().split(" ");
}

export class CodeSearch {
  run(query: string) {
    return tokenize(query);
  }
}
'''.strip()
        + "\n",
        encoding="utf-8",
    )
    java_pkg = root / "src" / "main" / "java" / "org" / "example"
    java_pkg.mkdir(parents=True)
    (java_pkg / "PatientService.java").write_text(
        '''
package org.example;

import java.util.List;

public class PatientService {
    public Patient getPatient(String uuid) {
        validateUuid(uuid);
        return loadPatient(uuid);
    }

    private void validateUuid(String uuid) {
        if (uuid == null) {
            throw new IllegalArgumentException("uuid");
        }
    }

    private Patient loadPatient(String uuid) {
        return new Patient(uuid);
    }
}
'''.strip()
        + "\n",
        encoding="utf-8",
    )
    (root / "README.md").write_text(
        "This repository experiments with KG-RAG long-term memory for code.\n",
        encoding="utf-8",
    )


def test_code_graph_indexes_symbols_and_updates_in_place(tmp_path: Path) -> None:
    _write_sample_repo(tmp_path)
    indexer = CodeGraphIndexer()

    stats = indexer.index(tmp_path)
    external_ids = {
        node.metadata.get("external_id")
        for node in indexer.graph.nodes.values()
    }

    assert stats.graph_nodes >= 10
    assert "file:kg_memory/memory.py" in external_ids
    assert "symbol:kg_memory/memory.py:AdaptiveEMAUpdater" in external_ids
    assert "symbol:kg_memory/memory.py:AdaptiveEMAUpdater.effective_alpha" in external_ids

    target = indexer.graph.get_by_external_id(
        "symbol:kg_memory/memory.py:AdaptiveEMAUpdater.effective_alpha"
    )
    assert target is not None
    n_before = target.memory.n_obs
    node_count_before = len(indexer.graph.nodes)

    (tmp_path / "kg_memory" / "memory.py").write_text(
        (tmp_path / "kg_memory" / "memory.py").read_text(encoding="utf-8").replace(
            "confidence gating",
            "confidence gating and clipping",
        ),
        encoding="utf-8",
    )
    indexer.index(tmp_path)
    target_after = indexer.graph.get_by_external_id(
        "symbol:kg_memory/memory.py:AdaptiveEMAUpdater.effective_alpha"
    )
    assert target_after is not None
    assert len(indexer.graph.nodes) == node_count_before
    assert target_after.memory.n_obs > n_before


def test_index_ignores_artifacts_but_exports_artifact_manifest(tmp_path: Path) -> None:
    _write_sample_repo(tmp_path)
    outputs = tmp_path / "Evaluation" / "outputs" / "experiment"
    outputs.mkdir(parents=True)
    (outputs / "summary.json").write_text('{"score": 0.9}\n', encoding="utf-8")

    indexer = CodeGraphIndexer()
    indexer.index(tmp_path)
    external_ids = {
        node.metadata.get("external_id")
        for node in indexer.graph.nodes.values()
    }
    assert "file:Evaluation/outputs/experiment/summary.json" not in external_ids

    out_dir = tmp_path / ".adaptive_kg"
    manifest = export_agent_graph(indexer.graph, tmp_path, out_dir)
    assert manifest["files"]["ignored_artifacts"] == "IGNORED_ARTIFACTS.md"
    ignored = (out_dir / "IGNORED_ARTIFACTS.md").read_text(encoding="utf-8")
    assert "Evaluation/outputs" in ignored
    assert "summary.json" not in ignored


def test_incremental_index_removes_deleted_and_stale_symbols(tmp_path: Path) -> None:
    src = tmp_path / "pkg"
    src.mkdir()
    (src / "__init__.py").write_text("", encoding="utf-8")
    (src / "service.py").write_text(
        '''
def keep_me():
    return "current"

def remove_me():
    return "stale"
'''.strip()
        + "\n",
        encoding="utf-8",
    )
    (src / "old.py").write_text(
        '''
def obsolete():
    return "old"
'''.strip()
        + "\n",
        encoding="utf-8",
    )

    indexer = CodeGraphIndexer()
    first = indexer.index_incremental(tmp_path)
    assert first.changed_files == 3
    assert indexer.graph.get_by_external_id("symbol:pkg/service.py:remove_me") is not None
    assert indexer.graph.get_by_external_id("symbol:pkg/old.py:obsolete") is not None

    (src / "service.py").write_text(
        '''
def keep_me():
    return "current"
'''.strip()
        + "\n",
        encoding="utf-8",
    )
    (src / "old.py").unlink()

    second = indexer.index_incremental(tmp_path)
    assert second.changed_files == 1
    assert second.deleted_files == 1
    assert second.unchanged_files == 1
    assert indexer.graph.get_by_external_id("symbol:pkg/service.py:keep_me") is not None
    assert indexer.graph.get_by_external_id("symbol:pkg/service.py:remove_me") is None
    assert indexer.graph.get_by_external_id("file:pkg/old.py") is None
    assert indexer.graph.get_by_external_id("symbol:pkg/old.py:obsolete") is None


def test_code_graph_retrieval_beats_chunk_baselines_on_symbol_questions(tmp_path: Path) -> None:
    _write_sample_repo(tmp_path)
    encoder = HashingTextEncoder(dim=512)
    graph = InMemoryKG()
    indexer = CodeGraphIndexer(graph=graph, encoder=encoder)
    indexer.index(tmp_path)

    graph_retriever = GraphRetriever(graph, encoder)
    keyword = KeywordChunkRetriever.from_root(tmp_path, max_lines=4)
    flat = FlatVectorChunkRetriever.from_root(tmp_path, max_lines=4, encoder=encoder)

    questions = [
        (
            "where is adaptive alpha combined with surprise emotion and confidence",
            "AdaptiveEMAUpdater.effective_alpha",
        ),
        (
            "which function deduplicates active relationships before appending edges",
            "InMemoryKG.add_edge",
        ),
        (
            "where are extracted candidates merged by external_id into the graph",
            "GraphWriter.write",
        ),
    ]

    graph_top1 = 0
    graph_top3 = 0
    keyword_top1 = 0
    keyword_top3 = 0
    flat_top1 = 0
    flat_top3 = 0

    for query, expected in questions:
        graph_hits = graph_retriever.search(query, top_k=3, node_types={"Method", "Function"})
        graph_names = [hit.node.name for hit in graph_hits]
        keyword_texts = [hit.chunk.text for hit in keyword.search(query, top_k=3)]
        flat_texts = [hit.chunk.text for hit in flat.search(query, top_k=3)]
        expected_leaf = expected.split(".")[-1]

        graph_top1 += int(graph_names[0] == expected)
        graph_top3 += int(expected in graph_names)
        keyword_top1 += int(expected_leaf in keyword_texts[0])
        keyword_top3 += int(any(expected_leaf in text for text in keyword_texts))
        flat_top1 += int(expected_leaf in flat_texts[0])
        flat_top3 += int(any(expected_leaf in text for text in flat_texts))

    n = len(questions)
    print(
        "\n  code retrieval benchmark:"
        f"\n    graph symbol KG hit@1={graph_top1}/{n}, hit@3={graph_top3}/{n}"
        f"\n    keyword chunks hit@1={keyword_top1}/{n}, hit@3={keyword_top3}/{n}"
        f"\n    flat vector chunks hit@1={flat_top1}/{n}, hit@3={flat_top3}/{n}"
    )

    assert graph_top1 >= 2
    assert graph_top3 == n
    assert graph_top1 > keyword_top1
    assert graph_top1 > flat_top1
    assert graph_top3 >= keyword_top3
    assert graph_top3 >= flat_top3


def test_code_graph_static_edges_cover_imports_calls_types_and_typescript(tmp_path: Path) -> None:
    _write_sample_repo(tmp_path)
    indexer = CodeGraphIndexer()
    indexer.index(tmp_path)
    graph = indexer.graph

    assert _has_edge(
        graph,
        "symbol:kg_memory/memory.py:AdaptiveEMAUpdater.effective_alpha",
        "symbol:kg_memory/memory.py:AdaptiveEMAUpdater.base_alpha",
        "CALLS",
    )
    assert _has_edge(
        graph,
        "symbol:kg_memory/memory.py:AdaptiveEMAUpdater.effective_alpha",
        "symbol:kg_memory/memory.py:AdaptiveEMAUpdater.surprise_factor",
        "CALLS",
    )
    assert _has_edge(graph, "file:kg_memory/writer.py", "module:graph_store", "IMPORTS")
    assert _has_edge(
        graph,
        "symbol:kg_memory/writer.py:GraphWriter.__init__",
        "type:InMemoryKG",
        "TYPE_REF",
    )

    assert graph.get_by_external_id("symbol:kg_memory/frontend.ts:tokenize") is not None
    assert graph.get_by_external_id("symbol:kg_memory/frontend.ts:CodeSearch") is not None

    assert graph.get_by_external_id("symbol:src/main/java/org/example/PatientService.java:PatientService") is not None
    assert graph.get_by_external_id("symbol:src/main/java/org/example/PatientService.java:PatientService.getPatient") is not None
    assert _has_edge(
        graph,
        "symbol:src/main/java/org/example/PatientService.java:PatientService.getPatient",
        "symbol:src/main/java/org/example/PatientService.java:PatientService.validateUuid",
        "CALLS",
    )
    assert _has_edge(
        graph,
        "symbol:src/main/java/org/example/PatientService.java:PatientService.getPatient",
        "type:Patient",
        "TYPE_REF",
    )


def test_javascript_import_export_edges_resolve_relative_files(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "markdownLinks.ts").write_text(
        '''
export function resolveMarkdownLink(path: string) {
  return path.replace(".md__static_image_assets__", "");
}
'''.strip()
        + "\n",
        encoding="utf-8",
    )
    (src / "markdownUtils.ts").write_text(
        '''
export { resolveMarkdownLink } from "./markdownLinks";
export function parseMarkdownTabs(text: string) {
  return resolveMarkdownLink(text);
}
'''.strip()
        + "\n",
        encoding="utf-8",
    )
    (src / "index.ts").write_text(
        '''
import { parseMarkdownTabs } from "./markdownUtils";
const helper = require("./markdownLinks");
export * from "./markdownUtils";
'''.strip()
        + "\n",
        encoding="utf-8",
    )

    graph = InMemoryKG()
    CodeGraphIndexer(graph=graph, encoder=HashingTextEncoder()).index(tmp_path)

    assert _has_edge(graph, "file:src/index.ts", "file:src/markdownUtils.ts", "IMPORTS")
    assert _has_edge(graph, "file:src/index.ts", "file:src/markdownLinks.ts", "IMPORTS")
    assert _has_edge(graph, "file:src/index.ts", "file:src/markdownUtils.ts", "RE_EXPORTS")
    assert _has_edge(graph, "file:src/markdownUtils.ts", "file:src/markdownLinks.ts", "RE_EXPORTS")


def test_agent_export_is_plain_jsonl_with_append_only_update_protocol(tmp_path: Path) -> None:
    _write_sample_repo(tmp_path)
    indexer = CodeGraphIndexer()
    indexer.index(tmp_path)

    out_dir = tmp_path / ".adaptive_kg"
    manifest = export_agent_graph(indexer.graph, tmp_path, out_dir)

    assert manifest["nodes"] == len(indexer.graph.nodes)
    assert (out_dir / "nodes.jsonl").exists()
    assert (out_dir / "edges.jsonl").exists()
    assert (out_dir / "pending_updates.jsonl").exists()
    assert "append" in (out_dir / "AGENT_PROTOCOL.md").read_text(encoding="utf-8").lower()

    node_records = [
        __import__("json").loads(line)
        for line in (out_dir / "nodes.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    edge_records = [
        __import__("json").loads(line)
        for line in (out_dir / "edges.jsonl").read_text(encoding="utf-8").splitlines()
    ]

    assert any(
        record["external_id"] == "symbol:kg_memory/memory.py:AdaptiveEMAUpdater.effective_alpha"
        for record in node_records
    )
    assert any(
        record["src_external_id"] == "symbol:kg_memory/memory.py:AdaptiveEMAUpdater.effective_alpha"
        and record["dst_external_id"] == "symbol:kg_memory/memory.py:AdaptiveEMAUpdater.base_alpha"
        and record["type"] == "CALLS"
        for record in edge_records
    )


def _has_edge(graph: InMemoryKG, src_ext: str, dst_ext: str, edge_type: str) -> bool:
    src = graph.get_by_external_id(src_ext)
    dst = graph.get_by_external_id(dst_ext)
    assert src is not None, src_ext
    assert dst is not None, dst_ext
    return any(
        edge.src == src.id and edge.dst == dst.id and edge.type == edge_type
        for edge in graph.edges.values()
    )
