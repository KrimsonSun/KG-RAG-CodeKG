"""Local HTTP API for the persistent code KG service.

The service is intentionally stdlib-only. It gives IDE extensions, Continue
providers, MCP adapters, and coding agents a stable API without pulling in a
web framework before the storage/retrieval contracts settle.
"""

from __future__ import annotations

import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .agent_export import export_agent_graph
from .code_graph import CodeGraphIndexer, IndexStats
from .encoder import HashingTextEncoder
from .graph import InMemoryKG, KGEdge, KGNode
from .retriever import GraphRetriever, RetrievalHit


DEFAULT_GRAPH_DIR = ".adaptive_kg"
DEFAULT_GRAPH_NAME = "graph.pkl"


class KGService:
    """Persistent repo KG operations shared by HTTP, IDE, and future MCP layers."""

    def __init__(self, *, encoder_dim: int = 512, lexical_prefilter: int = 800) -> None:
        self.encoder = HashingTextEncoder(dim=encoder_dim)
        self.lexical_prefilter = lexical_prefilter
        self._graph_cache: dict[Path, tuple[float | None, InMemoryKG]] = {}

    def index_workspace(
        self,
        root: str | Path,
        *,
        graph_path: str | Path | None = None,
        incremental: bool = True,
        agent_export: bool = True,
    ) -> dict[str, Any]:
        root_path = Path(root).resolve()
        graph_file = _graph_path(root_path, graph_path)
        graph = self._load_graph(graph_file)
        indexer = CodeGraphIndexer(graph=graph, encoder=self.encoder)
        stats = indexer.index_incremental(root_path) if incremental else indexer.index(root_path)
        graph_file.parent.mkdir(parents=True, exist_ok=True)
        graph.save(graph_file)

        export_manifest = None
        if agent_export:
            export_manifest = export_agent_graph(graph, root_path, graph_file.parent)
        self._cache_graph(graph_file, graph)

        return {
            "root": str(root_path),
            "graph_path": str(graph_file),
            "incremental": incremental,
            "stats": _stats_payload(stats),
            "agent_export": export_manifest,
        }

    def query(
        self,
        query: str,
        *,
        root: str | Path | None = None,
        graph_path: str | Path | None = None,
        top_k: int = 5,
        hops: int = 1,
        node_types: set[str] | None = None,
        ensure_indexed: bool = True,
    ) -> dict[str, Any]:
        if not query.strip():
            raise ValueError("query is required")
        root_path = Path(root).resolve() if root is not None else None
        graph_file = _graph_path(root_path, graph_path)
        if ensure_indexed and root_path is not None and not graph_file.exists():
            self.index_workspace(root_path, graph_path=graph_file, incremental=True, agent_export=True)
        graph = self._load_graph(graph_file)
        retriever = GraphRetriever(graph, self.encoder, lexical_prefilter=self.lexical_prefilter)
        hits = retriever.search(query, top_k=top_k, node_types=node_types)
        seed_ids = [hit.node.id for hit in hits]
        expanded = graph.neighbors(seed_ids, hops=hops)
        subgraph = graph.induced_subgraph(
            expanded,
            seed_scores={hit.node.id: hit.score for hit in hits},
        )
        return {
            "query": query,
            "graph_path": str(graph_file),
            "hits": [_hit_payload(rank, hit) for rank, hit in enumerate(hits, start=1)],
            "subgraph": {
                "nodes": [_node_payload(node) for node in subgraph.nodes],
                "edges": [_edge_payload(graph, edge) for edge in subgraph.edges],
                "node_count": len(subgraph.nodes),
                "edge_count": len(subgraph.edges),
            },
        }

    def delete_path(
        self,
        path: str,
        *,
        root: str | Path | None = None,
        graph_path: str | Path | None = None,
        agent_export: bool = True,
    ) -> dict[str, Any]:
        if not path.strip():
            raise ValueError("path is required")
        root_path = Path(root).resolve() if root is not None else None
        graph_file = _graph_path(root_path, graph_path)
        graph = self._load_graph(graph_file)
        removed_nodes = graph.remove_nodes_by_path(path)
        removed_edges = graph.remove_edges_by_metadata("source_path", path)
        graph.save(graph_file)
        self._cache_graph(graph_file, graph)

        export_manifest = None
        if agent_export and root_path is not None:
            export_manifest = export_agent_graph(graph, root_path, graph_file.parent)

        return {
            "graph_path": str(graph_file),
            "path": path,
            "removed_nodes": removed_nodes,
            "removed_edges": removed_edges,
            "agent_export": export_manifest,
        }

    def propose_update(
        self,
        update: dict[str, Any],
        *,
        root: str | Path,
        graph_path: str | Path | None = None,
    ) -> dict[str, Any]:
        root_path = Path(root).resolve()
        graph_file = _graph_path(root_path, graph_path)
        updates_path = graph_file.parent / "pending_updates.jsonl"
        updates_path.parent.mkdir(parents=True, exist_ok=True)
        with updates_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(update, ensure_ascii=False, sort_keys=True) + "\n")
        return {
            "root": str(root_path),
            "pending_updates": str(updates_path),
            "accepted": False,
            "queued": True,
        }

    def pending_updates(
        self,
        *,
        root: str | Path,
        graph_path: str | Path | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        root_path = Path(root).resolve()
        graph_file = _graph_path(root_path, graph_path)
        updates_path = graph_file.parent / "pending_updates.jsonl"
        updates = _read_pending_updates(updates_path, limit=limit)
        return {
            "root": str(root_path),
            "pending_updates": str(updates_path),
            "count": _count_jsonl(updates_path),
            "returned": len(updates),
            "updates": updates,
        }

    def summary(self, *, root: str | Path | None = None, graph_path: str | Path | None = None) -> dict[str, Any]:
        root_path = Path(root).resolve() if root is not None else None
        graph_file = _graph_path(root_path, graph_path)
        graph = self._load_graph(graph_file)
        by_type: dict[str, int] = {}
        for node in graph.nodes.values():
            by_type[node.type] = by_type.get(node.type, 0) + 1
        return {
            "graph_path": str(graph_file),
            "nodes": len(graph.nodes),
            "edges": len(graph.edges),
            "node_types": by_type,
        }

    def status(self, *, root: str | Path, graph_path: str | Path | None = None) -> dict[str, Any]:
        root_path = Path(root).resolve()
        graph_file = _graph_path(root_path, graph_path)
        graph_dir = graph_file.parent
        summary = self.summary(root=root_path, graph_path=graph_file)
        manifest_path = graph_dir / "manifest.json"
        pending_path = graph_dir / "pending_updates.jsonl"
        manifest = _read_json_file(manifest_path)
        return {
            "root": str(root_path),
            "graph_path": str(graph_file),
            "graph_exists": graph_file.exists(),
            "graph_mtime": graph_file.stat().st_mtime if graph_file.exists() else None,
            "agent_export_dir": str(graph_dir),
            "agent_export_exists": manifest_path.exists(),
            "manifest_path": str(manifest_path),
            "agent_protocol_path": str(graph_dir / "AGENT_PROTOCOL.md"),
            "pending_updates_path": str(pending_path),
            "pending_updates": _count_jsonl(pending_path),
            "summary": summary,
            "manifest": manifest,
        }

    def _load_graph(self, graph_path: Path) -> InMemoryKG:
        graph_path = graph_path.resolve()
        if graph_path.exists():
            mtime = graph_path.stat().st_mtime
            cached = self._graph_cache.get(graph_path)
            if cached is not None and cached[0] == mtime:
                return cached[1]
            graph = InMemoryKG.load(graph_path)
            self._graph_cache[graph_path] = (mtime, graph)
            return graph
        return InMemoryKG()

    def _cache_graph(self, graph_path: Path, graph: InMemoryKG) -> None:
        graph_path = graph_path.resolve()
        mtime = graph_path.stat().st_mtime if graph_path.exists() else None
        self._graph_cache[graph_path] = (mtime, graph)


def make_handler(service: KGService) -> type[BaseHTTPRequestHandler]:
    class KGRequestHandler(BaseHTTPRequestHandler):
        server_version = "AdaptiveKGHTTP/0.1"

        def do_GET(self) -> None:  # noqa: N802 - stdlib handler API
            parsed = urlparse(self.path)
            if parsed.path == "/health":
                self._send_json({"ok": True})
                return
            self._send_json({"error": "not found", "path": parsed.path}, HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802 - stdlib handler API
            parsed = urlparse(self.path)
            try:
                payload = self._read_json()
                if parsed.path == "/v1/index":
                    result = service.index_workspace(
                        payload["root"],
                        graph_path=payload.get("graph_path"),
                        incremental=bool(payload.get("incremental", True)),
                        agent_export=bool(payload.get("agent_export", True)),
                    )
                elif parsed.path == "/v1/query":
                    result = service.query(
                        payload["query"],
                        root=payload.get("root"),
                        graph_path=payload.get("graph_path"),
                        top_k=int(payload.get("top_k", 5)),
                        hops=int(payload.get("hops", 1)),
                        node_types=set(payload["node_types"]) if payload.get("node_types") else None,
                        ensure_indexed=bool(payload.get("ensure_indexed", True)),
                    )
                elif parsed.path == "/v1/delete_path":
                    result = service.delete_path(
                        payload["path"],
                        root=payload.get("root"),
                        graph_path=payload.get("graph_path"),
                        agent_export=bool(payload.get("agent_export", True)),
                    )
                elif parsed.path == "/v1/propose_update":
                    result = service.propose_update(
                        payload["update"],
                        root=payload["root"],
                        graph_path=payload.get("graph_path"),
                    )
                elif parsed.path == "/v1/pending_updates":
                    result = service.pending_updates(
                        root=payload["root"],
                        graph_path=payload.get("graph_path"),
                        limit=int(payload.get("limit", 50)),
                    )
                elif parsed.path == "/v1/summary":
                    result = service.summary(root=payload.get("root"), graph_path=payload.get("graph_path"))
                elif parsed.path == "/v1/status":
                    result = service.status(root=payload["root"], graph_path=payload.get("graph_path"))
                else:
                    self._send_json({"error": "not found", "path": parsed.path}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json(result)
            except (KeyError, ValueError, TypeError) as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            except Exception as exc:  # pragma: no cover - defensive boundary for local server
                self._send_json({"error": f"{type(exc).__name__}: {exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8")
            return json.loads(raw)

        def _send_json(self, payload: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
            body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return KGRequestHandler


def serve(host: str = "127.0.0.1", port: int = 8765, *, service: KGService | None = None) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(service or KGService()))
    server.serve_forever()
    return server


def _graph_path(root: Path | None, graph_path: str | Path | None) -> Path:
    if graph_path is not None:
        return Path(graph_path).expanduser().resolve()
    if root is None:
        raise ValueError("root or graph_path is required")
    return root / DEFAULT_GRAPH_DIR / DEFAULT_GRAPH_NAME


def _stats_payload(stats: IndexStats) -> dict[str, int]:
    return {
        "nodes_seen": stats.nodes_seen,
        "edges_seen": stats.edges_seen,
        "graph_nodes": stats.graph_nodes,
        "graph_edges": stats.graph_edges,
        "changed_files": stats.changed_files,
        "unchanged_files": stats.unchanged_files,
        "deleted_files": stats.deleted_files,
    }


def _hit_payload(rank: int, hit: RetrievalHit) -> dict[str, Any]:
    node = hit.node
    return {
        "rank": rank,
        "score": hit.score,
        **_node_payload(node),
    }


def _node_payload(node: KGNode) -> dict[str, Any]:
    return {
        "id": node.id,
        "external_id": node.metadata.get("external_id"),
        "type": node.type,
        "name": node.name,
        "path": node.metadata.get("path"),
        "line": node.metadata.get("start"),
        "end": node.metadata.get("end"),
        "description": node.description,
        "metadata": _public_metadata(node.metadata),
    }


def _edge_payload(graph: InMemoryKG, edge: KGEdge) -> dict[str, Any]:
    src = graph.nodes.get(edge.src)
    dst = graph.nodes.get(edge.dst)
    return {
        "id": edge.id,
        "src_external_id": src.metadata.get("external_id") if src else None,
        "dst_external_id": dst.metadata.get("external_id") if dst else None,
        "src_name": src.name if src else None,
        "dst_name": dst.name if dst else None,
        "type": edge.type,
        "confidence": edge.confidence,
        "metadata": _public_metadata(edge.metadata),
    }


def _public_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in metadata.items() if not str(key).startswith("_")}


def _read_json_file(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def _count_jsonl(path: Path) -> int:
    if not path.exists():
        return 0
    with path.open("r", encoding="utf-8") as f:
        return sum(1 for line in f if line.strip())


def _read_pending_updates(path: Path, *, limit: int) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    if limit <= 0:
        return []
    updates: list[dict[str, Any]] = []
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for line in lines[-limit:]:
        try:
            updates.append(json.loads(line))
        except json.JSONDecodeError:
            updates.append({"error": "invalid_json", "raw": line})
    return updates
