"""MCP stdio server for the Adaptive KG coding-tool surface."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable, BinaryIO

from adaptive_kg.api import KGService


INSTRUCTIONS = (
    "Adaptive KG provides a persistent repo knowledge graph for coding agents. "
    "Do not wait for the user to explicitly ask for repo memory. For repository-understanding, "
    "code navigation, architecture, debugging, review, and change-planning tasks, prefer "
    "the graph before reading broad source files: call adaptive_kg_status first, then "
    "adaptive_kg_index if the graph is missing, stale, or lacks an agent export, then "
    "adaptive_kg_query with a compact top_k/hops budget. Use returned file paths, symbols, "
    "and edges to identify the smallest source snippets that still need direct inspection. "
    "Only bypass Adaptive KG for tiny single-file questions, explicit user requests to avoid "
    "tools, or when MCP tools are unavailable. Only fall back to broad file reads when graph "
    "evidence is missing, stale, or contradictory. "
    "For high-impact changes or suspicious results, call adaptive_kg_graph_audit and let "
    "the host LLM review the audit candidates against targeted source reads. "
    "Use adaptive_kg_propose_update for agent-discovered graph facts; do not edit "
    "generated graph files directly."
)


class AdaptiveKGMCPServer:
    def __init__(self, *, default_root: str | Path = ".") -> None:
        self.default_root = str(Path(default_root).resolve())
        self.service = KGService()
        self.tools: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
            "adaptive_kg_index": self._tool_index,
            "adaptive_kg_query": self._tool_query,
            "adaptive_kg_delete_path": self._tool_delete_path,
            "adaptive_kg_propose_update": self._tool_propose_update,
            "adaptive_kg_summary": self._tool_summary,
            "adaptive_kg_status": self._tool_status,
            "adaptive_kg_pending_updates": self._tool_pending_updates,
            "adaptive_kg_code_quality": self._tool_code_quality,
            "adaptive_kg_graph_audit": self._tool_graph_audit,
        }

    def handle(self, message: dict[str, Any]) -> dict[str, Any] | None:
        method = message.get("method")
        msg_id = message.get("id")
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": message.get("params", {}).get("protocolVersion", "2024-11-05"),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "adaptive-kg", "version": "0.1.0"},
                    "instructions": INSTRUCTIONS,
                },
            }
        if method == "notifications/initialized":
            return None
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": _tool_schemas()}}
        if method == "tools/call":
            return self._handle_tool_call(message)
        if msg_id is None:
            return None
        return _error(msg_id, -32601, f"Unknown method: {method}")

    def _handle_tool_call(self, message: dict[str, Any]) -> dict[str, Any]:
        msg_id = message.get("id")
        params = message.get("params", {})
        name = params.get("name")
        arguments = params.get("arguments") or {}
        tool = self.tools.get(name)
        if tool is None:
            return _error(msg_id, -32601, f"Unknown tool: {name}")
        try:
            result = tool(arguments)
            return _tool_result(msg_id, result)
        except Exception as exc:  # pragma: no cover - defensive process boundary
            return _tool_result(msg_id, {"error": f"{type(exc).__name__}: {exc}"}, is_error=True)

    def _root(self, args: dict[str, Any]) -> str:
        return str(Path(args.get("root") or self.default_root).resolve())

    def _tool_index(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.service.index_workspace(
            self._root(args),
            graph_path=args.get("graph_path"),
            incremental=bool(args.get("incremental", True)),
            agent_export=bool(args.get("agent_export", True)),
            allow_embedding_provider_switch=bool(args.get("allow_embedding_provider_switch", False)),
            reset_graph=bool(args.get("reset_graph", False)),
        )

    def _tool_query(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.service.query(
            args["query"],
            root=self._root(args),
            graph_path=args.get("graph_path"),
            top_k=int(args.get("top_k", 8)),
            hops=int(args.get("hops", 1)),
            node_types=set(args["node_types"]) if args.get("node_types") else None,
            ensure_indexed=bool(args.get("ensure_indexed", True)),
            max_subgraph_nodes=int(args.get("max_subgraph_nodes", 80)),
            max_subgraph_edges=int(args.get("max_subgraph_edges", 160)),
            max_payload_tokens=int(args.get("max_payload_tokens", 12000)),
        )

    def _tool_delete_path(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.service.delete_path(
            args["path"],
            root=self._root(args),
            graph_path=args.get("graph_path"),
            agent_export=bool(args.get("agent_export", True)),
        )

    def _tool_propose_update(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.service.propose_update(
            args["update"],
            root=self._root(args),
            graph_path=args.get("graph_path"),
        )

    def _tool_summary(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.service.summary(root=self._root(args), graph_path=args.get("graph_path"))

    def _tool_status(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.service.status(root=self._root(args), graph_path=args.get("graph_path"))

    def _tool_pending_updates(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.service.pending_updates(
            root=self._root(args),
            graph_path=args.get("graph_path"),
            limit=int(args.get("limit", 50)),
        )

    def _tool_code_quality(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.service.code_quality(
            root=self._root(args),
            paths=args.get("paths"),
            max_file_bytes=int(args.get("max_file_bytes", 512_000)),
            max_issues=int(args.get("max_issues", 100)),
        )

    def _tool_graph_audit(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.service.graph_audit(
            root=self._root(args),
            graph_path=args.get("graph_path"),
            max_items=int(args.get("max_items", 50)),
        )


def serve_stdio(
    *,
    default_root: str | Path = ".",
    input_stream: BinaryIO | None = None,
    output_stream: BinaryIO | None = None,
) -> None:
    server = AdaptiveKGMCPServer(default_root=default_root)
    input_stream = input_stream or sys.stdin.buffer
    output_stream = output_stream or sys.stdout.buffer
    for message in read_mcp_messages(input_stream):
        response = server.handle(message)
        if response is not None:
            write_mcp_message(output_stream, response)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=".", help="Default workspace root for MCP tool calls")
    args = parser.parse_args(argv)
    serve_stdio(default_root=args.root)
    return 0


def read_mcp_messages(stream: BinaryIO) -> Any:
    while True:
        headers: dict[str, str] = {}
        while True:
            line = stream.readline()
            if not line:
                return
            line = line.decode("ascii", errors="replace").strip()
            if line == "":
                break
            key, _, value = line.partition(":")
            headers[key.lower()] = value.strip()
        length = int(headers.get("content-length", "0"))
        if length <= 0:
            continue
        raw = stream.read(length)
        if not raw:
            return
        yield json.loads(raw.decode("utf-8"))


def write_mcp_message(stream: BinaryIO, payload: dict[str, Any]) -> None:
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    stream.write(f"Content-Length: {len(body)}\r\n\r\n".encode("ascii"))
    stream.write(body)
    stream.flush()


def _tool_result(msg_id: Any, result: dict[str, Any], *, is_error: bool = False) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "result": {
            "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}],
            "isError": is_error,
        },
    }


def _error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _tool_schemas() -> list[dict[str, Any]]:
    root_prop = {"type": "string", "description": "Workspace root. Defaults to the MCP server --root."}
    graph_path_prop = {"type": "string", "description": "Optional explicit graph.pkl path."}
    return [
        {
            "name": "adaptive_kg_index",
            "description": "Incrementally index a repository into the persistent Adaptive KG.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "root": root_prop,
                    "graph_path": graph_path_prop,
                    "incremental": {"type": "boolean", "default": True},
                    "agent_export": {"type": "boolean", "default": True},
                    "reset_graph": {
                        "type": "boolean",
                        "default": False,
                        "description": "Discard the existing graph and rebuild it from scratch.",
                    },
                    "allow_embedding_provider_switch": {
                        "type": "boolean",
                        "default": False,
                        "description": "Allow reuse when only the embedding provider/base URL changed for the same model.",
                    },
                },
            },
        },
        {
            "name": "adaptive_kg_query",
            "description": "Query the persistent repo KG for files, symbols, and graph context.",
            "inputSchema": {
                "type": "object",
                "required": ["query"],
                "properties": {
                    "query": {"type": "string"},
                    "root": root_prop,
                    "graph_path": graph_path_prop,
                    "top_k": {"type": "integer", "default": 8},
                    "hops": {"type": "integer", "default": 1},
                    "max_subgraph_nodes": {
                        "type": "integer",
                        "default": 80,
                        "description": "Maximum graph nodes returned in the response payload.",
                    },
                    "max_subgraph_edges": {
                        "type": "integer",
                        "default": 160,
                        "description": "Maximum graph edges returned in the response payload.",
                    },
                    "max_payload_tokens": {
                        "type": "integer",
                        "default": 12000,
                        "description": "Approximate JSON token budget for hits and returned graph context.",
                    },
                    "node_types": {"type": "array", "items": {"type": "string"}},
                    "ensure_indexed": {"type": "boolean", "default": True},
                },
            },
        },
        {
            "name": "adaptive_kg_delete_path",
            "description": "Remove a stale file path and its graph facts from the persistent KG.",
            "inputSchema": {
                "type": "object",
                "required": ["path"],
                "properties": {
                    "path": {"type": "string"},
                    "root": root_prop,
                    "graph_path": graph_path_prop,
                    "agent_export": {"type": "boolean", "default": True},
                },
            },
        },
        {
            "name": "adaptive_kg_propose_update",
            "description": "Append an evidence-backed graph update proposal for later validation.",
            "inputSchema": {
                "type": "object",
                "required": ["update"],
                "properties": {
                    "root": root_prop,
                    "graph_path": graph_path_prop,
                    "update": {"type": "object"},
                },
            },
        },
        {
            "name": "adaptive_kg_summary",
            "description": "Return persistent KG node/edge counts and type distribution.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "root": root_prop,
                    "graph_path": graph_path_prop,
                },
            },
        },
        {
            "name": "adaptive_kg_status",
            "description": "Return graph, export, manifest, and pending-update status for a workspace.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "root": root_prop,
                    "graph_path": graph_path_prop,
                },
            },
        },
        {
            "name": "adaptive_kg_pending_updates",
            "description": "Return queued agent graph update proposals from pending_updates.jsonl.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "root": root_prop,
                    "graph_path": graph_path_prop,
                    "limit": {"type": "integer", "default": 50},
                },
            },
        },
        {
            "name": "adaptive_kg_code_quality",
            "description": "Score Python code quality with static syntax, structure, loop, nesting, and security checks.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "root": root_prop,
                    "paths": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional files or directories to evaluate relative to root.",
                    },
                    "max_file_bytes": {"type": "integer", "default": 512000},
                    "max_issues": {"type": "integer", "default": 100},
                },
            },
        },
        {
            "name": "adaptive_kg_graph_audit",
            "description": "Produce an LLM-reviewable audit packet for graph health, missing edges, parse errors, and stale-looking graph facts.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "root": root_prop,
                    "graph_path": {"type": "string"},
                    "max_items": {"type": "integer", "default": 50},
                },
            },
        },
    ]


if __name__ == "__main__":
    raise SystemExit(main())
