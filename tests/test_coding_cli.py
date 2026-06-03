from __future__ import annotations

import json
from pathlib import Path

from adaptive_kg.coding.cli import main


def test_coding_cli_indexes_queries_and_summarizes(tmp_path: Path, capsys) -> None:
    (tmp_path / "search.py").write_text(
        "def graph_search(query):\n    return query.lower()\n",
        encoding="utf-8",
    )

    assert main(["index", str(tmp_path), "--json"]) == 0
    indexed = json.loads(capsys.readouterr().out)
    assert indexed["stats"]["graph_nodes"] >= 2

    assert main(["query", str(tmp_path), "where is graph search", "--json"]) == 0
    queried = json.loads(capsys.readouterr().out)
    assert any(hit["name"] == "graph_search" for hit in queried["hits"])

    assert main(["summary", str(tmp_path), "--json"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["nodes"] >= 2

    assert main(["status", str(tmp_path), "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["graph_exists"] is True
    assert status["agent_export_exists"] is True

    assert main(["pending-updates", str(tmp_path), "--json"]) == 0
    pending = json.loads(capsys.readouterr().out)
    assert pending["count"] == 0
