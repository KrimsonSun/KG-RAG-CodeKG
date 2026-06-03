"""Index a code repository into the lightweight KG and query it.

Usage:
    PYTHONPATH=src python -m scripts.code_graph_demo . --query "where is alpha updated"
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from adaptive_kg import CodeGraphIndexer, GraphRetriever, HashingTextEncoder, InMemoryKG, export_agent_graph


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path, help="Repository root to index")
    parser.add_argument("--out", type=Path, default=Path("cache/code_graph.pkl"))
    parser.add_argument("--query", default="")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--hops", type=int, default=1)
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    parser.add_argument("--agent-export", type=Path, help="Export JSONL/Markdown graph package for coding agents")
    args = parser.parse_args()

    encoder = HashingTextEncoder(dim=512)
    graph = InMemoryKG()
    indexer = CodeGraphIndexer(graph=graph, encoder=encoder)
    stats = indexer.index(args.root)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    graph.save(args.out)

    payload = {
        "root": str(args.root.resolve()),
        "graph_path": str(args.out),
        "stats": {
            "nodes_seen": stats.nodes_seen,
            "edges_seen": stats.edges_seen,
            "graph_nodes": stats.graph_nodes,
            "graph_edges": stats.graph_edges,
        },
        "hits": [],
        "subgraph": None,
        "agent_export": None,
    }

    if args.agent_export:
        payload["agent_export"] = export_agent_graph(graph, args.root, args.agent_export)

    if args.query:
        retriever = GraphRetriever(graph, encoder)
        hits = retriever.search(args.query, top_k=args.top_k)
        payload["hits"] = [_hit_payload(rank, hit) for rank, hit in enumerate(hits, start=1)]
        subgraph = retriever.retrieve(args.query, top_k=args.top_k, hops=args.hops)
        payload["subgraph"] = {
            "nodes": len(subgraph.nodes),
            "edges": len(subgraph.edges),
        }

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    print(
        f"indexed nodes={stats.graph_nodes} edges={stats.graph_edges} "
        f"from {args.root.resolve()}"
    )
    print(f"saved graph to {args.out}")
    if payload["agent_export"]:
        print(f"agent export: {args.agent_export}")

    if args.query:
        print("\nTop hits:")
        for hit in payload["hits"]:
            loc = f"{hit['path']}:{hit['line']}" if hit["line"] is not None else hit["path"]
            print(
                f"{hit['rank']}. {hit['type']} {hit['name']} "
                f"score={hit['score']:.3f} {loc}"
            )

        subgraph = payload["subgraph"] or {"nodes": 0, "edges": 0}
        print(f"\nExpanded subgraph: nodes={subgraph['nodes']} edges={subgraph['edges']}")


def _hit_payload(rank, hit):
    path = hit.node.metadata.get("path", "")
    start = hit.node.metadata.get("start")
    return {
        "rank": rank,
        "type": hit.node.type,
        "name": hit.node.name,
        "score": hit.score,
        "path": path,
        "line": start,
        "external_id": hit.node.metadata.get("external_id"),
        "description": hit.node.description,
    }


if __name__ == "__main__":
    main()
