from __future__ import annotations

import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from adaptive_kg.api import KGService, make_handler


def test_kg_service_indexes_queries_deletes_and_queues_updates(tmp_path: Path) -> None:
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


def test_http_api_query_roundtrip(tmp_path: Path) -> None:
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


def _post_json(url: str, payload: dict) -> dict:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))
