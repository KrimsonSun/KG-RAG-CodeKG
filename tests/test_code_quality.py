from __future__ import annotations

import json
from pathlib import Path

from adaptive_kg.code_quality import evaluate_code_quality, quality_label
from adaptive_kg.coding.cli import main
from scripts.mcp_kg_server import AdaptiveKGMCPServer


def test_quality_label_boundaries() -> None:
    assert quality_label(80) == "Great"
    assert quality_label(70) == "Good"
    assert quality_label(60) == "Fair"
    assert quality_label(59) == "Shit"


def test_code_quality_scores_good_and_bad_python(tmp_path: Path) -> None:
    (tmp_path / "good.py").write_text(
        """
def normalize(values):
    normalized = []
    for index, value in enumerate(values):
        if value is None:
            continue
        normalized.append((index, str(value).strip().lower()))
    return normalized
""".strip()
        + "\n",
        encoding="utf-8",
    )
    (tmp_path / "bad.py").write_text(
        """
import subprocess

API_TOKEN = "real-looking-token-value"

def risky(values, cache=[]):
    result = []
    for i in range(len(values)):
        if values[i] in ["alpha", "beta", "gamma", "delta", "epsilon"]:
            result.append(eval(values[i]))
    subprocess.run("echo hi", shell=True)
    return result
""".strip()
        + "\n",
        encoding="utf-8",
    )

    good = evaluate_code_quality(tmp_path, paths=["good.py"])
    assert good["score"] >= 80
    assert good["label"] == "Great"
    assert good["issues_count"] == 0

    bad = evaluate_code_quality(tmp_path, paths=["bad.py"])
    assert bad["score"] < 60
    assert bad["label"] == "Shit"
    categories = {issue["category"] for issue in bad["issues"]}
    assert {"data_structure", "loop", "security"}.issubset(categories)


def test_code_quality_reports_syntax_errors(tmp_path: Path) -> None:
    (tmp_path / "broken.py").write_text("def nope(:\n    pass\n", encoding="utf-8")

    result = evaluate_code_quality(tmp_path)

    assert result["label"] == "Shit"
    assert result["issues"][0]["category"] == "syntax"
    assert result["issues"][0]["severity"] == "critical"


def test_coding_cli_quality_command(tmp_path: Path, capsys) -> None:
    (tmp_path / "sample.py").write_text("def ok():\n    return 1\n", encoding="utf-8")

    assert main(["quality", str(tmp_path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)

    assert payload["files_evaluated"] == 1
    assert payload["label"] == "Great"


def test_mcp_server_exposes_code_quality_tool(tmp_path: Path) -> None:
    (tmp_path / "sample.py").write_text("def ok():\n    return 1\n", encoding="utf-8")
    server = AdaptiveKGMCPServer(default_root=tmp_path)

    tools = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert tools is not None
    names = {tool["name"] for tool in tools["result"]["tools"]}
    assert "adaptive_kg_code_quality" in names

    response = server.handle({
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "adaptive_kg_code_quality", "arguments": {}},
    })
    assert response is not None
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["label"] == "Great"


def test_coding_cli_graph_audit_command(tmp_path: Path, capsys) -> None:
    (tmp_path / "sample.py").write_text("def ok():\n    return 1\n", encoding="utf-8")

    assert main(["index", str(tmp_path), "--json"]) == 0
    capsys.readouterr()
    assert main(["graph-audit", str(tmp_path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)

    assert payload["graph_exists"] is True
    assert "llm_review_prompt" in payload


def test_mcp_server_exposes_graph_audit_tool(tmp_path: Path) -> None:
    (tmp_path / "sample.py").write_text("def ok():\n    return 1\n", encoding="utf-8")
    server = AdaptiveKGMCPServer(default_root=tmp_path)

    tools = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert tools is not None
    names = {tool["name"] for tool in tools["result"]["tools"]}
    assert "adaptive_kg_graph_audit" in names

    server.handle({
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "adaptive_kg_index", "arguments": {}},
    })
    response = server.handle({
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "adaptive_kg_graph_audit", "arguments": {}},
    })
    assert response is not None
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["graph_exists"] is True
    assert "llm_review_prompt" in payload
