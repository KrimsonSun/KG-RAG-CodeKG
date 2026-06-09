from __future__ import annotations

import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from adaptive_kg.api import KGService, make_handler


def test_kg_service_indexes_queries_deletes_and_queues_updates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADAPTIVE_KG_REPO_REGISTRY", str(tmp_path / "registry.jsonl"))
    (tmp_path / "app.py").write_text(
        '''
def useful_search(query):
    return query.lower()
'''.strip()
        + "\n",
        encoding="utf-8",
    )
    service = KGService()

    indexed = service.index_workspace(tmp_path)
    assert indexed["stats"]["graph_nodes"] >= 2
    assert indexed["registry_record"]["root"] == str(tmp_path.resolve())
    assert (tmp_path / ".adaptive_kg" / "graph.pkl").exists()
    assert (tmp_path / ".adaptive_kg" / "nodes.jsonl").exists()

    result = service.query("where is useful search", root=tmp_path)
    assert any(hit["name"] == "useful_search" for hit in result["hits"])
    limited = service.query(
        "where is useful search",
        root=tmp_path,
        max_subgraph_nodes=1,
        max_subgraph_edges=0,
    )
    assert limited["subgraph"]["node_count"] <= 1
    assert limited["subgraph"]["edge_count"] == 0
    assert limited["subgraph"]["expanded_node_count"] >= limited["subgraph"]["node_count"]
    assert limited["subgraph"]["truncated"] is True
    assert limited["subgraph"]["limits"]["max_subgraph_nodes"] == 1
    assert limited["subgraph"]["limits"]["max_subgraph_edges"] == 0
    assert limited["subgraph"]["limits"]["max_payload_tokens"] == 12000

    deleted = service.delete_path("app.py", root=tmp_path)
    assert deleted["removed_nodes"] >= 1
    after = service.query("where is useful search", root=tmp_path, ensure_indexed=False)
    assert not any(hit["path"] == "app.py" for hit in after["hits"])

    queued = service.propose_update(
        {"op": "upsert_node", "external_id": "manual:test", "evidence": "manual"},
        root=tmp_path,
    )
    assert queued["queued"] is True
    assert "manual:test" in (tmp_path / ".adaptive_kg" / "pending_updates.jsonl").read_text(encoding="utf-8")

    pending = service.pending_updates(root=tmp_path)
    assert pending["count"] == 1
    assert pending["updates"][0]["external_id"] == "manual:test"

    status = service.status(root=tmp_path)
    assert status["graph_exists"] is True
    assert status["agent_export_exists"] is True
    assert status["pending_updates"] == 1
    assert status["summary"]["nodes"] >= 1
    assert status["links"]["root"] == str(tmp_path.resolve())


def test_kg_service_links_indexed_repositories(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADAPTIVE_KG_REPO_REGISTRY", str(tmp_path / "registry.jsonl"))
    repo_a = tmp_path / "repo_a"
    repo_b = tmp_path / "repo_b"
    repo_c = tmp_path / "repo_c"
    repo_a.mkdir()
    repo_b.mkdir()
    repo_c.mkdir()
    (repo_a / "app.py").write_text("def app():\n    return True\n", encoding="utf-8")
    (repo_b / "client.py").write_text("def client():\n    return True\n", encoding="utf-8")
    service = KGService()

    service.index_workspace(repo_a)
    service.index_workspace(repo_b)
    linked = service.links(root=repo_a, action="add", target_root=repo_b)

    assert any(item["root"] == str(repo_b.resolve()) and item["linked"] for item in linked["linked"])
    config = json.loads((repo_a / ".adaptive_kg" / "linked_repos.json").read_text(encoding="utf-8"))
    assert config["linked_roots"] == [str(repo_b.resolve())]

    # A stale link can exist without a registered, ready graph and should be reported without auto-indexing.
    missing = service.links(root=repo_a, action="add", target_root=repo_c)
    missing_item = next(item for item in missing["missing"] if item["root"] == str(repo_c.resolve()))
    assert missing_item["state"] == "missing_graph"
    assert not (repo_c / ".adaptive_kg" / "graph.pkl").exists()

    removed = service.links(root=repo_a, action="remove", target_root=repo_b)
    assert all(item["root"] != str(repo_b.resolve()) for item in removed["linked"])
    assert (repo_b / ".adaptive_kg" / "graph.pkl").exists()


def test_http_api_query_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADAPTIVE_KG_REPO_REGISTRY", str(tmp_path / "registry.jsonl"))
    (tmp_path / "worker.py").write_text(
        '''
class JobWorker:
    def run_job(self):
        return "done"
'''.strip()
        + "\n",
        encoding="utf-8",
    )

    try:
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(KGService()))
    except PermissionError:
        pytest.skip("sandbox does not allow binding a local HTTP test socket")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        indexed = _post_json(base + "/v1/index", {"root": str(tmp_path)})
        assert indexed["stats"]["graph_nodes"] >= 2
        result = _post_json(base + "/v1/query", {"root": str(tmp_path), "query": "run job", "top_k": 3})
        assert any(hit["name"] == "JobWorker.run_job" for hit in result["hits"])
        _post_json(base + "/v1/propose_update", {
            "root": str(tmp_path),
            "update": {"op": "upsert_edge", "evidence": "worker.py:2"},
        })
        pending = _post_json(base + "/v1/pending_updates", {"root": str(tmp_path)})
        assert pending["count"] == 1
        status = _post_json(base + "/v1/status", {"root": str(tmp_path)})
        assert status["pending_updates"] == 1
        links = _post_json(base + "/v1/links", {"root": str(tmp_path), "action": "list"})
        assert links["root"] == str(tmp_path.resolve())
        assert "registry" in links
    finally:
        server.shutdown()
        thread.join(timeout=2)


def test_kg_service_reset_graph_rebuilds_from_scratch(tmp_path: Path) -> None:
    old = tmp_path / "old.py"
    old.write_text("def old_symbol():\n    return True\n", encoding="utf-8")
    service = KGService()
    service.index_workspace(tmp_path)

    old.unlink()
    (tmp_path / "new.py").write_text("def new_symbol():\n    return True\n", encoding="utf-8")
    rebuilt = service.index_workspace(tmp_path, incremental=False, reset_graph=True)

    assert rebuilt["reset_graph"] is True
    graph = service.summary(root=tmp_path)
    assert graph["nodes"] >= 2
    result = service.query("old symbol", root=tmp_path, ensure_indexed=False)
    assert not any(hit["path"] == "old.py" for hit in result["hits"])


def test_query_payload_truncates_long_file_descriptions(tmp_path: Path) -> None:
    long_json = '{"configuration": "' + ("x" * 20_000) + '"}\n'
    (tmp_path / "schema.json").write_text(long_json, encoding="utf-8")
    service = KGService()
    service.index_workspace(tmp_path)

    result = service.query("configuration schema", root=tmp_path)

    schema_payloads = [
        payload
        for payload in result["hits"] + result["subgraph"]["nodes"]
        if payload["path"] == "schema.json"
    ]
    assert schema_payloads
    assert all(len(payload["description"]) < 2_000 for payload in schema_payloads)
    assert any("...[truncated]" in payload["description"] for payload in schema_payloads)


def test_query_payload_budget_packs_context_by_estimated_tokens(tmp_path: Path) -> None:
    for index in range(12):
        (tmp_path / f"config_{index}.json").write_text(
            '{"configuration": "' + ("x" * 5_000) + '"}\n',
            encoding="utf-8",
        )
    service = KGService()
    service.index_workspace(tmp_path)

    result = service.query("configuration", root=tmp_path, top_k=8, max_payload_tokens=2500)

    budget = result["subgraph"]["budget"]
    assert result["subgraph"]["truncated"] is True
    assert result["subgraph"]["node_count"] < result["subgraph"]["expanded_node_count"]
    assert budget["estimated_tokens"] <= 3000
    assert budget["skipped_nodes"] > 0
    assert result["subgraph"]["limits"]["max_payload_tokens"] == 2500


def _write_tiny_repo(root: Path) -> None:
    (root / "app.py").write_text(
        "def useful_search(query):\n    return query.lower()\n",
        encoding="utf-8",
    )


def test_query_flat_fallback_fires_when_graph_is_weak(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADAPTIVE_KG_REPO_REGISTRY", str(tmp_path / "registry.jsonl"))
    _write_tiny_repo(tmp_path)
    service = KGService()
    service.index_workspace(tmp_path)

    # Force zero graph hits via an impossible node-type filter -> fallback must fire.
    result = service.query("useful search", root=tmp_path, node_types={"NoSuchType"})
    assert result["hits"] == []
    fallback = result["flat_fallback"]
    assert fallback["triggered"] is True
    assert fallback["reason"] == "no_graph_hits"
    assert fallback["chunks"]
    assert any("useful_search" in chunk["preview"] for chunk in fallback["chunks"])


def test_query_flat_fallback_skipped_when_graph_is_strong(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADAPTIVE_KG_REPO_REGISTRY", str(tmp_path / "registry.jsonl"))
    _write_tiny_repo(tmp_path)
    service = KGService()
    service.index_workspace(tmp_path)

    result = service.query("useful_search", root=tmp_path)
    assert any(hit["name"] == "useful_search" for hit in result["hits"])
    fallback = result["flat_fallback"]
    assert fallback["triggered"] is False
    assert fallback["reason"] == "graph_sufficient"
    assert fallback["chunks"] == []


def test_query_flat_fallback_can_be_disabled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADAPTIVE_KG_REPO_REGISTRY", str(tmp_path / "registry.jsonl"))
    _write_tiny_repo(tmp_path)
    service = KGService()
    service.index_workspace(tmp_path)

    result = service.query(
        "useful search", root=tmp_path, node_types={"NoSuchType"}, flat_fallback=False
    )
    assert result["hits"] == []
    assert result["flat_fallback"]["triggered"] is False
    assert result["flat_fallback"]["reason"] == "disabled"


def _post_json(url: str, payload: dict) -> dict:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))
