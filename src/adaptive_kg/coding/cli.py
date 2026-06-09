"""Installable command-line entry point for the coding-agent KG tool."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from adaptive_kg.api import KGService, serve
from adaptive_kg.coding.mcp import serve_stdio


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "mcp":
        serve_stdio(default_root=args.root)
        return 0

    if args.command == "serve":
        print(f"Adaptive KG API listening on http://{args.host}:{args.port}", flush=True)
        serve(args.host, args.port)
        return 0

    service = KGService()
    if args.command == "index":
        result = service.index_workspace(
            args.root,
            graph_path=args.graph_path,
            incremental=not args.no_incremental,
            agent_export=not args.no_agent_export,
            allow_embedding_provider_switch=args.allow_embedding_provider_switch,
            reset_graph=args.rebuild,
        )
        _emit(result, json_output=args.json)
        return 0

    if args.command == "query":
        result = service.query(
            args.query,
            root=args.root,
            graph_path=args.graph_path,
            top_k=args.top_k,
            hops=args.hops,
            ensure_indexed=not args.no_ensure_indexed,
            max_subgraph_nodes=args.max_subgraph_nodes,
            max_subgraph_edges=args.max_subgraph_edges,
            max_payload_tokens=args.max_payload_tokens,
            flat_fallback=not args.no_flat_fallback,
        )
        _emit(result, json_output=args.json)
        return 0

    if args.command == "summary":
        result = service.summary(root=args.root, graph_path=args.graph_path)
        _emit(result, json_output=args.json)
        return 0

    if args.command == "status":
        result = service.status(root=args.root, graph_path=args.graph_path)
        _emit(result, json_output=args.json)
        return 0

    if args.command == "links":
        result = service.links(root=args.root, action=args.links_command, target_root=getattr(args, "target_root", None))
        _emit(result, json_output=args.json)
        return 0

    if args.command == "pending-updates":
        result = service.pending_updates(root=args.root, graph_path=args.graph_path, limit=args.limit)
        _emit(result, json_output=args.json)
        return 0

    if args.command == "delete-path":
        result = service.delete_path(
            args.path,
            root=args.root,
            graph_path=args.graph_path,
            agent_export=not args.no_agent_export,
        )
        _emit(result, json_output=args.json)
        return 0

    if args.command == "quality":
        result = service.code_quality(
            root=args.root,
            paths=args.path,
            max_file_bytes=args.max_file_bytes,
            max_issues=args.max_issues,
        )
        _emit(result, json_output=args.json)
        return 0

    if args.command == "graph-audit":
        result = service.graph_audit(
            root=args.root,
            graph_path=args.graph_path,
            max_items=args.max_items,
        )
        _emit(result, json_output=args.json)
        return 0

    parser.error(f"unknown command: {args.command}")
    return 2


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="adaptive-kg-code")
    subcommands = parser.add_subparsers(dest="command", required=True)

    index = subcommands.add_parser("index", help="Incrementally index a repository")
    _add_root(index)
    _add_graph_path(index)
    _add_json(index)
    index.add_argument("--no-incremental", action="store_true")
    index.add_argument("--no-agent-export", action="store_true")
    index.add_argument("--rebuild", action="store_true", help="Discard the existing graph and rebuild it from scratch.")
    index.add_argument(
        "--allow-embedding-provider-switch",
        action="store_true",
        help="Allow reusing the graph when only the embedding provider/base URL changed for the same model.",
    )

    query = subcommands.add_parser("query", help="Query the persistent repository KG")
    _add_root(query)
    _add_graph_path(query)
    _add_json(query)
    query.add_argument("query")
    query.add_argument("--top-k", type=int, default=8)
    query.add_argument("--hops", type=int, default=1)
    query.add_argument("--max-subgraph-nodes", type=int, default=80)
    query.add_argument("--max-subgraph-edges", type=int, default=160)
    query.add_argument("--max-payload-tokens", type=int, default=12000)
    query.add_argument("--no-ensure-indexed", action="store_true")
    query.add_argument(
        "--no-flat-fallback",
        action="store_true",
        help="Disable flat vector chunk RAG fusion when graph retrieval is weak.",
    )

    summary = subcommands.add_parser("summary", help="Print persistent KG summary")
    _add_root(summary)
    _add_graph_path(summary)
    _add_json(summary)

    status = subcommands.add_parser("status", help="Print graph/export/pending-update status")
    _add_root(status)
    _add_graph_path(status)
    _add_json(status)

    links = subcommands.add_parser("links", help="Manage linked repository graphs")
    links_subcommands = links.add_subparsers(dest="links_command", required=True)
    links_list = links_subcommands.add_parser("list", help="List linked and available indexed repositories")
    _add_root(links_list)
    _add_json(links_list)
    links_status = links_subcommands.add_parser("status", help="Print linked repository status")
    _add_root(links_status)
    _add_json(links_status)
    links_add = links_subcommands.add_parser("add", help="Link an already-indexed repository")
    _add_root(links_add)
    _add_json(links_add)
    links_add.add_argument("target_root", type=Path)
    links_remove = links_subcommands.add_parser("remove", help="Remove a linked repository")
    _add_root(links_remove)
    _add_json(links_remove)
    links_remove.add_argument("target_root", type=Path)

    pending = subcommands.add_parser("pending-updates", help="Print queued agent graph update proposals")
    _add_root(pending)
    _add_graph_path(pending)
    _add_json(pending)
    pending.add_argument("--limit", type=int, default=50)

    delete_path = subcommands.add_parser("delete-path", help="Remove a stale path from the KG")
    _add_root(delete_path)
    _add_graph_path(delete_path)
    _add_json(delete_path)
    delete_path.add_argument("path")
    delete_path.add_argument("--no-agent-export", action="store_true")

    quality = subcommands.add_parser("quality", help="Evaluate static code quality for a repository")
    _add_root(quality)
    _add_json(quality)
    quality.add_argument(
        "--path",
        action="append",
        help="Optional file or directory to evaluate. Repeat to evaluate multiple targets.",
    )
    quality.add_argument("--max-file-bytes", type=int, default=512_000)
    quality.add_argument("--max-issues", type=int, default=100)

    graph_audit = subcommands.add_parser("graph-audit", help="Produce an LLM-reviewable graph health audit")
    _add_root(graph_audit)
    _add_graph_path(graph_audit)
    _add_json(graph_audit)
    graph_audit.add_argument("--max-items", type=int, default=50)

    mcp = subcommands.add_parser("mcp", help="Run the stdio MCP server")
    _add_root(mcp)

    http = subcommands.add_parser("serve", help="Run the optional local HTTP API")
    http.add_argument("--host", default="127.0.0.1")
    http.add_argument("--port", type=int, default=8765)

    return parser


def _add_root(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("root", nargs="?", default=".", type=Path, help="Repository root")


def _add_graph_path(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--graph-path", type=Path, help="Optional explicit graph.pkl path")


def _add_json(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON")


def _emit(payload: dict[str, Any], *, json_output: bool) -> None:
    if json_output:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    print(json.dumps(_compact_payload(payload), ensure_ascii=False, indent=2))


def _compact_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if "subgraph" not in payload:
        return payload
    compact = dict(payload)
    subgraph = payload["subgraph"]
    compact["subgraph"] = {
        "node_count": subgraph.get("node_count", 0),
        "edge_count": subgraph.get("edge_count", 0),
        "expanded_node_count": subgraph.get("expanded_node_count", 0),
        "expanded_edge_count": subgraph.get("expanded_edge_count", 0),
        "truncated": subgraph.get("truncated", False),
        "limits": subgraph.get("limits", {}),
        "budget": subgraph.get("budget", {}),
    }
    compact["hits"] = payload.get("hits", [])[:10]
    return compact


if __name__ == "__main__":
    raise SystemExit(main())
