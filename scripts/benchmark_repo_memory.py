"""Benchmark Adaptive KG repo-memory indexing and retrieval on local repos.

The benchmark is intentionally offline: no model/API calls and no network. It
compares the product path against two lightweight local baselines:

- keyword chunks
- flat vector chunks

Example:
    PYTHONPATH=src python -m scripts.benchmark_repo_memory . cache/bench_repos/vscode-extension-samples
    PYTHONPATH=src python -m scripts.benchmark_repo_memory . --json --out cache/benchmark.json
"""

from __future__ import annotations

import argparse
import json
import statistics
import tempfile
import time
from pathlib import Path
from typing import Callable

from adaptive_kg.agent_export import export_agent_graph
from adaptive_kg.api import KGService
from adaptive_kg.baselines import FlatVectorChunkRetriever, KeywordChunkRetriever
from adaptive_kg.encoder import HashingTextEncoder
from adaptive_kg.graph import InMemoryKG


DEFAULT_QUERIES = [
    "where is the extension activated",
    "where are commands registered",
    "where is workspace state read",
    "where is graph or index status shown",
    "where is configuration loaded",
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("roots", nargs="+", type=Path, help="Repository roots to benchmark")
    parser.add_argument("--query", action="append", dest="queries", help="Query to benchmark. Can be repeated.")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--hops", type=int, default=1)
    parser.add_argument("--max-subgraph-nodes", type=int, default=80)
    parser.add_argument("--max-subgraph-edges", type=int, default=160)
    parser.add_argument("--max-payload-tokens", type=int, default=12000)
    parser.add_argument("--json", action="store_true", help="Emit JSON only")
    parser.add_argument("--out", type=Path, help="Optional path to write the JSON benchmark payload")
    parser.add_argument("--skip-baselines", action="store_true", help="Only benchmark Adaptive KG; skip keyword and flat-vector baselines")
    args = parser.parse_args()

    missing_roots = [root for root in args.roots if not root.exists() or not root.is_dir()]
    if missing_roots:
        parser.error("benchmark roots must be existing directories: " + ", ".join(str(root) for root in missing_roots))

    queries = args.queries or DEFAULT_QUERIES
    results = [
        benchmark_repo(
            root.resolve(),
            queries=queries,
            top_k=args.top_k,
            hops=args.hops,
            max_subgraph_nodes=args.max_subgraph_nodes,
            max_subgraph_edges=args.max_subgraph_edges,
            max_payload_tokens=args.max_payload_tokens,
            include_baselines=not args.skip_baselines,
        )
        for root in args.roots
    ]
    payload = {"repos": results}
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        _print_report(results)
        if args.out is not None:
            print(f"\nWrote JSON benchmark payload to {args.out}")
    return 0


def benchmark_repo(
    root: Path,
    *,
    queries: list[str],
    top_k: int,
    hops: int,
    max_subgraph_nodes: int = 80,
    max_subgraph_edges: int = 160,
    max_payload_tokens: int = 12000,
    include_baselines: bool = True,
) -> dict:
    service = KGService()
    with tempfile.TemporaryDirectory(prefix="adaptive-kg-bench-") as tmpdir:
        graph_path = Path(tmpdir) / "graph.pkl"
        cold, cold_result = _timed(lambda: service.index_workspace(
            root,
            graph_path=graph_path,
            incremental=True,
            agent_export=False,
        ))
        warm, warm_result = _timed(lambda: service.index_workspace(
            root,
            graph_path=graph_path,
            incremental=True,
            agent_export=False,
        ))
        kg_timings = []
        kg_hits = []
        kg_payload_tokens = []
        for query in queries:
            elapsed, result = _timed(lambda q=query: service.query(
                q,
                root=root,
                graph_path=graph_path,
                top_k=top_k,
                hops=hops,
                ensure_indexed=False,
                max_subgraph_nodes=max_subgraph_nodes,
                max_subgraph_edges=max_subgraph_edges,
                max_payload_tokens=max_payload_tokens,
            ))
            kg_timings.append(elapsed)
            kg_hits.append(_hit_summary(result["hits"]))
            kg_payload_tokens.append(_estimated_json_tokens({
                "hits": result["hits"],
                "subgraph": result["subgraph"],
            }))

        keyword_build = None
        keyword_timings = []
        keyword_hits = []
        flat_build = None
        flat_timings = []
        flat_hits = []
        if include_baselines:
            keyword_build, keyword = _timed(lambda: KeywordChunkRetriever.from_root(root))
            for query in queries:
                elapsed, hits = _timed(lambda q=query: keyword.search(q, top_k=top_k))
                keyword_timings.append(elapsed)
                keyword_hits.append([hit.chunk.id for hit in hits])

            encoder = HashingTextEncoder(dim=512)
            flat_build, flat = _timed(lambda: FlatVectorChunkRetriever.from_root(root, encoder=encoder))
            for query in queries:
                elapsed, hits = _timed(lambda q=query: flat.search(q, top_k=top_k))
                flat_timings.append(elapsed)
                flat_hits.append([hit.chunk.id for hit in hits])

        memory_profile = _memory_profile(root, graph_path, kg_payload_tokens)

    return {
        "root": str(root),
        "stats": cold_result["stats"],
        "cold_index_s": cold,
        "warm_incremental_s": warm,
        "warm_changed_files": warm_result["stats"]["changed_files"],
        "warm_unchanged_files": warm_result["stats"]["unchanged_files"],
        "queries": queries,
        "kg_query_s": _timing_summary(kg_timings),
        "keyword_build_s": keyword_build,
        "keyword_query_s": _timing_summary(keyword_timings) if include_baselines else None,
        "flat_build_s": flat_build,
        "flat_query_s": _timing_summary(flat_timings) if include_baselines else None,
        "memory_profile": memory_profile,
        "sample_hits": {
            "kg": kg_hits[:3],
            "keyword": keyword_hits[:3],
            "flat": flat_hits[:3],
        },
    }


def _timed(fn: Callable):
    start = time.perf_counter()
    result = fn()
    return time.perf_counter() - start, result


def _timing_summary(values: list[float]) -> dict[str, float]:
    if not values:
        return {"mean": 0.0, "median": 0.0, "min": 0.0, "max": 0.0}
    return {
        "mean": statistics.fmean(values),
        "median": statistics.median(values),
        "min": min(values),
        "max": max(values),
    }


def _hit_summary(hits: list[dict]) -> list[str]:
    return [
        f"{hit.get('type')}:{hit.get('name')}@{hit.get('path') or ''}"
        for hit in hits
    ]


def _memory_profile(root: Path, graph_path: Path, query_payload_tokens: list[int]) -> dict:
    graph = InMemoryKG.load(graph_path)
    with tempfile.TemporaryDirectory(prefix="adaptive-kg-export-") as export_tmp:
        export_dir = Path(export_tmp)
        export_agent_graph(graph, root, export_dir)
        export_bytes = _tree_size_bytes(export_dir)
    graph_bytes = graph_path.stat().st_size if graph_path.exists() else 0
    return {
        "graph_pickle_bytes": graph_bytes,
        "graph_pickle_mib": graph_bytes / (1024 * 1024),
        "agent_export_bytes": export_bytes,
        "agent_export_mib": export_bytes / (1024 * 1024),
        "agent_export_est_tokens": _estimated_tokens_from_chars(export_bytes),
        "query_payload_est_tokens": _timing_summary(query_payload_tokens),
    }


def _tree_size_bytes(root: Path) -> int:
    total = 0
    for path in root.rglob("*"):
        if path.is_file():
            total += path.stat().st_size
    return total


def _estimated_json_tokens(payload: object) -> int:
    return _estimated_tokens_from_chars(len(json.dumps(payload, ensure_ascii=False)))


def _estimated_tokens_from_chars(char_count: int) -> int:
    # A coarse, model-agnostic approximation for English/code JSON payloads.
    return max(1, round(char_count / 4))


def _print_report(results: list[dict]) -> None:
    for result in results:
        stats = result["stats"]
        print(f"\nRepo: {result['root']}")
        print(
            f"  graph: nodes={stats['graph_nodes']} edges={stats['graph_edges']} "
            f"changed_files={stats['changed_files']}"
        )
        print(f"  cold index: {result['cold_index_s']:.3f}s")
        print(
            f"  warm incremental: {result['warm_incremental_s']:.3f}s "
            f"(changed={result['warm_changed_files']}, unchanged={result['warm_unchanged_files']})"
        )
        print(
            "  query mean: "
            f"kg={result['kg_query_s']['mean']:.4f}s "
            + (
                f"keyword={result['keyword_query_s']['mean']:.4f}s "
                f"flat={result['flat_query_s']['mean']:.4f}s"
                if result["keyword_query_s"] is not None and result["flat_query_s"] is not None
                else "baselines=skipped"
            )
        )
        if result["keyword_build_s"] is not None and result["flat_build_s"] is not None:
            print(
                "  baseline build: "
                f"keyword={result['keyword_build_s']:.3f}s "
                f"flat={result['flat_build_s']:.3f}s"
            )
        memory = result["memory_profile"]
        print(
            "  memory/token footprint: "
            f"graph={memory['graph_pickle_mib']:.2f}MiB "
            f"export≈{memory['agent_export_est_tokens']} tokens "
            f"query≈{memory['query_payload_est_tokens']['mean']:.0f} tokens"
        )
        print("  sample KG hits:")
        for query, hits in zip(result["queries"][:3], result["sample_hits"]["kg"]):
            print(f"    {query!r}: {hits[:3]}")


if __name__ == "__main__":
    raise SystemExit(main())
