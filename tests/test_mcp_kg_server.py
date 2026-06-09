from __future__ import annotations

import io
import json
from pathlib import Path

from scripts.mcp_kg_server import AdaptiveKGMCPServer, serve_stdio


def test_mcp_server_exposes_tools_and_queries_repo(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ADAPTIVE_KG_REPO_REGISTRY", str(tmp_path / "registry.jsonl"))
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
    assert "adaptive_kg_list_linked_repos" in names
    assert "adaptive_kg_link_repo" in names
    assert "adaptive_kg_unlink_repo" in names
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


def test_stdio_serves_newline_delimited_framing(tmp_path, monkeypatch) -> None:
    # Claude Code's MCP stdio client uses newline-delimited JSON (no headers).
    monkeypatch.setenv("ADAPTIVE_KG_REPO_REGISTRY", str(tmp_path / "registry.jsonl"))
    request = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    out = io.BytesIO()
    serve_stdio(
        default_root=tmp_path,
        input_stream=io.BytesIO((request + "\n").encode("utf-8")),
        output_stream=out,
    )
    raw = out.getvalue()
    assert not raw.startswith(b"Content-Length")
    lines = [line for line in raw.split(b"\n") if line.strip()]
    message = json.loads(lines[0])
    assert message["id"] == 1
    assert "Adaptive KG" in message["result"]["instructions"]


def test_stdio_still_supports_content_length_framing(tmp_path, monkeypatch) -> None:
    # Older LSP-style hosts send Content-Length headers; replies must match.
    monkeypatch.setenv("ADAPTIVE_KG_REPO_REGISTRY", str(tmp_path / "registry.jsonl"))
    body = json.dumps({"jsonrpc": "2.0", "id": 9, "method": "initialize", "params": {}}).encode("utf-8")
    framed = b"Content-Length: " + str(len(body)).encode("ascii") + b"\r\n\r\n" + body
    out = io.BytesIO()
    serve_stdio(
        default_root=tmp_path,
        input_stream=io.BytesIO(framed),
        output_stream=out,
    )
    raw = out.getvalue()
    assert raw.startswith(b"Content-Length:")
    _, _, payload = raw.partition(b"\r\n\r\n")
    message = json.loads(payload)
    assert message["id"] == 9


def _tool_payload(response) -> dict:
    assert response is not None
    assert response["result"]["isError"] is False
    text = response["result"]["content"][0]["text"]
    return json.loads(text)
