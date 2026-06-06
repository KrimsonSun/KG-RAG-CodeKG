"""Detail-reasoning retrieval benchmark for repo-memory KG-RAG.

This benchmark builds a small labeled dataset from real graph facts in a local
repository. Each question requires locating multiple pieces of evidence such as
caller/callee paths or symbol definition paths. It compares Adaptive KG against
keyword chunks and flat hashing-vector chunks under the same top-k budget.

Example:
    PYTHONPATH=src python scripts/benchmark_detail_reasoning.py . --json
"""

from __future__ import annotations

import argparse
import json
import statistics
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from adaptive_kg.api import KGService
from adaptive_kg.baselines import FlatVectorChunkRetriever, KeywordChunkRetriever
from adaptive_kg.encoder import HashingTextEncoder
from adaptive_kg.graph import InMemoryKG, KGEdge, KGNode


@dataclass(frozen=True)
class DetailCase:
    id: str
    category: str
    query: str
    expected_paths: tuple[str, ...]
    expected_symbols: tuple[str, ...]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("roots", nargs="+", type=Path)
    parser.add_argument("--max-cases", type=int, default=40)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--hops", type=int, default=1)
    parser.add_argument("--max-subgraph-nodes", type=int, default=80)
    parser.add_argument("--max-subgraph-edges", type=int, default=160)
    parser.add_argument("--max-payload-tokens", type=int, default=12_000)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    payload = {
        "benchmark": "detail_reasoning_retrieval_v1",
        "scoring": {
            "success": "all expected evidence paths appear in the retrieved context",
            "evidence_recall": "fraction of expected paths present in retrieved context",
            "symbol_recall": "fraction of expected symbol names present in retrieved context text",
        },
        "repos": [
            benchmark_repo(
                root.resolve(),
                max_cases=args.max_cases,
                top_k=args.top_k,
                hops=args.hops,
                max_subgraph_nodes=args.max_subgraph_nodes,
                max_subgraph_edges=args.max_subgraph_edges,
                max_payload_tokens=args.max_payload_tokens,
            )
            for root in args.roots
        ],
    }
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print_report(payload)
        if args.out:
            print(f"\nWrote JSON benchmark payload to {args.out}")
    return 0


def benchmark_repo(
    root: Path,
    *,
    max_cases: int,
    top_k: int,
    hops: int,
    max_subgraph_nodes: int,
    max_subgraph_edges: int,
    max_payload_tokens: int,
) -> dict[str, Any]:
    service = KGService()
    with tempfile.TemporaryDirectory(prefix="adaptive-kg-detail-") as tmpdir:
        graph_path = Path(tmpdir) / "graph.pkl"
        index_s, index_result = timed(lambda: service.index_workspace(
            root,
            graph_path=graph_path,
            incremental=True,
            agent_export=False,
        ))
        graph = InMemoryKG.load(graph_path)
        cases = build_cases(graph, max_cases=max_cases)

        kg_results = []
        for case in cases:
            elapsed_s, result = timed(lambda c=case: service.query(
                c.query,
                root=root,
                graph_path=graph_path,
                top_k=top_k,
                hops=hops,
                ensure_indexed=False,
                max_subgraph_nodes=max_subgraph_nodes,
                max_subgraph_edges=max_subgraph_edges,
                max_payload_tokens=max_payload_tokens,
            ))
            kg_results.append(score_kg_case(case, result, elapsed_s))

        keyword_build_s, keyword = timed(lambda: KeywordChunkRetriever.from_root(root))
        keyword_results = []
        for case in cases:
            elapsed_s, hits = timed(lambda c=case: keyword.search(c.query, top_k=top_k))
            keyword_results.append(score_chunk_case(
                case,
                [hit.chunk.id for hit in hits],
                "\n".join(hit.chunk.text for hit in hits),
                elapsed_s,
            ))

        encoder = HashingTextEncoder(dim=512)
        flat_build_s, flat = timed(lambda: FlatVectorChunkRetriever.from_root(root, encoder=encoder))
        flat_results = []
        for case in cases:
            elapsed_s, hits = timed(lambda c=case: flat.search(c.query, top_k=top_k))
            flat_results.append(score_chunk_case(
                case,
                [hit.chunk.id for hit in hits],
                "\n".join(hit.chunk.text for hit in hits),
                elapsed_s,
            ))

    return {
        "root": str(root),
        "index_s": index_s,
        "index_stats": index_result["stats"],
        "case_count": len(cases),
        "case_mix": category_counts(cases),
        "systems": {
            "adaptive_kg": summarize(kg_results, build_s=index_s),
            "keyword_chunks": summarize(keyword_results, build_s=keyword_build_s),
            "flat_hash_vectors": summarize(flat_results, build_s=flat_build_s),
        },
        "cases": [case.__dict__ for case in cases],
        "case_results": {
            "adaptive_kg": kg_results,
            "keyword_chunks": keyword_results,
            "flat_hash_vectors": flat_results,
        },
    }


def build_cases(graph: InMemoryKG, *, max_cases: int) -> list[DetailCase]:
    buckets: dict[str, list[DetailCase]] = {}
    edges = sorted(graph.edges.values(), key=lambda edge: (edge.type, edge.id))
    for edge in edges:
        src = graph.nodes.get(edge.src)
        dst = graph.nodes.get(edge.dst)
        if src is None or dst is None:
            continue
        case = case_from_edge(edge, src, dst, sum(len(items) for items in buckets.values()) + 1)
        if case is not None:
            buckets.setdefault(case.category, []).append(case)
    cases: list[DetailCase] = []
    categories = sorted(buckets)
    while len(cases) < max_cases and any(buckets.values()):
        for category in categories:
            if buckets[category] and len(cases) < max_cases:
                cases.append(buckets[category].pop(0))
    return cases


def case_from_edge(edge: KGEdge, src: KGNode, dst: KGNode, index: int) -> DetailCase | None:
    src_path = node_path(src)
    dst_path = node_path(dst)
    if edge.type == "CALLS" and src_path and dst_path:
        return DetailCase(
            id=f"calls-{index}",
            category="multi_hop_call_relation",
            query=f"Where is the call from {src.name} to {dst.name} located? Return the caller implementation path and callee evidence.",
            expected_paths=unique_tuple([src_path, dst_path]),
            expected_symbols=unique_tuple([src.name, dst.name]),
        )
    if edge.type == "DEFINES" and dst.type in {"Class", "Function", "Method"} and dst_path:
        return DetailCase(
            id=f"defines-{index}",
            category="symbol_definition_detail",
            query=f"Where is symbol {dst.name} defined under owner {src.name}? Return the definition file path.",
            expected_paths=unique_tuple([dst_path, src_path]),
            expected_symbols=unique_tuple([dst.name, src.name]),
        )
    if edge.type == "IMPORTS" and src_path:
        return DetailCase(
            id=f"imports-{index}",
            category="dependency_detail",
            query=f"Which source file named {src.name} imports {dst.name}? Return the importing file path.",
            expected_paths=unique_tuple([src_path]),
            expected_symbols=unique_tuple([dst.name, src.name]),
        )
    if edge.type == "TYPE_REF" and src_path:
        return DetailCase(
            id=f"type-ref-{index}",
            category="type_reference_detail",
            query=f"Where does {src.name} reference type {dst.name}? Return the source path for that type reference.",
            expected_paths=unique_tuple([src_path, dst_path]),
            expected_symbols=unique_tuple([src.name, dst.name]),
        )
    return None


def score_kg_case(case: DetailCase, result: dict[str, Any], elapsed_s: float) -> dict[str, Any]:
    context_paths: list[str] = []
    context_text_parts: list[str] = []
    for hit in result.get("hits", []):
        context_paths.append(str(hit.get("path") or ""))
        context_text_parts.extend([str(hit.get("name") or ""), str(hit.get("description") or "")])
    for node in result.get("subgraph", {}).get("nodes", []):
        context_paths.append(str(node.get("path") or ""))
        context_text_parts.extend([str(node.get("name") or ""), str(node.get("description") or "")])
    for edge in result.get("subgraph", {}).get("edges", []):
        context_text_parts.extend([str(edge.get("src_name") or ""), str(edge.get("dst_name") or ""), str(edge.get("type") or "")])
    budget = result.get("subgraph", {}).get("budget", {})
    return score_context(
        case,
        context_paths=context_paths,
        context_text="\n".join(context_text_parts),
        elapsed_s=elapsed_s,
        est_tokens=int(budget.get("estimated_tokens") or 0),
    )


def score_chunk_case(case: DetailCase, hit_ids: list[str], context_text: str, elapsed_s: float) -> dict[str, Any]:
    return score_context(
        case,
        context_paths=hit_ids,
        context_text=context_text,
        elapsed_s=elapsed_s,
        est_tokens=estimated_tokens_from_text(context_text),
    )


def score_context(
    case: DetailCase,
    *,
    context_paths: list[str],
    context_text: str,
    elapsed_s: float,
    est_tokens: int,
) -> dict[str, Any]:
    path_hits = [
        expected for expected in case.expected_paths
        if any(expected and expected in path for path in context_paths)
    ]
    symbol_hits = [
        expected for expected in case.expected_symbols
        if expected and expected in context_text
    ]
    expected_path_count = len(case.expected_paths) or 1
    expected_symbol_count = len(case.expected_symbols) or 1
    return {
        "id": case.id,
        "category": case.category,
        "success": len(path_hits) == len(case.expected_paths),
        "evidence_recall": len(path_hits) / expected_path_count,
        "symbol_recall": len(symbol_hits) / expected_symbol_count,
        "elapsed_s": elapsed_s,
        "estimated_tokens": est_tokens,
        "expected_paths": case.expected_paths,
        "path_hits": path_hits,
        "expected_symbols": case.expected_symbols,
        "symbol_hits": symbol_hits,
        "context_paths": context_paths[:10],
    }


def summarize(results: list[dict[str, Any]], *, build_s: float) -> dict[str, Any]:
    if not results:
        return {"build_s": build_s, "success_rate": 0.0, "mean_evidence_recall": 0.0}
    return {
        "build_s": build_s,
        "success_rate": sum(1 for item in results if item["success"]) / len(results),
        "mean_evidence_recall": statistics.fmean(item["evidence_recall"] for item in results),
        "mean_symbol_recall": statistics.fmean(item["symbol_recall"] for item in results),
        "mean_query_s": statistics.fmean(item["elapsed_s"] for item in results),
        "median_query_s": statistics.median(item["elapsed_s"] for item in results),
        "mean_estimated_tokens": statistics.fmean(item["estimated_tokens"] for item in results),
    }


def category_counts(cases: list[DetailCase]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for case in cases:
        counts[case.category] = counts.get(case.category, 0) + 1
    return counts


def timed(fn: Callable[[], Any]) -> tuple[float, Any]:
    start = time.perf_counter()
    result = fn()
    return time.perf_counter() - start, result


def node_path(node: KGNode) -> str:
    return str(node.metadata.get("path") or "")


def unique_tuple(values: list[str]) -> tuple[str, ...]:
    seen = []
    for value in values:
        if value and value not in seen:
            seen.append(value)
    return tuple(seen)


def estimated_tokens_from_text(text: str) -> int:
    return max(1, round(len(text) / 4))


def print_report(payload: dict[str, Any]) -> None:
    for repo in payload["repos"]:
        print(f"\nRepo: {repo['root']}")
        print(f"  cases={repo['case_count']} mix={repo['case_mix']}")
        for name, summary in repo["systems"].items():
            print(
                f"  {name}: success={summary['success_rate']:.2%} "
                f"evidence={summary['mean_evidence_recall']:.2%} "
                f"symbols={summary['mean_symbol_recall']:.2%} "
                f"query={summary['mean_query_s']:.4f}s "
                f"tokens={summary['mean_estimated_tokens']:.0f}"
            )


if __name__ == "__main__":
    raise SystemExit(main())
