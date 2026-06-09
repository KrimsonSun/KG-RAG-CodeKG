from __future__ import annotations

import json
from pathlib import Path

from adaptive_kg.coding.cli import main


def test_coding_cli_indexes_queries_and_summarizes(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("ADAPTIVE_KG_REPO_REGISTRY", str(tmp_path / "registry.jsonl"))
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


def test_coding_cli_links_repositories(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("ADAPTIVE_KG_REPO_REGISTRY", str(tmp_path / "registry.jsonl"))
    repo_a = tmp_path / "repo_a"
    repo_b = tmp_path / "repo_b"
    repo_a.mkdir()
    repo_b.mkdir()
    (repo_a / "a.py").write_text("def a():\n    return True\n", encoding="utf-8")
    (repo_b / "b.py").write_text("def b():\n    return True\n", encoding="utf-8")

    assert main(["index", str(repo_a), "--json"]) == 0
    capsys.readouterr()
    assert main(["index", str(repo_b), "--json"]) == 0
    capsys.readouterr()

    assert main(["links", "add", str(repo_a), str(repo_b), "--json"]) == 0
    linked = json.loads(capsys.readouterr().out)
    assert any(item["root"] == str(repo_b.resolve()) for item in linked["linked"])

    assert main(["links", "list", str(repo_a), "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert "registry" in listed
    assert any(item["root"] == str(repo_b.resolve()) and item["linked"] for item in listed["candidates"])

    assert main(["links", "remove", str(repo_a), str(repo_b), "--json"]) == 0
    removed = json.loads(capsys.readouterr().out)
    assert all(item["root"] != str(repo_b.resolve()) for item in removed["linked"])
    assert (repo_b / ".adaptive_kg" / "graph.pkl").exists()


def test_coding_cli_rebuild_discards_old_graph_nodes(tmp_path: Path, capsys) -> None:
    target = tmp_path / "old.py"
    target.write_text("def old_symbol():\n    return True\n", encoding="utf-8")

    assert main(["index", str(tmp_path), "--json"]) == 0
    capsys.readouterr()
    target.unlink()
    (tmp_path / "new.py").write_text("def new_symbol():\n    return True\n", encoding="utf-8")

    assert main(["index", str(tmp_path), "--json", "--rebuild", "--no-incremental"]) == 0
    rebuilt = json.loads(capsys.readouterr().out)
    assert rebuilt["reset_graph"] is True

    assert main(["query", str(tmp_path), "old symbol", "--json", "--no-ensure-indexed"]) == 0
    queried = json.loads(capsys.readouterr().out)
    assert not any(hit["path"] == "old.py" for hit in queried["hits"])
