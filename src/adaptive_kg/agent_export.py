"""Agent-readable exports for code KG-RAG graphs.

The pickle graph is useful for Python, but third-party coding agents need
plain files they can inspect and update without linking against this package.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from .graph import InMemoryKG, KGEdge, KGNode
from .ignore_rules import load_ignore_rules


EXPORT_DESCRIPTION_CHARS = 2_000
EXPORT_METADATA_CHARS = 800


def export_agent_graph(graph: InMemoryKG, root: str | Path, out_dir: str | Path) -> dict[str, Any]:
    """Export graph state as JSONL plus Markdown instructions for agents."""

    root_path = Path(root).resolve()
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    nodes_path = out_path / "nodes.jsonl"
    edges_path = out_path / "edges.jsonl"
    updates_path = out_path / "pending_updates.jsonl"

    node_records = [_node_record(node) for node in sorted(graph.nodes.values(), key=lambda item: item.name)]
    edge_records = [_edge_record(graph, edge) for edge in sorted(graph.edges.values(), key=lambda item: item.type)]

    _write_jsonl(nodes_path, node_records)
    _write_jsonl(edges_path, edge_records)
    if not updates_path.exists():
        updates_path.write_text("", encoding="utf-8")
    ignored_artifacts = _ignored_artifacts(root_path)
    ignored_artifacts_path = out_path / "IGNORED_ARTIFACTS.md"
    ignored_artifacts_path.write_text(_ignored_artifacts_md(ignored_artifacts), encoding="utf-8")

    manifest = {
        "schema_version": 1,
        "generated_at": time.time(),
        "root": str(root_path),
        "nodes": len(node_records),
        "edges": len(edge_records),
        "files": {
            "nodes": nodes_path.name,
            "edges": edges_path.name,
            "pending_updates": updates_path.name,
            "agent_protocol": "AGENT_PROTOCOL.md",
            "ignored_artifacts": ignored_artifacts_path.name,
        },
        "ignored_artifacts": ignored_artifacts,
    }
    (out_path / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out_path / "MANIFEST.md").write_text(_manifest_md(manifest), encoding="utf-8")
    (out_path / "AGENT_PROTOCOL.md").write_text(_agent_protocol_md(), encoding="utf-8")
    return manifest


def _node_record(node: KGNode) -> dict[str, Any]:
    return {
        "id": node.id,
        "external_id": node.metadata.get("external_id"),
        "type": node.type,
        "name": node.name,
        "path": node.metadata.get("path"),
        "start": node.metadata.get("start"),
        "end": node.metadata.get("end"),
        "description": _trim_text(node.description, EXPORT_DESCRIPTION_CHARS),
        "importance_score": node.importance_score,
        "memory": {
            "n_obs": node.memory.n_obs,
            "var_ema": node.memory.var_ema,
            "last_emotion": node.memory.last_emotion,
        },
        "metadata": _public_metadata(node.metadata),
    }


def _edge_record(graph: InMemoryKG, edge: KGEdge) -> dict[str, Any]:
    src = graph.nodes.get(edge.src)
    dst = graph.nodes.get(edge.dst)
    return {
        "id": edge.id,
        "src": edge.src,
        "dst": edge.dst,
        "src_external_id": src.metadata.get("external_id") if src else None,
        "dst_external_id": dst.metadata.get("external_id") if dst else None,
        "src_name": src.name if src else None,
        "dst_name": dst.name if dst else None,
        "type": edge.type,
        "confidence": edge.confidence,
        "valid_from": edge.valid_from,
        "valid_to": edge.valid_to,
        "description": _trim_text(edge.description, EXPORT_DESCRIPTION_CHARS),
        "metadata": _public_metadata(edge.metadata),
    }


def _public_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    """Hide internal cache/index fields from agent-readable exports."""

    return {
        key: _trim_metadata_value(value)
        for key, value in metadata.items()
        if not str(key).startswith("_")
    }


def _trim_metadata_value(value: Any) -> Any:
    if isinstance(value, str):
        return _trim_text(value, EXPORT_METADATA_CHARS)
    if isinstance(value, list):
        return [_trim_metadata_value(item) for item in value[:50]]
    if isinstance(value, tuple):
        return [_trim_metadata_value(item) for item in value[:50]]
    if isinstance(value, dict):
        return {
            str(key): _trim_metadata_value(item)
            for key, item in list(value.items())[:50]
            if not str(key).startswith("_")
        }
    return value


def _trim_text(text: str, max_chars: int) -> str:
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    return text[:max_chars].rstrip() + "\n...[truncated]"


def _write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")


def _manifest_md(manifest: dict[str, Any]) -> str:
    return f"""# Adaptive KG Agent Graph

This directory is an agent-readable export of the code knowledge graph.

- Root: `{manifest["root"]}`
- Nodes: `{manifest["nodes"]}`
- Edges: `{manifest["edges"]}`
- Schema version: `{manifest["schema_version"]}`

Read order for coding agents:

1. Open `manifest.json`.
2. Search `nodes.jsonl` by `name`, `path`, `type`, or `external_id`.
3. Follow `edges.jsonl` through `DEFINES`, `IMPORTS`, `CALLS`, and `TYPE_REF`.
4. If you discover a graph update, append a JSON object to
   `pending_updates.jsonl` instead of editing generated files directly.
5. If the user asks about experiment outputs, generated reports, build results,
   or other ignored artifacts, open `IGNORED_ARTIFACTS.md` and inspect those
   paths directly instead of expecting them in the graph.

Generated files are safe to refresh. `pending_updates.jsonl` is intentionally
append-only so human or CI validation can accept/reject proposed memory changes.
"""


def _agent_protocol_md() -> str:
    return """# Agent Protocol

This graph is for third-party coding agents such as Claude Code, Codex, Cursor
Agent, or any local/cloud model.

## What to read

- `nodes.jsonl`: one node per line. Important fields: `external_id`, `type`,
  `name`, `path`, `start`, `end`, `description`, `memory`.
- `edges.jsonl`: one edge per line. Important fields: `src_external_id`,
  `dst_external_id`, `type`, `confidence`.
- `IGNORED_ARTIFACTS.md`: directories/files intentionally excluded from the KG
  such as experiment outputs, generated bundles, reports, caches, or build
  products. Use it when the user asks about results artifacts.

## What not to do

- Do not edit `nodes.jsonl` or `edges.jsonl` directly; they are generated.
- Do not invent graph facts without file/line evidence.
- Do not overwrite history. If a fact changed, propose a new valid interval or
  replacement edge in `pending_updates.jsonl`.

## How to propose updates

Append JSONL records to `pending_updates.jsonl`.

Node update:

```json
{"op":"upsert_node","external_id":"symbol:path.py:Name","type":"Function","name":"Name","path":"path.py","start":10,"end":30,"description":"New description","evidence":"path.py:10-30","confidence":0.9}
```

Edge update:

```json
{"op":"upsert_edge","src_external_id":"symbol:a.py:A","dst_external_id":"symbol:b.py:B","type":"CALLS","evidence":"a.py:42","confidence":0.8}
```

Retire stale edge:

```json
{"op":"retire_edge","src_external_id":"symbol:a.py:A","dst_external_id":"symbol:b.py:B","type":"CALLS","evidence":"commit or file evidence","confidence":0.8}
```

The validating writer should merge only updates with concrete evidence.
"""


def _ignored_artifacts(root: Path, *, max_entries: int = 80) -> list[dict[str, Any]]:
    rules = load_ignore_rules(root)
    artifacts: list[dict[str, Any]] = []
    for dirpath, dirnames, filenames in os.walk(root):
        base = Path(dirpath)
        kept_dirs = []
        for dirname in dirnames:
            path = base / dirname
            if rules.ignores(path, is_dir=True):
                if _is_agent_relevant_artifact(path):
                    artifacts.append(_artifact_summary(root, path, kind="dir"))
            else:
                kept_dirs.append(dirname)
        dirnames[:] = kept_dirs
        for filename in filenames:
            path = base / filename
            if rules.ignores(path, is_dir=False) and _is_agent_relevant_artifact(path):
                artifacts.append(_artifact_summary(root, path, kind="file"))
        if len(artifacts) >= max_entries:
            break
    return artifacts[:max_entries]


def _is_agent_relevant_artifact(path: Path) -> bool:
    parts = set(path.parts)
    hidden_noise = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
    if parts & hidden_noise:
        return False
    artifact_names = {
        ".next",
        ".turbo",
        "artifacts",
        "cache",
        "coverage",
        "data",
        "datasets",
        "dist",
        "logs",
        "out",
        "output",
        "outputs",
        "results",
    }
    return bool(parts & artifact_names) or path.suffix in {".map", ".tsbuildinfo"}


def _artifact_summary(root: Path, path: Path, *, kind: str) -> dict[str, Any]:
    max_files = 5_000
    file_count = 0
    total_bytes = 0
    truncated = False
    if path.is_file():
        file_count = 1
        total_bytes = path.stat().st_size
    else:
        for child in path.rglob("*"):
            if child.is_file():
                file_count += 1
                total_bytes += child.stat().st_size
                if file_count >= max_files:
                    truncated = True
                    break
    return {
        "path": path.relative_to(root).as_posix(),
        "kind": kind,
        "file_count": file_count,
        "bytes": total_bytes,
        "mib": round(total_bytes / (1024 * 1024), 3),
        "truncated": truncated,
    }


def _ignored_artifacts_md(artifacts: list[dict[str, Any]]) -> str:
    lines = [
        "# Ignored Artifacts",
        "",
        "These paths are intentionally excluded from the main Adaptive KG so build",
        "outputs, experiment results, generated bundles, and caches do not pollute",
        "code-structure retrieval.",
        "",
        "If the user asks about result artifacts, reports, eval outputs, generated",
        "files, or build products, inspect these paths directly with file search.",
        "",
    ]
    if not artifacts:
        lines.append("No agent-relevant ignored artifacts were detected.")
        lines.append("")
        return "\n".join(lines)
    lines.extend([
        "| Path | Kind | Files | Size MiB | Truncated |",
        "| --- | --- | ---: | ---: | --- |",
    ])
    for artifact in artifacts:
        lines.append(
            f"| `{artifact['path']}` | {artifact['kind']} | {artifact['file_count']} | "
            f"{artifact['mib']} | {artifact['truncated']} |"
        )
    lines.append("")
    return "\n".join(lines)
