"""Local repository link registry for cross-repo KG discovery."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any


REGISTRY_ENV = "ADAPTIVE_KG_REPO_REGISTRY"
DEFAULT_GRAPH_DIR = ".adaptive_kg"
DEFAULT_GRAPH_NAME = "graph.pkl"
LINKS_FILE_NAME = "linked_repos.json"


def registry_path() -> Path:
    configured = os.environ.get(REGISTRY_ENV)
    if configured:
        return Path(configured).expanduser().resolve()
    return Path.home() / ".adaptive_kg" / "repo_registry.jsonl"


def graph_path_for(root: str | Path) -> Path:
    return Path(root).resolve() / DEFAULT_GRAPH_DIR / DEFAULT_GRAPH_NAME


def manifest_path_for(root: str | Path) -> Path:
    return Path(root).resolve() / DEFAULT_GRAPH_DIR / "manifest.json"


def links_path_for(root: str | Path) -> Path:
    return Path(root).resolve() / DEFAULT_GRAPH_DIR / LINKS_FILE_NAME


def register_indexed_repo(root: str | Path, *, graph_path: str | Path | None = None) -> dict[str, Any]:
    root_path = Path(root).resolve()
    graph_file = Path(graph_path).resolve() if graph_path is not None else graph_path_for(root_path)
    record = {
        "root": str(root_path),
        "name": root_path.name,
        "graph_path": str(graph_file),
        "manifest_path": str(graph_file.parent / "manifest.json"),
        "last_indexed_at": time.time(),
    }
    records = [item for item in read_registry() if item.get("root") != record["root"]]
    records.append(record)
    try:
        _write_jsonl(registry_path(), sorted(records, key=lambda item: item.get("name", "")))
    except OSError as exc:
        record["registry_error"] = f"{type(exc).__name__}: {exc}"
    return record


def read_registry() -> list[dict[str, Any]]:
    path = registry_path()
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    seen_roots: set[str] = set()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines:
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        root = _normalized_root(record.get("root"))
        if not root or root in seen_roots:
            continue
        seen_roots.add(root)
        records.append({
            "root": root,
            "name": str(record.get("name") or Path(root).name),
            "graph_path": str(Path(record.get("graph_path") or graph_path_for(root)).expanduser().resolve()),
            "manifest_path": str(Path(record.get("manifest_path") or manifest_path_for(root)).expanduser().resolve()),
            "last_indexed_at": record.get("last_indexed_at"),
        })
    return records


def linked_roots(root: str | Path) -> list[str]:
    path = links_path_for(root)
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    roots = payload.get("linked_roots", [])
    if not isinstance(roots, list):
        return []
    normalized: list[str] = []
    seen: set[str] = set()
    for item in roots:
        candidate = _normalized_root(item)
        if candidate and candidate not in seen:
            seen.add(candidate)
            normalized.append(candidate)
    return normalized


def write_linked_roots(root: str | Path, roots: list[str]) -> dict[str, Any]:
    root_path = Path(root).resolve()
    current_root = str(root_path)
    normalized: list[str] = []
    seen: set[str] = set()
    for item in roots:
        candidate = _normalized_root(item)
        if candidate and candidate != current_root and candidate not in seen:
            seen.add(candidate)
            normalized.append(candidate)
    path = links_path_for(root_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "root": current_root,
        "updated_at": time.time(),
        "linked_roots": normalized,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def add_link(root: str | Path, target_root: str | Path) -> dict[str, Any]:
    roots = linked_roots(root)
    target = str(Path(target_root).resolve())
    if target == str(Path(root).resolve()):
        raise ValueError("cannot link a repository to itself")
    if target not in roots:
        roots.append(target)
    payload = write_linked_roots(root, roots)
    return {"linked": True, "target_root": target, "links": payload}


def remove_link(root: str | Path, target_root: str | Path) -> dict[str, Any]:
    target = str(Path(target_root).resolve())
    roots = [item for item in linked_roots(root) if item != target]
    payload = write_linked_roots(root, roots)
    return {"removed": True, "target_root": target, "links": payload}


def link_status(root: str | Path) -> dict[str, Any]:
    root_path = Path(root).resolve()
    linked = set(linked_roots(root_path))
    records_by_root = {record["root"]: record for record in read_registry()}
    all_roots = sorted(set(records_by_root) | linked)
    candidates = [_candidate_status(item, records_by_root.get(item), item in linked) for item in all_roots if item != str(root_path)]
    return {
        "root": str(root_path),
        "links_path": str(links_path_for(root_path)),
        "registry_path": str(registry_path()),
        "linked_roots": sorted(linked),
        "candidates": candidates,
        "linked": [item for item in candidates if item["linked"]],
        "available": [item for item in candidates if not item["linked"] and item["state"] == "ready"],
        "missing": [item for item in candidates if item["state"] != "ready"],
    }


def _candidate_status(root: str, record: dict[str, Any] | None, linked: bool) -> dict[str, Any]:
    graph_file = Path(record["graph_path"]).expanduser().resolve() if record else graph_path_for(root)
    manifest_file = Path(record["manifest_path"]).expanduser().resolve() if record else manifest_path_for(root)
    graph_exists = graph_file.exists()
    manifest_exists = manifest_file.exists()
    if graph_exists and manifest_exists:
        state = "ready"
    elif graph_exists or manifest_exists:
        state = "missing_export" if graph_exists else "missing_graph"
    else:
        state = "missing_graph"
    return {
        "root": root,
        "name": record.get("name") if record else Path(root).name,
        "linked": linked,
        "state": state,
        "graph_path": str(graph_file),
        "manifest_path": str(manifest_file),
        "graph_exists": graph_exists,
        "manifest_exists": manifest_exists,
        "last_indexed_at": record.get("last_indexed_at") if record else None,
    }


def _normalized_root(value: Any) -> str | None:
    if not value:
        return None
    try:
        return str(Path(str(value)).expanduser().resolve())
    except OSError:
        return None


def _write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n" for record in records),
        encoding="utf-8",
    )
