from __future__ import annotations

import json
from pathlib import Path

from scripts.mcp_kg_server import AdaptiveKGMCPServer


def test_mcp_server_exposes_tools_and_queries_repo(tmp_path: Path) -> None:
    (tmp_path / "search.py").write_text(
        '''
def graph_search(query):
    return query.lower()
'''.strip()
        + "\n",
        encoding="utf-8",
    )
    server = AdaptiveKGMCPServer(default_root=tmp_path)

    init = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init is not None
    assert init["result"]["capabilities"]["tools"] == {}
    assert "Adaptive KG" in init["result"]["instructions"]

    tools = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert tools is not None
    names = {tool["name"] for tool in tools["result"]["tools"]}
    assert "adaptive_kg_index" in names
    assert "adaptive_kg_query" in names
    assert "adaptive_kg_propose_update" in names
    assert "adaptive_kg_status" in names
    assert "adaptive_kg_pending_updates" in names

    indexed = server.handle({
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "adaptive_kg_index", "arguments": {}},
    })
    indexed_payload = _tool_payload(indexed)
    assert indexed_payload["stats"]["graph_nodes"] >= 2

    queried = server.handle({
        "jsonrpc": "2.0",
        "id": 4,
        "method": "tools/call",
        "params": {
            "name": "adaptive_kg_query",
            "arguments": {"query": "where is graph search", "top_k": 3},
        },
    })
    query_payload = _tool_payload(queried)
    assert any(hit["name"] == "graph_search" for hit in query_payload["hits"])

    proposed = server.handle({
        "jsonrpc": "2.0",
        "id": 5,
        "method": "tools/call",
        "params": {
            "name": "adaptive_kg_propose_update",
            "arguments": {"update": {"op": "upsert_node", "evidence": "search.py:1"}},
        },
    })
    assert _tool_payload(proposed)["queued"] is True

    status = server.handle({
        "jsonrpc": "2.0",
        "id": 6,
        "method": "tools/call",
        "params": {"name": "adaptive_kg_status", "arguments": {}},
    })
    assert _tool_payload(status)["pending_updates"] == 1

    pending = server.handle({
        "jsonrpc": "2.0",
        "id": 7,
        "method": "tools/call",
        "params": {"name": "adaptive_kg_pending_updates", "arguments": {}},
    })
    assert _tool_payload(pending)["count"] == 1


def _tool_payload(response) -> dict:
    assert response is not None
    assert response["result"]["isError"] is False
    text = response["result"]["content"][0]["text"]
    return json.loads(text)
