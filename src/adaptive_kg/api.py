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
from .baselines import FlatVectorChunkRetriever
from .code_graph import CodeGraphIndexer, IndexStats
from .code_quality import evaluate_code_quality
from .encoder import TextEncoder, create_text_encoder, encoder_profile
from .graph import InMemoryKG, KGEdge, KGNode
from .links import add_link, link_status, read_registry, register_indexed_repo, remove_link
from .retriever import GraphRetriever, RetrievalHit


DEFAULT_GRAPH_DIR = ".adaptive_kg"
DEFAULT_GRAPH_NAME = "graph.pkl"
DEFAULT_MAX_SUBGRAPH_NODES = 80
DEFAULT_MAX_SUBGRAPH_EDGES = 160
DEFAULT_MAX_PAYLOAD_TOKENS = 12_000
DEFAULT_PAYLOAD_DESCRIPTION_CHARS = 1_600
DEFAULT_PAYLOAD_METADATA_CHARS = 600
DEFAULT_CONTEXT_WINDOW_TOKENS = 100_000_000
EMBEDDING_PROFILE_META = "embedding_profile"
# Hybrid flat-RAG fallback: when graph retrieval is empty or its best score is
# below this threshold, also pull raw file chunks (flat vector RAG) and fuse
# them into the response so weak-graph queries still get useful context.
DEFAULT_FLAT_FALLBACK_SCORE = 0.15
DEFAULT_FLAT_FALLBACK_CHUNKS = 5
DEFAULT_FLAT_CHUNK_PREVIEW_CHARS = 800


class KGService:
    """Persistent repo KG operations shared by HTTP, IDE, and future MCP layers."""

    def __init__(
        self,
        *,
        encoder: TextEncoder | None = None,
        encoder_dim: int = 512,
        embedding_provider: str | None = None,
        lexical_prefilter: int = 800,
    ) -> None:
        self.encoder = encoder or create_text_encoder(dim=encoder_dim, provider=embedding_provider)
        self.lexical_prefilter = lexical_prefilter
        self._graph_cache: dict[Path, tuple[float | None, InMemoryKG]] = {}

    def index_workspace(
        self,
        root: str | Path,
        *,
        graph_path: str | Path | None = None,
        incremental: bool = True,
        agent_export: bool = True,
        allow_embedding_provider_switch: bool = False,
        reset_graph: bool = False,
    ) -> dict[str, Any]:
        root_path = Path(root).resolve()
        graph_file = _graph_path(root_path, graph_path)
        graph = InMemoryKG() if reset_graph else self._load_graph(graph_file)
        embedding_profile = _validate_embedding_profile(
            graph,
            encoder_profile(self.encoder),
            allow_provider_switch=allow_embedding_provider_switch,
        )
        indexer = CodeGraphIndexer(graph=graph, encoder=self.encoder)
        stats = indexer.index_incremental(root_path) if incremental else indexer.index(root_path)
        graph_file.parent.mkdir(parents=True, exist_ok=True)
        graph.metadata[EMBEDDING_PROFILE_META] = embedding_profile["active_profile"]
        graph.save(graph_file)

        export_manifest = None
        if agent_export:
            export_manifest = export_agent_graph(graph, root_path, graph_file.parent)
        self._cache_graph(graph_file, graph)
        registry_record = register_indexed_repo(root_path, graph_path=graph_file)

        return {
            "root": str(root_path),
            "graph_path": str(graph_file),
            "incremental": incremental,
            "reset_graph": reset_graph,
            "stats": _stats_payload(stats),
            "agent_export": export_manifest,
            "embedding_profile": embedding_profile,
            "registry_record": registry_record,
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
        max_subgraph_nodes: int = DEFAULT_MAX_SUBGRAPH_NODES,
        max_subgraph_edges: int = DEFAULT_MAX_SUBGRAPH_EDGES,
        max_payload_tokens: int = DEFAULT_MAX_PAYLOAD_TOKENS,
        flat_fallback: bool = True,
        flat_fallback_threshold: float = DEFAULT_FLAT_FALLBACK_SCORE,
        flat_fallback_chunks: int = DEFAULT_FLAT_FALLBACK_CHUNKS,
    ) -> dict[str, Any]:
        if not query.strip():
            raise ValueError("query is required")
        root_path = Path(root).resolve() if root is not None else None
        graph_file = _graph_path(root_path, graph_path)
        if ensure_indexed and root_path is not None and not graph_file.exists():
            self.index_workspace(root_path, graph_path=graph_file, incremental=True, agent_export=True)
        graph = self._load_graph(graph_file)
        embedding_profile = _validate_embedding_profile(
            graph,
            encoder_profile(self.encoder),
            allow_provider_switch=False,
        )
        retriever = GraphRetriever(graph, self.encoder, lexical_prefilter=self.lexical_prefilter)
        hits = retriever.search(query, top_k=top_k, node_types=node_types)
        seed_ids = [hit.node.id for hit in hits]
        expanded = graph.neighbors(seed_ids, hops=hops)
        retained = _select_subgraph_node_ids(
            graph,
            seed_ids,
            expanded,
            max_nodes=max_subgraph_nodes,
        )
        subgraph = graph.induced_subgraph(
            retained,
            seed_scores={hit.node.id: hit.score for hit in hits},
        )
        flat_fallback_payload = self._maybe_flat_fallback(
            query,
            hits,
            root_path=root_path,
            enabled=flat_fallback,
            threshold=flat_fallback_threshold,
            top_k=flat_fallback_chunks,
        )
        hit_payloads = _fit_hit_payloads_to_budget(
            [_hit_payload(rank, hit) for rank, hit in enumerate(hits, start=1)],
            max_payload_tokens=max_payload_tokens,
        )
        packed = _pack_query_payload(
            graph,
            hit_payloads=hit_payloads,
            nodes=subgraph.nodes,
            edges=subgraph.edges,
            expanded_node_count=len(expanded),
            max_nodes=max_subgraph_nodes,
            max_edges=max_subgraph_edges,
            max_payload_tokens=max_payload_tokens,
        )
        return {
            "query": query,
            "graph_path": str(graph_file),
            "embedding_profile": embedding_profile["active_profile"],
            "hits": hit_payloads,
            "flat_fallback": flat_fallback_payload,
            "subgraph": {
                "nodes": packed["nodes"],
                "edges": packed["edges"],
                "node_count": len(packed["nodes"]),
                "edge_count": len(packed["edges"]),
                "expanded_node_count": len(expanded),
                "expanded_edge_count": len(subgraph.edges),
                "truncated": packed["truncated"],
                "limits": {
                    "max_subgraph_nodes": max_subgraph_nodes,
                    "max_subgraph_edges": max_subgraph_edges,
                    "max_payload_tokens": max_payload_tokens,
                },
                "budget": {
                    "estimated_tokens": packed["estimated_tokens"],
                    "max_payload_tokens": max_payload_tokens,
                    "skipped_nodes": packed["skipped_nodes"],
                    "skipped_edges": packed["skipped_edges"],
                },
            },
        }

    def _maybe_flat_fallback(
        self,
        query: str,
        hits: list[RetrievalHit],
        *,
        root_path: Path | None,
        enabled: bool,
        threshold: float,
        top_k: int,
    ) -> dict[str, Any]:
        """Fuse flat vector chunk RAG when graph retrieval is weak.

        Graph retrieval stays primary. We only read+embed raw file chunks when
        the graph returns no hits or its best score is below ``threshold``, so
        strong-graph queries pay no extra cost.
        """
        top_score = float(hits[0].score) if hits else 0.0
        base = {"triggered": False, "top_graph_score": round(top_score, 4), "chunks": []}
        if not enabled:
            return {**base, "reason": "disabled"}
        if root_path is None:
            return {**base, "reason": "no_root"}
        if hits and top_score >= threshold:
            return {**base, "reason": "graph_sufficient"}
        flat = FlatVectorChunkRetriever.from_root(root_path, encoder=self.encoder)
        flat_hits = flat.search(query, top_k=top_k)
        chunks = [
            {
                "rank": rank,
                "chunk_id": hit.chunk.id,
                "score": round(float(hit.score), 4),
                "preview": hit.chunk.text[:DEFAULT_FLAT_CHUNK_PREVIEW_CHARS],
            }
            for rank, hit in enumerate(flat_hits, start=1)
            if hit.score > 0
        ]
        return {
            "triggered": True,
            "reason": "no_graph_hits" if not hits else "low_graph_score",
            "threshold": threshold,
            "top_graph_score": round(top_score, 4),
            "chunks": chunks,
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
            "storage_profile": _storage_profile(graph_file, graph_dir),
            "embedding_profile": self._status_embedding_profile(graph_file),
            "query_defaults": {
                "top_k": 5,
                "hops": 1,
                "max_subgraph_nodes": DEFAULT_MAX_SUBGRAPH_NODES,
                "max_subgraph_edges": DEFAULT_MAX_SUBGRAPH_EDGES,
                "max_payload_tokens": DEFAULT_MAX_PAYLOAD_TOKENS,
            },
            "manifest": manifest,
            "links": self.links(root=root_path, action="status"),
        }

    def links(
        self,
        *,
        root: str | Path,
        action: str = "status",
        target_root: str | Path | None = None,
    ) -> dict[str, Any]:
        root_path = Path(root).resolve()
        if action in {"status", "list"}:
            result = link_status(root_path)
            if action == "list":
                result["registry"] = read_registry()
            return result
        if action == "add":
            if target_root is None:
                raise ValueError("target_root is required for links add")
            add_link(root_path, target_root)
            return link_status(root_path)
        if action in {"remove", "delete"}:
            if target_root is None:
                raise ValueError("target_root is required for links remove")
            remove_link(root_path, target_root)
            return link_status(root_path)
        raise ValueError(f"unsupported links action: {action}")

    def code_quality(
        self,
        *,
        root: str | Path,
        paths: list[str | Path] | None = None,
        max_file_bytes: int = 512_000,
        max_issues: int = 100,
    ) -> dict[str, Any]:
        return evaluate_code_quality(
            root,
            paths=paths,
            max_file_bytes=max_file_bytes,
            max_issues=max_issues,
        )

    def graph_audit(
        self,
        *,
        root: str | Path,
        graph_path: str | Path | None = None,
        max_items: int = 50,
    ) -> dict[str, Any]:
        root_path = Path(root).resolve()
        graph_file = _graph_path(root_path, graph_path)
        if not graph_file.exists():
            return {
                "root": str(root_path),
                "graph_path": str(graph_file),
                "graph_exists": False,
                "issues": [{"category": "missing_graph", "message": "Graph file does not exist. Run adaptive_kg_index first."}],
                "llm_review_prompt": "Run adaptive_kg_index before auditing this repository graph.",
            }
        graph = self._load_graph(graph_file)
        issues = _graph_audit_issues(graph, max_items=max_items)
        return {
            "root": str(root_path),
            "graph_path": str(graph_file),
            "graph_exists": True,
            "nodes": len(graph.nodes),
            "edges": len(graph.edges),
            "issues_count": len(issues),
            "issues": issues[:max_items],
            "truncated_issues": max(0, len(issues) - max_items),
            "llm_review_prompt": _graph_audit_prompt(issues[:max_items]),
        }

    def _status_embedding_profile(self, graph_path: Path) -> dict[str, Any] | None:
        if not graph_path.exists():
            return None
        graph = self._load_graph(graph_path)
        return graph.metadata.get(EMBEDDING_PROFILE_META)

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
                        allow_embedding_provider_switch=bool(payload.get("allow_embedding_provider_switch", False)),
                        reset_graph=bool(payload.get("reset_graph", False)),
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
                        max_subgraph_nodes=int(payload.get("max_subgraph_nodes", DEFAULT_MAX_SUBGRAPH_NODES)),
                        max_subgraph_edges=int(payload.get("max_subgraph_edges", DEFAULT_MAX_SUBGRAPH_EDGES)),
                        max_payload_tokens=int(payload.get("max_payload_tokens", DEFAULT_MAX_PAYLOAD_TOKENS)),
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
                elif parsed.path == "/v1/links":
                    result = service.links(
                        root=payload["root"],
                        action=payload.get("action", "status"),
                        target_root=payload.get("target_root"),
                    )
                elif parsed.path == "/v1/quality":
                    result = service.code_quality(
                        root=payload["root"],
                        paths=payload.get("paths"),
                        max_file_bytes=int(payload.get("max_file_bytes", 512_000)),
                        max_issues=int(payload.get("max_issues", 100)),
                    )
                elif parsed.path == "/v1/graph_audit":
                    result = service.graph_audit(
                        root=payload["root"],
                        graph_path=payload.get("graph_path"),
                        max_items=int(payload.get("max_items", 50)),
                    )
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


def _validate_embedding_profile(
    graph: InMemoryKG,
    active_profile: dict[str, Any],
    *,
    allow_provider_switch: bool,
) -> dict[str, Any]:
    stored = graph.metadata.get(EMBEDDING_PROFILE_META)
    if not stored:
        return {
            "status": "initialized",
            "active_profile": active_profile,
            "stored_profile": None,
        }
    if _profile_identity(stored) == _profile_identity(active_profile):
        return {
            "status": "match",
            "active_profile": active_profile,
            "stored_profile": stored,
        }
    if _profiles_are_provider_switch_compatible(stored, active_profile):
        if allow_provider_switch:
            return {
                "status": "provider_switch_confirmed",
                "active_profile": active_profile,
                "stored_profile": stored,
            }
        raise ValueError(
            "Embedding provider or base URL changed for the same model. "
            "Confirm provider switch before reusing this graph, or rebuild the embedding profile."
        )
    raise ValueError(
        "Embedding model profile changed. Rebuild the graph or use a separate embedding profile. "
        f"stored={_profile_identity(stored)} active={_profile_identity(active_profile)}"
    )


def _profile_identity(profile: dict[str, Any]) -> dict[str, Any]:
    return {
        key: profile.get(key)
        for key in ("provider", "base_url", "model", "dimensions", "dim", "binary", "task_type")
        if profile.get(key) is not None
    }


def _profiles_are_provider_switch_compatible(stored: dict[str, Any], active: dict[str, Any]) -> bool:
    comparable_keys = ("model", "dimensions", "dim", "binary", "task_type")
    if any(stored.get(key) != active.get(key) for key in comparable_keys):
        return False
    return stored.get("provider") != active.get("provider") or stored.get("base_url") != active.get("base_url")


def _select_subgraph_node_ids(
    graph: InMemoryKG,
    seed_ids: list[str],
    expanded: set[str],
    *,
    max_nodes: int,
) -> list[str]:
    if max_nodes <= 0:
        return []
    retained: list[str] = []
    retained_set: set[str] = set()

    def add(node_id: str) -> bool:
        if node_id in retained_set or node_id not in expanded or node_id not in graph.nodes:
            return len(retained) >= max_nodes
        retained.append(node_id)
        retained_set.add(node_id)
        return len(retained) >= max_nodes

    for node_id in seed_ids:
        if add(node_id):
            return retained

    # Prefer immediate graph context around matched nodes before unrelated nodes
    # from a wider multi-hop expansion.
    for seed_id in seed_ids:
        for edge in graph.edges.values():
            if edge.valid_to is not None:
                continue
            if edge.src == seed_id and add(edge.dst):
                return retained
            if edge.dst == seed_id and add(edge.src):
                return retained

    for node_id in sorted(expanded, key=lambda value: _node_sort_key(graph, value)):
        if add(node_id):
            return retained
    return retained


def _node_sort_key(graph: InMemoryKG, node_id: str) -> tuple[str, str, str]:
    node = graph.nodes.get(node_id)
    if node is None:
        return ("", "", node_id)
    return (
        str(node.metadata.get("path") or ""),
        str(node.metadata.get("start") or ""),
        node.name,
    )


def _pack_query_payload(
    graph: InMemoryKG,
    *,
    hit_payloads: list[dict[str, Any]],
    nodes: list[KGNode],
    edges: list[KGEdge],
    expanded_node_count: int,
    max_nodes: int,
    max_edges: int,
    max_payload_tokens: int,
) -> dict[str, Any]:
    token_budget = max(1, max_payload_tokens)
    base_tokens = _estimated_json_tokens({"hits": hit_payloads, "subgraph": {"nodes": [], "edges": []}})
    remaining = max(0, token_budget - base_tokens)

    packed_nodes: list[dict[str, Any]] = []
    packed_node_ids: set[str] = set()
    skipped_nodes = 0
    for node in nodes:
        if max_nodes >= 0 and len(packed_nodes) >= max_nodes:
            skipped_nodes += 1
            continue
        payload = _node_payload(node)
        cost = _estimated_json_tokens(payload)
        if packed_nodes and cost > remaining:
            skipped_nodes += 1
            continue
        packed_nodes.append(payload)
        packed_node_ids.add(node.id)
        remaining = max(0, remaining - cost)

    packed_edges: list[dict[str, Any]] = []
    skipped_edges = 0
    for edge in edges:
        if edge.src not in packed_node_ids or edge.dst not in packed_node_ids:
            skipped_edges += 1
            continue
        if max_edges >= 0 and len(packed_edges) >= max_edges:
            skipped_edges += 1
            continue
        payload = _edge_payload(graph, edge)
        cost = _estimated_json_tokens(payload)
        if packed_edges and cost > remaining:
            skipped_edges += 1
            continue
        packed_edges.append(payload)
        remaining = max(0, remaining - cost)

    estimated_tokens = _estimated_json_tokens({
        "hits": hit_payloads,
        "subgraph": {"nodes": packed_nodes, "edges": packed_edges},
    })
    return {
        "nodes": packed_nodes,
        "edges": packed_edges,
        "estimated_tokens": estimated_tokens,
        "skipped_nodes": skipped_nodes,
        "skipped_edges": skipped_edges,
        "truncated": skipped_nodes > 0 or skipped_edges > 0 or len(packed_nodes) < expanded_node_count,
    }


def _fit_hit_payloads_to_budget(hit_payloads: list[dict[str, Any]], *, max_payload_tokens: int) -> list[dict[str, Any]]:
    hit_budget = max(1, max_payload_tokens // 3)
    if _estimated_json_tokens({"hits": hit_payloads}) <= hit_budget:
        return hit_payloads
    compact = [_compact_hit_payload(payload, description_chars=320, keep_metadata=True) for payload in hit_payloads]
    if _estimated_json_tokens({"hits": compact}) <= hit_budget:
        return compact
    return [_compact_hit_payload(payload, description_chars=120, keep_metadata=False) for payload in hit_payloads]


def _compact_hit_payload(payload: dict[str, Any], *, description_chars: int, keep_metadata: bool) -> dict[str, Any]:
    compact = dict(payload)
    compact["description"] = _trim_text(str(compact.get("description") or ""), description_chars)
    if not keep_metadata:
        compact["metadata"] = {}
    return compact


def _estimated_json_tokens(payload: object) -> int:
    return max(1, round(len(json.dumps(payload, ensure_ascii=False, separators=(",", ":"))) / 4))


def _storage_profile(graph_path: Path, export_dir: Path) -> dict[str, Any]:
    graph_bytes = graph_path.stat().st_size if graph_path.exists() else 0
    export_bytes = _agent_export_size_bytes(export_dir) if export_dir.exists() else 0
    export_tokens = _estimated_tokens_from_bytes(export_bytes)
    return {
        "graph_pickle_bytes": graph_bytes,
        "graph_pickle_mib": graph_bytes / (1024 * 1024),
        "agent_export_bytes": export_bytes,
        "agent_export_mib": export_bytes / (1024 * 1024),
        "agent_export_est_tokens": export_tokens,
        "context_window_est_tokens": DEFAULT_CONTEXT_WINDOW_TOKENS,
        "context_window_percent": (export_tokens / DEFAULT_CONTEXT_WINDOW_TOKENS * 100)
        if DEFAULT_CONTEXT_WINDOW_TOKENS else 0,
    }


def _agent_export_size_bytes(root: Path) -> int:
    total = 0
    for path in root.rglob("*"):
        if path.is_file() and path.suffix.lower() in {".json", ".jsonl", ".md", ".txt"}:
            total += path.stat().st_size
    return total


def _estimated_tokens_from_bytes(byte_count: int) -> int:
    return max(1, round(byte_count / 4)) if byte_count else 0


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
        "description": _trim_text(node.description, DEFAULT_PAYLOAD_DESCRIPTION_CHARS),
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


def _graph_audit_issues(graph: InMemoryKG, *, max_items: int) -> list[dict[str, Any]]:
    incoming: dict[str, list[KGEdge]] = {}
    outgoing: dict[str, list[KGEdge]] = {}
    for edge in graph.edges.values():
        outgoing.setdefault(edge.src, []).append(edge)
        incoming.setdefault(edge.dst, []).append(edge)

    issues: list[dict[str, Any]] = []
    for node in sorted(graph.nodes.values(), key=lambda item: (item.type, item.name))[: max_items * 20]:
        in_edges = incoming.get(node.id, [])
        out_edges = outgoing.get(node.id, [])
        payload = {
            "node": node.name,
            "type": node.type,
            "path": node.metadata.get("path"),
            "line": node.metadata.get("start"),
            "external_id": node.metadata.get("external_id"),
        }
        if node.type == "ParseError":
            issues.append({
                "category": "parse_error",
                "severity": "high",
                "message": "A source file could not be parsed, so symbol/edge extraction may be incomplete.",
                **payload,
            })
        if node.type in {"Class", "Function", "Method", "Variable"}:
            if not any(edge.type == "DEFINES" for edge in in_edges):
                issues.append({
                    "category": "missing_defines_edge",
                    "severity": "medium",
                    "message": "Symbol node has no incoming DEFINES edge from a file or parent symbol.",
                    **payload,
                })
            if not node.metadata.get("path") or node.metadata.get("start") is None:
                issues.append({
                    "category": "missing_source_location",
                    "severity": "medium",
                    "message": "Symbol node is missing a concrete source path or line for verification.",
                    **payload,
                })
        if node.type == "File" and not any(edge.type == "CONTAINS" for edge in in_edges):
            issues.append({
                "category": "file_not_attached_to_repo",
                "severity": "medium",
                "message": "File node has no incoming CONTAINS edge from the repository node.",
                **payload,
            })
        if node.type not in {"Repository", "Module", "Type"} and not in_edges and not out_edges:
            issues.append({
                "category": "isolated_node",
                "severity": "low",
                "message": "Node has no incident edges and may be unreachable during graph expansion.",
                **payload,
            })
    issues.sort(key=lambda item: ({"high": 0, "medium": 1, "low": 2}.get(item["severity"], 3), item["category"], item.get("path") or ""))
    return issues


def _graph_audit_prompt(issues: list[dict[str, Any]]) -> str:
    if not issues:
        return (
            "Adaptive KG graph audit found no obvious structural issues. For high-stakes answers, "
            "still verify the top retrieved source snippets before making changes."
        )
    lines = [
        "Review these Adaptive KG graph audit candidates before trusting broad repo conclusions.",
        "Use adaptive_kg_query and targeted source reads to verify whether each item is a real graph defect.",
        "If a graph fact is missing or stale, queue it with adaptive_kg_propose_update instead of editing generated files.",
    ]
    for issue in issues[:12]:
        loc = f"{issue.get('path') or '?'}:{issue.get('line') or '?'}"
        lines.append(f"- {issue['severity']} {issue['category']} {issue.get('type')} {issue.get('node')} at {loc}: {issue['message']}")
    return "\n".join(lines)


def _public_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    return {
        key: _trim_metadata_value(value)
        for key, value in metadata.items()
        if not str(key).startswith("_")
    }


def _trim_metadata_value(value: Any) -> Any:
    if isinstance(value, str):
        return _trim_text(value, DEFAULT_PAYLOAD_METADATA_CHARS)
    if isinstance(value, list):
        return [_trim_metadata_value(item) for item in value[:20]]
    if isinstance(value, tuple):
        return [_trim_metadata_value(item) for item in value[:20]]
    if isinstance(value, dict):
        return {
            str(key): _trim_metadata_value(item)
            for key, item in list(value.items())[:20]
            if not str(key).startswith("_")
        }
    return value


def _trim_text(text: str, max_chars: int) -> str:
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    return text[:max_chars].rstrip() + "\n...[truncated]"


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
