"""Build and update a lightweight KG from a local code repository."""

from __future__ import annotations

import ast
from bisect import bisect_right
import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path

from .encoder import HashingTextEncoder, TextEncoder
from .extractor import EdgeCandidate, NodeCandidate
from .graph import InMemoryKG
from .ignore_rules import DEFAULT_IGNORE_DIRS, load_ignore_rules
from .writer import GraphWriter


DEFAULT_EXTENSIONS = {
    ".py",
    ".md",
    ".txt",
    ".toml",
    ".yaml",
    ".yml",
    ".json",
    ".js",
    ".jsx",
    ".cjs",
    ".mjs",
    ".ts",
    ".tsx",
    ".java",
    ".c",
    ".h",
    ".cpp",
    ".cc",
    ".cxx",
    ".hpp",
    ".hh",
    ".hxx",
}
FILE_DESCRIPTION_PREVIEW_CHARS = 4_000


@dataclass
class IndexStats:
    nodes_seen: int
    edges_seen: int
    graph_nodes: int
    graph_edges: int
    changed_files: int = 0
    unchanged_files: int = 0
    deleted_files: int = 0


class CodeGraphIndexer:
    """Extract file and Python symbol candidates, then write them to a KG."""

    def __init__(
        self,
        graph: InMemoryKG | None = None,
        encoder: TextEncoder | None = None,
        *,
        extensions: set[str] | None = None,
        ignore_dirs: set[str] | None = None,
        max_file_bytes: int = 512_000,
    ) -> None:
        self.graph = graph or InMemoryKG()
        self.encoder = encoder or HashingTextEncoder()
        self.extensions = set(extensions or DEFAULT_EXTENSIONS)
        self.ignore_dirs = set(ignore_dirs or DEFAULT_IGNORE_DIRS)
        self.max_file_bytes = max_file_bytes
        self.writer = GraphWriter(self.graph, self.encoder, match_threshold=0.92)

    def index(self, root: str | Path) -> IndexStats:
        root_path = Path(root).resolve()
        indexable_files = self._iter_indexable_files(root_path)
        nodes, edges = self.extract(root_path, all_indexable_files=indexable_files)
        self.writer.write(nodes, edges)
        self._store_manifest(root_path, self._file_hashes(root_path, indexable_files))
        return IndexStats(
            nodes_seen=len(nodes),
            edges_seen=len(edges),
            graph_nodes=len(self.graph.nodes),
            graph_edges=len(self.graph.edges),
            changed_files=len(indexable_files),
        )

    def index_incremental(self, root: str | Path) -> IndexStats:
        """Update the code graph by reparsing only changed files.

        Deleted files are removed from the graph. Modified files keep stable
        nodes for unchanged external ids, while stale symbols/edges from the
        previous version are removed.
        """

        root_path = Path(root).resolve()
        current_files = self._iter_indexable_files(root_path)
        current_hashes = self._file_hashes(root_path, current_files)
        previous_hashes = self._load_manifest(root_path)
        changed_rels = {
            rel for rel, digest in current_hashes.items()
            if previous_hashes.get(rel) != digest
        }
        deleted_rels = set(previous_hashes) - set(current_hashes)

        for rel in sorted(deleted_rels):
            self.graph.remove_nodes_by_path(rel)
            self.graph.remove_edges_by_metadata("source_path", rel)

        nodes: list[NodeCandidate] = []
        edges: list[EdgeCandidate] = []
        changed_files = [root_path / rel for rel in sorted(changed_rels) if (root_path / rel).exists()]
        new_external_ids_by_path: dict[str, set[str]] = {}
        if changed_files:
            file_nodes, file_edges = self.extract(
                root_path,
                file_paths=changed_files,
                include_cross_file_edges=False,
                include_repository=False,
            )
            for node in file_nodes:
                rel = str(node.metadata.get("path", ""))
                if rel and node.external_id:
                    new_external_ids_by_path.setdefault(rel, set()).add(node.external_id)

            for rel in sorted(changed_rels):
                new_external_ids = new_external_ids_by_path.get(rel, set())
                if not new_external_ids:
                    continue
                stale_node_ids = [
                    node.id for node in self.graph.nodes.values()
                    if node.metadata.get("path") == rel
                    and node.metadata.get("external_id") not in new_external_ids
                ]
                self.graph.remove_nodes(stale_node_ids)
                self.graph.remove_edges_by_metadata("source_path", rel)
            nodes.extend(file_nodes)
            edges.extend(file_edges)

        for rel in sorted(changed_rels):
            if rel in new_external_ids_by_path:
                continue
            stale_node_ids = [
                node.id for node in self.graph.nodes.values()
                if node.metadata.get("path") == rel
            ]
            self.graph.remove_nodes(stale_node_ids)
            self.graph.remove_edges_by_metadata("source_path", rel)

        if changed_files or deleted_rels:
            cross_nodes, cross_edges = self.extract(root_path, file_paths=[], all_indexable_files=current_files)
            nodes.extend(cross_nodes)
            edges.extend(cross_edges)

        self.writer.write(nodes, edges)
        self._store_manifest(root_path, current_hashes)
        return IndexStats(
            nodes_seen=len(nodes),
            edges_seen=len(edges),
            graph_nodes=len(self.graph.nodes),
            graph_edges=len(self.graph.edges),
            changed_files=len(changed_rels),
            unchanged_files=len(current_hashes) - len(changed_rels),
            deleted_files=len(deleted_rels),
        )

    def extract(
        self,
        root: Path,
        *,
        file_paths: list[Path] | None = None,
        all_indexable_files: list[Path] | None = None,
        include_cross_file_edges: bool = True,
        include_repository: bool = True,
    ) -> tuple[list[NodeCandidate], list[EdgeCandidate]]:
        nodes: list[NodeCandidate] = []
        if include_repository:
            nodes.append(NodeCandidate(
                type="Repository",
                name=root.name,
                description=f"Code repository {root.name} at {root}",
                external_id="repo:",
                metadata={"path": str(root)},
            ))
        edges: list[EdgeCandidate] = []

        if all_indexable_files is not None:
            indexable_files = sorted(all_indexable_files)
        elif include_cross_file_edges or file_paths is None:
            indexable_files = self._iter_indexable_files(root)
        else:
            indexable_files = sorted(file_paths)
        files_to_extract = indexable_files if file_paths is None else sorted(file_paths)
        for path in files_to_extract:
            if path.stat().st_size > self.max_file_bytes:
                continue
            node_start = len(nodes)
            edge_start = len(edges)
            rel = path.relative_to(root).as_posix()
            text = _read_text(path)
            file_id = f"file:{rel}"
            nodes.append(
                NodeCandidate(
                    type="File",
                    name=rel,
                    description=_file_description(rel, text),
                    external_id=file_id,
                    metadata={"path": rel, "suffix": path.suffix, "content_hash": _sha256_text(text)},
                )
            )
            edges.append(EdgeCandidate("repo:", file_id, "CONTAINS", metadata={"source_path": rel}))
            if path.suffix == ".py":
                py_nodes, py_edges = _python_symbol_candidates(rel, text, file_id)
                nodes.extend(py_nodes)
                edges.extend(py_edges)
                special_nodes, special_edges = _python_special_candidates(rel, text, file_id)
                nodes.extend(special_nodes)
                edges.extend(special_edges)
            elif path.suffix in JS_EXTENSIONS:
                js_nodes, js_edges = _javascript_symbol_candidates(rel, text, file_id)
                nodes.extend(js_nodes)
                edges.extend(js_edges)
            elif path.suffix == ".java":
                java_nodes, java_edges = _java_symbol_candidates(rel, text, file_id)
                nodes.extend(java_nodes)
                edges.extend(java_edges)
            elif path.suffix in C_EXTENSIONS:
                c_nodes, c_edges = _c_symbol_candidates(rel, text, file_id)
                nodes.extend(c_nodes)
                edges.extend(c_edges)

            for node in nodes[node_start:]:
                if node.metadata.get("path") == rel:
                    node.metadata.setdefault("source_path", rel)
            for edge in edges[edge_start:]:
                edge.metadata.setdefault("source_path", rel)

        if not include_cross_file_edges:
            return nodes, edges

        nodes_by_id = {node.external_id for node in nodes if node.external_id}
        nodes_by_id.update(self.graph.external_index)
        py_files = [path for path in indexable_files if path.suffix == ".py"]
        edges.extend(_python_cross_file_edges(root, py_files, nodes_by_id))
        js_files = [path for path in indexable_files if path.suffix in JS_EXTENSIONS]
        edges.extend(_javascript_cross_file_edges(root, js_files, nodes_by_id))
        c_files = [path for path in indexable_files if path.suffix in C_EXTENSIONS]
        edges.extend(_c_cross_file_edges(root, c_files, nodes_by_id))
        for edge in edges:
            if edge.metadata.get("resolver") in {"cross_file", "js_relative", "c_include"}:
                edge.metadata.setdefault("source_path", _edge_source_path(edge.src_external_id))
        return nodes, edges

    def _iter_indexable_files(self, root: Path) -> list[Path]:
        paths: list[Path] = []
        ignore_rules = load_ignore_rules(root, ignore_dirs=self.ignore_dirs)
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [
                name for name in dirnames
                if not ignore_rules.ignores(Path(dirpath) / name, is_dir=True)
            ]
            base = Path(dirpath)
            for filename in filenames:
                path = base / filename
                if ignore_rules.ignores(path, is_dir=False):
                    continue
                if path.suffix in self.extensions:
                    paths.append(path)
        return sorted(paths)

    def _manifest_key(self, root: Path) -> str:
        return f"code_index_manifest:{root}"

    def _load_manifest(self, root: Path) -> dict[str, str]:
        return dict(self.graph.metadata.get(self._manifest_key(root), {}))

    def _store_manifest(self, root: Path, hashes: dict[str, str]) -> None:
        self.graph.metadata[self._manifest_key(root)] = dict(hashes)

    def _file_hashes(self, root: Path, paths: list[Path]) -> dict[str, str]:
        hashes: dict[str, str] = {}
        for path in paths:
            if path.stat().st_size > self.max_file_bytes:
                continue
            rel = path.relative_to(root).as_posix()
            hashes[rel] = _sha256_text(_read_text(path))
        return hashes


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="utf-8", errors="replace")


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def _edge_source_path(external_id: str) -> str | None:
    if external_id.startswith("file:"):
        return external_id[5:]
    if external_id.startswith("symbol:"):
        rest = external_id[len("symbol:"):]
        return rest.rsplit(":", 1)[0] if ":" in rest else None
    if external_id.startswith("special:"):
        rest = external_id[len("special:"):]
        return rest.split(":", 1)[0]
    if external_id.startswith("parse-error:"):
        return external_id[len("parse-error:"):]
    return None


def _file_description(rel: str, text: str) -> str:
    preview = "\n".join(line.rstrip() for line in text.splitlines()[:40])
    if len(preview) > FILE_DESCRIPTION_PREVIEW_CHARS:
        preview = preview[:FILE_DESCRIPTION_PREVIEW_CHARS].rstrip() + "\n...[truncated]"
    return f"File {rel}\n\n{preview}"


def _python_symbol_candidates(
    rel: str,
    text: str,
    file_id: str,
) -> tuple[list[NodeCandidate], list[EdgeCandidate]]:
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return ([
            NodeCandidate(
                type="ParseError",
                name=rel,
                description=f"Python parse error in {rel}: {exc}",
                external_id=f"parse-error:{rel}",
                metadata={"path": rel},
            )
        ], [EdgeCandidate(file_id, f"parse-error:{rel}", "HAS_PARSE_ERROR")])

    lines = text.splitlines()
    nodes: list[NodeCandidate] = []
    edges: list[EdgeCandidate] = []
    symbols: list[tuple[ast.AST, str, str, str, str]] = []
    local_defs: dict[str, str] = {}
    class_methods: dict[str, dict[str, str]] = {}

    def queue_symbol(node: ast.AST, qualname: str, kind: str, parent_id: str) -> str:
        external_id = f"symbol:{rel}:{qualname}"
        symbols.append((node, qualname, kind, parent_id, external_id))
        local_defs[qualname] = external_id
        local_defs.setdefault(qualname.split(".")[-1], external_id)
        if "." in qualname:
            class_name, method_name = qualname.rsplit(".", 1)
            class_methods.setdefault(class_name, {})[method_name] = external_id
        return external_id

    for item in tree.body:
        if isinstance(item, ast.ClassDef):
            class_id = queue_symbol(item, item.name, "Class", file_id)
            for child in item.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    queue_symbol(child, f"{item.name}.{child.name}", "Method", class_id)
        elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            queue_symbol(item, item.name, "Function", file_id)
        elif isinstance(item, (ast.Assign, ast.AnnAssign)):
            for name in _assigned_names(item):
                queue_symbol(item, name, "Variable", file_id)

    for node, qualname, kind, parent_id, external_id in symbols:
        start = getattr(node, "lineno", 1)
        end = getattr(node, "end_lineno", start)
        snippet = "\n".join(lines[max(0, start - 1): min(len(lines), end)])
        doc = ast.get_docstring(node) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else None
        nodes.append(
            NodeCandidate(
                type=kind,
                name=qualname,
                description=(
                    f"Python {kind.lower()} {qualname} in {rel}:{start}-{end}.\n"
                    f"Docstring: {doc or ''}\nSource:\n{snippet}"
                ),
                external_id=external_id,
                metadata={"path": rel, "qualname": qualname, "start": start, "end": end},
            )
        )
        edges.append(EdgeCandidate(parent_id, external_id, "DEFINES"))

    for item in tree.body:
        if isinstance(item, ast.Import):
            for alias in item.names:
                module_id = f"module:{alias.name}"
                nodes.append(NodeCandidate("Module", alias.name, f"Imported Python module {alias.name}", module_id))
                edges.append(EdgeCandidate(file_id, module_id, "IMPORTS"))
        elif isinstance(item, ast.ImportFrom):
            module = "." * item.level + (item.module or "")
            module_name = module.strip(".") or module
            module_id = f"module:{module_name}"
            nodes.append(NodeCandidate("Module", module_name, f"Imported Python module {module}", module_id))
            edges.append(EdgeCandidate(file_id, module_id, "IMPORTS"))

    for node, qualname, _kind, _parent_id, external_id in symbols:
        current_class = qualname.rsplit(".", 1)[0] if "." in qualname else None
        for call in [n for n in ast.walk(node) if isinstance(n, ast.Call)]:
            target = _resolve_call(call.func, local_defs, class_methods.get(current_class or "", {}))
            if target is not None and target != external_id:
                edges.append(EdgeCandidate(external_id, target, "CALLS"))

        for type_name in _annotation_names(node):
            target = local_defs.get(type_name)
            if target is None:
                target = f"type:{type_name}"
                nodes.append(NodeCandidate("Type", type_name, f"Referenced type annotation {type_name}", target))
            edges.append(EdgeCandidate(external_id, target, "TYPE_REF"))

    return nodes, edges


def _python_special_candidates(
    rel: str,
    text: str,
    file_id: str,
) -> tuple[list[NodeCandidate], list[EdgeCandidate]]:
    nodes: list[NodeCandidate] = []
    edges: list[EdgeCandidate] = []

    if rel.endswith("global_settings.py") or "/settings" in rel or rel.endswith("settings.py"):
        node_id = f"special:{rel}:settings"
        nodes.append(NodeCandidate(
            "ConfigFile",
            rel,
            f"Django/settings configuration file {rel}\n{text[:4000]}",
            node_id,
            metadata={"path": rel, "special": "settings"},
        ))
        edges.append(EdgeCandidate(file_id, node_id, "HAS_SPECIAL_ROLE"))

    if "/migrations/" in rel or re.search(r"/\\d{4}_.+\\.py$", "/" + rel):
        migration_name = Path(rel).stem
        node_id = f"special:{rel}:migration"
        nodes.append(NodeCandidate(
            "Migration",
            migration_name,
            f"Database migration {migration_name} in {rel}\n{text[:4000]}",
            node_id,
            metadata={"path": rel, "special": "migration", "migration": migration_name},
        ))
        edges.append(EdgeCandidate(file_id, node_id, "HAS_SPECIAL_ROLE"))

    if "/management/commands/" in rel:
        command_name = Path(rel).stem
        node_id = f"special:{rel}:command:{command_name}"
        nodes.append(NodeCandidate(
            "ManagementCommand",
            command_name,
            f"Django management command {command_name} in {rel}\n{text[:4000]}",
            node_id,
            metadata={"path": rel, "special": "management_command", "command": command_name},
        ))
        edges.append(EdgeCandidate(file_id, node_id, "HAS_SPECIAL_ROLE"))

    if "validator" in rel.lower():
        node_id = f"special:{rel}:validators"
        nodes.append(NodeCandidate(
            "ValidatorFile",
            rel,
            f"Validation-related file {rel}\n{text[:4000]}",
            node_id,
            metadata={"path": rel, "special": "validator"},
        ))
        edges.append(EdgeCandidate(file_id, node_id, "HAS_SPECIAL_ROLE"))

    return nodes, edges


def _python_cross_file_edges(
    root: Path,
    py_files: list[Path],
    known_node_ids: set[str],
) -> list[EdgeCandidate]:
    """Resolve simple cross-file Python imports and calls.

    This intentionally handles the common static cases first:
    ``from package.module import symbol`` and ``import package.module as mod``.
    It is not a full type checker, but it gives the graph enough structure for
    code-memory benchmarks before introducing heavy dependencies.
    """

    parsed: dict[str, ast.Module] = {}
    module_exports: dict[str, dict[str, str]] = {}
    file_symbols: dict[str, dict[str, str]] = {}
    class_methods: dict[str, dict[str, str]] = {}
    field_types: dict[str, dict[str, str]] = {}

    for path in py_files:
        rel = path.relative_to(root).as_posix()
        text = _read_text(path)
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        module = _module_name(rel)
        parsed[rel] = tree
        exports: dict[str, str] = {}
        symbols: dict[str, str] = {}
        for item in tree.body:
            if isinstance(item, ast.ClassDef):
                class_id = f"symbol:{rel}:{item.name}"
                exports[item.name] = class_id
                symbols[item.name] = class_id
                class_methods.setdefault(item.name, {})
                for child in item.body:
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        method_id = f"symbol:{rel}:{item.name}.{child.name}"
                        symbols[f"{item.name}.{child.name}"] = method_id
                        symbols[child.name] = method_id
                        class_methods[item.name][child.name] = method_id
                        if child.name == "__init__":
                            field_types[item.name] = _init_field_types(child)
            elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                function_id = f"symbol:{rel}:{item.name}"
                exports[item.name] = function_id
                symbols[item.name] = function_id
            elif isinstance(item, (ast.Assign, ast.AnnAssign)):
                for name in _assigned_names(item):
                    variable_id = f"symbol:{rel}:{name}"
                    exports[name] = variable_id
                    symbols[name] = variable_id
        module_exports[module] = exports
        file_symbols[rel] = symbols

    edges: list[EdgeCandidate] = []
    for rel, tree in parsed.items():
        local_imports, module_aliases = _import_bindings(tree, module_exports)
        local_defs = file_symbols.get(rel, {})
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            owner = _owner_qualname(tree, node)
            qualname = f"{owner}.{node.name}" if owner else node.name
            src_id = f"symbol:{rel}:{qualname}"
            if src_id not in known_node_ids:
                continue
            owner_fields = field_types.get(owner or "", {})
            for call in [item for item in ast.walk(node) if isinstance(item, ast.Call)]:
                target = _resolve_imported_call(
                    call.func,
                    local_defs,
                    local_imports,
                    module_aliases,
                    module_exports,
                    class_methods,
                    owner_fields,
                )
                if target is not None and target in known_node_ids and target != src_id:
                    edges.append(EdgeCandidate(src_id, target, "CALLS", confidence=0.8, metadata={"resolver": "cross_file"}))
    return edges


def _module_name(rel: str) -> str:
    if rel.endswith("/__init__.py"):
        return rel[:-12].replace("/", ".")
    return rel[:-3].replace("/", ".")


def _import_bindings(
    tree: ast.Module,
    module_exports: dict[str, dict[str, str]],
) -> tuple[dict[str, str], dict[str, str]]:
    local_imports: dict[str, str] = {}
    module_aliases: dict[str, str] = {}
    for item in tree.body:
        if isinstance(item, ast.Import):
            for alias in item.names:
                asname = alias.asname or alias.name.split(".")[0]
                module_aliases[asname] = alias.name
        elif isinstance(item, ast.ImportFrom):
            module = "." * item.level + (item.module or "")
            module = module.strip(".")
            for alias in item.names:
                asname = alias.asname or alias.name
                target = module_exports.get(module, {}).get(alias.name)
                if target is not None:
                    local_imports[asname] = target
                else:
                    nested_module = f"{module}.{alias.name}" if module else alias.name
                    if nested_module in module_exports:
                        module_aliases[asname] = nested_module
    return local_imports, module_aliases


def _owner_qualname(tree: ast.Module, fn: ast.AST) -> str | None:
    for item in tree.body:
        if isinstance(item, ast.ClassDef):
            for child in item.body:
                if child is fn:
                    return item.name
    return None


def _resolve_imported_call(
    func: ast.AST,
    local_defs: dict[str, str],
    local_imports: dict[str, str],
    module_aliases: dict[str, str],
    module_exports: dict[str, dict[str, str]],
    class_methods: dict[str, dict[str, str]] | None = None,
    owner_fields: dict[str, str] | None = None,
) -> str | None:
    class_methods = class_methods or {}
    owner_fields = owner_fields or {}
    if isinstance(func, ast.Name):
        return local_defs.get(func.id) or local_imports.get(func.id)
    if isinstance(func, ast.Attribute):
        field_type = _self_field_type(func.value, owner_fields)
        if field_type is not None:
            target = class_methods.get(field_type, {}).get(func.attr)
            if target is not None:
                return target
        if isinstance(func.value, ast.Name):
            module = module_aliases.get(func.value.id)
            if module is not None:
                return module_exports.get(module, {}).get(func.attr)
        return local_defs.get(func.attr) or local_imports.get(func.attr)
    return None


def _init_field_types(init_fn: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, str]:
    arg_types: dict[str, str] = {}
    for arg in init_fn.args.args:
        if arg.annotation is not None:
            names = _names_in_expr(arg.annotation)
            if names:
                arg_types[arg.arg] = sorted(names)[-1]

    fields: dict[str, str] = {}
    for item in ast.walk(init_fn):
        if not isinstance(item, ast.Assign):
            continue
        if len(item.targets) != 1:
            continue
        target = item.targets[0]
        if (
            isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id == "self"
            and isinstance(item.value, ast.Name)
            and item.value.id in arg_types
        ):
            fields[target.attr] = arg_types[item.value.id]
    return fields


def _self_field_type(expr: ast.AST, owner_fields: dict[str, str]) -> str | None:
    if (
        isinstance(expr, ast.Attribute)
        and isinstance(expr.value, ast.Name)
        and expr.value.id == "self"
    ):
        return owner_fields.get(expr.attr)
    return None


def _resolve_call(
    func: ast.AST,
    local_defs: dict[str, str],
    methods: dict[str, str],
) -> str | None:
    if isinstance(func, ast.Name):
        return local_defs.get(func.id)
    if isinstance(func, ast.Attribute):
        if isinstance(func.value, ast.Name) and func.value.id in {"self", "cls"}:
            return methods.get(func.attr) or local_defs.get(func.attr)
        return local_defs.get(func.attr)
    return None


def _annotation_names(node: ast.AST) -> set[str]:
    names: set[str] = set()
    for item in ast.walk(node):
        annotation = None
        if isinstance(item, ast.arg):
            annotation = item.annotation
        elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            annotation = item.returns
        elif isinstance(item, ast.AnnAssign):
            annotation = item.annotation
        if annotation is not None:
            names.update(_names_in_expr(annotation))
    return names


def _assigned_names(node: ast.Assign | ast.AnnAssign) -> list[str]:
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    names: list[str] = []
    for target in targets:
        if isinstance(target, ast.Name):
            names.append(target.id)
        elif isinstance(target, (ast.Tuple, ast.List)):
            names.extend(item.id for item in target.elts if isinstance(item, ast.Name))
    return names


def _names_in_expr(expr: ast.AST) -> set[str]:
    names: set[str] = set()
    for item in ast.walk(expr):
        if isinstance(item, ast.Name):
            names.add(item.id)
        elif isinstance(item, ast.Attribute):
            names.add(item.attr)
    return names


JS_EXTENSIONS = {".js", ".jsx", ".cjs", ".mjs", ".ts", ".tsx"}

_JS_CLASS_RE = re.compile(r"(?:export\s+)?class\s+([A-Za-z_$][\w$]*)")
_JS_FUNCTION_RE = re.compile(r"(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(")
_JS_CONST_FUNCTION_RE = re.compile(r"(?:export\s+)?const\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\(")
_JS_IMPORT_RE = re.compile(r"\bimport\s+(?:type\s+)?(?:[^'\"\n;]+?\s+from\s+)?['\"]([^'\"]+)['\"]")
_JS_EXPORT_FROM_RE = re.compile(r"\bexport\s+(?:type\s+)?(?:\*|\{[^}]*\})\s+from\s+['\"]([^'\"]+)['\"]")
_JS_REQUIRE_RE = re.compile(r"\brequire\(\s*['\"]([^'\"]+)['\"]\s*\)")


def _javascript_symbol_candidates(
    rel: str,
    text: str,
    file_id: str,
) -> tuple[list[NodeCandidate], list[EdgeCandidate]]:
    nodes: list[NodeCandidate] = []
    edges: list[EdgeCandidate] = []
    local_defs: dict[str, str] = {}
    symbol_offsets: list[tuple[int, str]] = []

    for kind, regex in (
        ("Class", _JS_CLASS_RE),
        ("Function", _JS_FUNCTION_RE),
        ("Function", _JS_CONST_FUNCTION_RE),
    ):
        for match in regex.finditer(text):
            name = match.group(1)
            line = text.count("\n", 0, match.start()) + 1
            external_id = f"symbol:{rel}:{name}"
            local_defs[name] = external_id
            symbol_offsets.append((match.start(), external_id))
            nodes.append(
                NodeCandidate(
                    type=kind,
                    name=name,
                    description=f"JavaScript/TypeScript {kind.lower()} {name} in {rel}:{line}.",
                    external_id=external_id,
                    metadata={"path": rel, "qualname": name, "start": line},
                )
            )
            edges.append(EdgeCandidate(file_id, external_id, "DEFINES"))

    symbol_offsets.sort()
    for match in re.finditer(r"\b([A-Za-z_$][\w$]*)\s*\(", text):
        caller = _nearest_js_symbol(match.start(), symbol_offsets)
        callee = local_defs.get(match.group(1))
        if caller is not None and callee is not None and caller != callee:
            edges.append(EdgeCandidate(caller, callee, "CALLS"))

    for module in _js_module_refs(text):
        if not module.startswith("."):
            module_id = f"module:{module}"
            nodes.append(NodeCandidate("Module", module, f"Imported JS/TS module {module}", module_id))
            edges.append(EdgeCandidate(file_id, module_id, "IMPORTS"))

    return nodes, edges


def _javascript_cross_file_edges(
    root: Path,
    js_files: list[Path],
    known_node_ids: set[str],
) -> list[EdgeCandidate]:
    rels = {path.relative_to(root).as_posix() for path in js_files}
    edges: list[EdgeCandidate] = []
    for path in js_files:
        rel = path.relative_to(root).as_posix()
        src_id = f"file:{rel}"
        if src_id not in known_node_ids:
            continue
        text = _read_text(path)
        for module in _js_module_refs(text):
            target = _resolve_js_relative_module(rel, module, rels)
            if target is not None:
                edges.append(EdgeCandidate(src_id, f"file:{target}", "IMPORTS", confidence=0.85, metadata={"resolver": "js_relative"}))
        for module in _js_export_refs(text):
            target = _resolve_js_relative_module(rel, module, rels)
            if target is not None:
                edges.append(EdgeCandidate(src_id, f"file:{target}", "RE_EXPORTS", confidence=0.8, metadata={"resolver": "js_relative"}))
    return edges


def _js_module_refs(text: str) -> set[str]:
    refs = {match.group(1) for match in _JS_IMPORT_RE.finditer(text)}
    refs.update(match.group(1) for match in _JS_REQUIRE_RE.finditer(text))
    return refs


def _js_export_refs(text: str) -> set[str]:
    return {match.group(1) for match in _JS_EXPORT_FROM_RE.finditer(text)}


def _resolve_js_relative_module(rel: str, module: str, rels: set[str]) -> str | None:
    if not module.startswith("."):
        return None
    base = (Path(rel).parent / module).as_posix()
    candidates = [base, *[base + ext for ext in JS_EXTENSIONS]]
    candidates.extend(f"{base}/index{ext}" for ext in JS_EXTENSIONS)
    for candidate in candidates:
        normalized = Path(candidate).as_posix()
        if normalized in rels:
            return normalized
    return None


def _nearest_js_symbol(offset: int, symbol_offsets: list[tuple[int, str]]) -> str | None:
    """Return the nearest preceding JS/TS symbol without rescanning the file."""

    index = bisect_right(symbol_offsets, (offset, "\uffff")) - 1
    if index < 0:
        return None
    return symbol_offsets[index][1]


_JAVA_TYPE_RE = re.compile(
    r"\b(?:public|protected|private|abstract|final|static|sealed|non-sealed|strictfp\s+)*"
    r"(class|interface|enum|record)\s+([A-Za-z_][\w$]*)"
)
_JAVA_METHOD_LINE_RE = re.compile(
    r"^\s*(?:@\w+(?:\([^)]*\))?\s*)*"
    r"(?:(?:public|protected|private|static|final|abstract|synchronized|native|strictfp|default)\s+)+"
    r"(?:<[^>{};]+>\s*)?"
    r"(?P<return>[A-Za-z_][\w$<>\[\].?,\s]*)\s+"
    r"(?P<name>[A-Za-z_][\w$]*)\s*"
    r"\((?P<params>[^()]*)\)\s*(?:throws\s+[^{;]+)?[;{]?\s*$"
)
_JAVA_CALL_RE = re.compile(r"\b([A-Za-z_][\w$]*)\s*\(")
_JAVA_IGNORE_CALLS = {
    "assert",
    "catch",
    "do",
    "for",
    "if",
    "new",
    "return",
    "switch",
    "synchronized",
    "throw",
    "while",
}


def _java_symbol_candidates(
    rel: str,
    text: str,
    file_id: str,
) -> tuple[list[NodeCandidate], list[EdgeCandidate]]:
    """Conservative Java symbol extraction for large-repo benchmarking.

    This is intentionally regex-based: good enough for package/class/method
    scale measurements and common intra-file call edges, but not a substitute
    for javac, Eclipse JDT, or tree-sitter.
    """

    nodes: list[NodeCandidate] = []
    edges: list[EdgeCandidate] = []
    stripped = _strip_java_comments(text)
    lines = text.splitlines()

    package_match = re.search(r"\bpackage\s+([A-Za-z_][\w.]*);", stripped)
    package_name = package_match.group(1) if package_match else ""
    if package_name:
        package_id = f"module:{package_name}"
        nodes.append(NodeCandidate("Module", package_name, f"Java package {package_name}", package_id))
        edges.append(EdgeCandidate(file_id, package_id, "DECLARES_PACKAGE"))

    for import_match in re.finditer(r"\bimport\s+(?:static\s+)?([A-Za-z_][\w.*]*);", stripped):
        import_name = import_match.group(1)
        import_id = f"module:{import_name}"
        nodes.append(NodeCandidate("Module", import_name, f"Imported Java symbol/package {import_name}", import_id))
        edges.append(EdgeCandidate(file_id, import_id, "IMPORTS"))

    class_spans: list[tuple[str, str, int, int, int, str]] = []
    for match in _JAVA_TYPE_RE.finditer(stripped):
        kind, name = match.group(1), match.group(2)
        brace = stripped.find("{", match.end())
        if brace < 0:
            continue
        end = _matching_brace(stripped, brace)
        if end <= brace:
            continue
        start_line = _line_number(stripped, match.start())
        end_line = _line_number(stripped, end)
        external_id = f"symbol:{rel}:{name}"
        class_spans.append((name, kind, brace + 1, end, start_line, external_id))
        snippet = "\n".join(lines[max(0, start_line - 1): min(len(lines), start_line + 40)])
        nodes.append(
            NodeCandidate(
                type=kind.capitalize() if kind != "enum" else "Enum",
                name=name,
                description=(
                    f"Java {kind} {name} in {rel}:{start_line}-{end_line}.\n"
                    f"Package: {package_name}\nSource preview:\n{snippet}"
                ),
                external_id=external_id,
                metadata={
                    "path": rel,
                    "qualname": name,
                    "start": start_line,
                    "end": end_line,
                    "language": "java",
                    "embedding_text": f"Java {kind} {package_name}.{name} {rel}",
                },
            )
        )
        edges.append(EdgeCandidate(file_id, external_id, "DEFINES"))

    method_by_simple: dict[str, list[str]] = {}
    method_bodies: list[tuple[str, str, int, int]] = []
    line_offsets = _line_offsets(stripped)
    stripped_lines = stripped.splitlines()
    for class_name, _kind, body_start, body_end, _start_line, class_id in class_spans:
        start_line = _line_number(stripped, body_start)
        end_line = _line_number(stripped, body_end)
        for line_no in range(start_line, min(end_line, len(stripped_lines)) + 1):
            line = stripped_lines[line_no - 1]
            match = _JAVA_METHOD_LINE_RE.match(line)
            if match is None:
                continue
            method_name = match.group("name")
            if method_name in _JAVA_IGNORE_CALLS or method_name == class_name:
                continue
            absolute_start = line_offsets[line_no - 1]
            signature_end = absolute_start + len(line)
            method_end = _java_method_end(stripped, signature_end - 1)
            method_end_line = _line_number(stripped, method_end) if method_end > signature_end else line_no
            qualname = f"{class_name}.{method_name}"
            external_id = f"symbol:{rel}:{qualname}"
            snippet = "\n".join(lines[max(0, line_no - 1): min(len(lines), method_end_line)])
            nodes.append(
                NodeCandidate(
                    type="Method",
                    name=qualname,
                    description=(
                        f"Java method {qualname} in {rel}:{line_no}-{method_end_line}.\n"
                        f"Signature return/params: {match.group('return').strip()} ({match.group('params').strip()})\n"
                        f"Source:\n{snippet[:4000]}"
                    ),
                    external_id=external_id,
                    metadata={
                        "path": rel,
                        "qualname": qualname,
                        "start": line_no,
                        "end": method_end_line,
                        "language": "java",
                        "embedding_text": f"Java method {package_name}.{qualname} {rel} {match.group('return').strip()} {match.group('params').strip()}",
                    },
                )
            )
            edges.append(EdgeCandidate(class_id, external_id, "DEFINES"))
            method_by_simple.setdefault(method_name, []).append(external_id)
            method_bodies.append((external_id, method_name, signature_end, method_end))
            for type_name in _java_type_refs(match.group("return"), match.group("params")):
                type_id = f"type:{type_name}"
                nodes.append(
                    NodeCandidate(
                        "Type",
                        type_name,
                        f"Referenced Java type {type_name}",
                        type_id,
                        metadata={"embedding_text": f"Java type {type_name}"},
                    )
                )
                edges.append(EdgeCandidate(external_id, type_id, "TYPE_REF"))

    for caller_id, caller_name, start, end in method_bodies:
        body = stripped[start:end]
        seen: set[str] = set()
        for match in _JAVA_CALL_RE.finditer(body):
            callee_name = match.group(1)
            if callee_name == caller_name or callee_name in _JAVA_IGNORE_CALLS:
                continue
            targets = method_by_simple.get(callee_name, [])
            if len(targets) != 1:
                continue
            target_id = targets[0]
            if target_id != caller_id and target_id not in seen:
                seen.add(target_id)
                edges.append(EdgeCandidate(caller_id, target_id, "CALLS", confidence=0.7, metadata={"resolver": "java_same_file"}))

    return nodes, edges


def _strip_java_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", lambda match: "\n" * match.group(0).count("\n"), text, flags=re.S)
    return re.sub(r"//.*", "", text)


def _line_number(text: str, offset: int) -> int:
    return text.count("\n", 0, max(0, offset)) + 1


def _line_offsets(text: str) -> list[int]:
    offsets = [0]
    for match in re.finditer("\n", text):
        offsets.append(match.end())
    return offsets


def _matching_brace(text: str, open_offset: int) -> int:
    depth = 0
    for offset in range(open_offset, len(text)):
        char = text[offset]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return offset
    return len(text) - 1


def _java_method_end(text: str, signature_end: int) -> int:
    brace = text.find("{", signature_end)
    semi = text.find(";", signature_end)
    if semi >= 0 and (brace < 0 or semi < brace):
        return semi
    if brace < 0:
        return signature_end
    return _matching_brace(text, brace)


def _java_type_refs(return_type: str, params: str) -> set[str]:
    refs: set[str] = set()
    text = f"{return_type} {params}"
    for name in re.findall(r"\b[A-Z][A-Za-z0-9_$]*\b", text):
        if name not in {"String", "Integer", "Long", "Boolean", "Double", "Float", "Short", "Byte", "Void"}:
            refs.add(name)
    return refs


# ---------------------------------------------------------------------------
# C / C++ symbol extraction.
#
# Like the Java extractor above this is intentionally regex-based: good enough
# for function/struct/include/call-scale graphing of large C codebases, but not
# a substitute for clang or tree-sitter. It recognizes function definitions,
# struct/union/enum/typedef declarations, macros, system #include imports, and
# unambiguous intra-file call edges; local "header.h" includes become file->file
# INCLUDES edges in the cross-file pass.
# ---------------------------------------------------------------------------
C_EXTENSIONS = {".c", ".h", ".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx"}

_C_INCLUDE_RE = re.compile(r'^[ \t]*#\s*include\s+([<"])([^>"\n]+)[>"]', re.MULTILINE)
_C_DEFINE_RE = re.compile(r'^[ \t]*#\s*define\s+([A-Za-z_]\w*)', re.MULTILINE)
_C_RECORD_RE = re.compile(r'\b(struct|union|enum)\s+([A-Za-z_]\w*)\s*\{')
_C_TYPEDEF_BRACED_RE = re.compile(
    r'\btypedef\s+(?:struct|union|enum)\b[^{};]*\{[^{}]*\}\s*([A-Za-z_]\w*)\s*;',
    re.S,
)
_C_TYPEDEF_SIMPLE_RE = re.compile(r'\btypedef\s+[^;{}]+?\b([A-Za-z_]\w*)\s*;')
_C_FUNC_RE = re.compile(
    r'(?P<ret>(?:\b[A-Za-z_]\w*\b[\s\*]+){1,6})'
    r'(?P<name>[A-Za-z_]\w*)\s*'
    r'\((?P<params>[^;{}]*)\)\s*'
    r'\{'
)
_C_CALL_RE = re.compile(r'\b([A-Za-z_]\w*)\s*\(')
_C_KEYWORDS = {
    "if", "for", "while", "switch", "return", "sizeof", "do", "else", "case",
    "static", "inline", "extern", "const", "volatile", "register", "struct",
    "union", "enum", "typedef", "goto", "break", "continue", "default", "void",
    "signed", "unsigned", "_Generic", "_Static_assert", "alignof", "defined",
    "__attribute__", "__asm__", "asm",
}


def _strip_c_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)
    return re.sub(r"//.*", "", text)


def _c_symbol_candidates(
    rel: str,
    text: str,
    file_id: str,
) -> tuple[list[NodeCandidate], list[EdgeCandidate]]:
    nodes: list[NodeCandidate] = []
    edges: list[EdgeCandidate] = []
    stripped = _strip_c_comments(text)
    lines = text.splitlines()

    # System includes -> Module IMPORTS. Local ("...") includes become
    # file->file INCLUDES edges in the cross-file pass.
    seen_modules: set[str] = set()
    for match in _C_INCLUDE_RE.finditer(stripped):
        if match.group(1) != "<":
            continue
        name = match.group(2)
        module_id = f"module:{name}"
        if module_id in seen_modules:
            continue
        seen_modules.add(module_id)
        nodes.append(NodeCandidate("Module", name, f"System C/C++ header {name}", module_id))
        edges.append(EdgeCandidate(file_id, module_id, "IMPORTS"))

    # Macros (#define).
    for match in _C_DEFINE_RE.finditer(stripped):
        name = match.group(1)
        line = _line_number(stripped, match.start())
        external_id = f"symbol:{rel}:{name}"
        nodes.append(
            NodeCandidate(
                type="Macro",
                name=name,
                description=f"C/C++ macro {name} in {rel}:{line}.",
                external_id=external_id,
                metadata={"path": rel, "qualname": name, "start": line, "language": "c"},
            )
        )
        edges.append(EdgeCandidate(file_id, external_id, "DEFINES"))

    # struct / union / enum definitions.
    for match in _C_RECORD_RE.finditer(stripped):
        kind, name = match.group(1), match.group(2)
        line = _line_number(stripped, match.start())
        external_id = f"symbol:{rel}:{kind} {name}"
        node_type = {"struct": "Struct", "union": "Union", "enum": "Enum"}[kind]
        nodes.append(
            NodeCandidate(
                type=node_type,
                name=name,
                description=f"C/C++ {kind} {name} in {rel}:{line}.",
                external_id=external_id,
                metadata={"path": rel, "qualname": name, "start": line, "language": "c"},
            )
        )
        edges.append(EdgeCandidate(file_id, external_id, "DEFINES"))

    # typedefs (braced struct/union/enum aliases, then simple aliases).
    seen_typedefs: set[str] = set()
    for regex in (_C_TYPEDEF_BRACED_RE, _C_TYPEDEF_SIMPLE_RE):
        for match in regex.finditer(stripped):
            name = match.group(1)
            if name in seen_typedefs:
                continue
            seen_typedefs.add(name)
            line = _line_number(stripped, match.start())
            external_id = f"symbol:{rel}:typedef {name}"
            nodes.append(
                NodeCandidate(
                    type="Type",
                    name=name,
                    description=f"C/C++ typedef {name} in {rel}:{line}.",
                    external_id=external_id,
                    metadata={"path": rel, "qualname": name, "start": line, "language": "c"},
                )
            )
            edges.append(EdgeCandidate(file_id, external_id, "DEFINES"))

    # Function definitions. Blank preprocessor directives first so function-like
    # macro bodies don't masquerade as definitions.
    code_text = re.sub(r"(?m)^[ \t]*#.*$", "", stripped)
    func_by_name: dict[str, list[str]] = {}
    func_bodies: list[tuple[str, str, int, int]] = []
    seen_funcs: set[str] = set()
    for match in _C_FUNC_RE.finditer(code_text):
        name = match.group("name")
        if name in _C_KEYWORDS:
            continue
        external_id = f"symbol:{rel}:{name}"
        brace = match.end() - 1
        body_end = _matching_brace(code_text, brace)
        start_line = _line_number(code_text, match.start())
        end_line = _line_number(code_text, body_end)
        ret = match.group("ret").strip()
        func_by_name.setdefault(name, []).append(external_id)
        func_bodies.append((external_id, name, brace + 1, body_end))
        if external_id in seen_funcs:
            continue
        seen_funcs.add(external_id)
        snippet = "\n".join(lines[max(0, start_line - 1): min(len(lines), start_line + 40)])
        nodes.append(
            NodeCandidate(
                type="Function",
                name=name,
                description=(
                    f"C/C++ function {name} in {rel}:{start_line}-{end_line}.\n"
                    f"Signature: {ret} {name}({match.group('params').strip()})\n"
                    f"Source:\n{snippet[:FILE_DESCRIPTION_PREVIEW_CHARS]}"
                ),
                external_id=external_id,
                metadata={
                    "path": rel,
                    "qualname": name,
                    "start": start_line,
                    "end": end_line,
                    "language": "c",
                    "embedding_text": f"C function {name} {rel} {ret} {match.group('params').strip()}",
                },
            )
        )
        edges.append(EdgeCandidate(file_id, external_id, "DEFINES"))

    # Intra-file call edges (only when the callee name resolves uniquely).
    for caller_id, caller_name, body_start, body_end in func_bodies:
        body = code_text[body_start:body_end]
        seen_calls: set[str] = set()
        for match in _C_CALL_RE.finditer(body):
            callee_name = match.group(1)
            if callee_name in _C_KEYWORDS or callee_name == caller_name:
                continue
            targets = func_by_name.get(callee_name, [])
            if len(targets) != 1:
                continue
            target_id = targets[0]
            if target_id != caller_id and target_id not in seen_calls:
                seen_calls.add(target_id)
                edges.append(
                    EdgeCandidate(
                        caller_id, target_id, "CALLS",
                        confidence=0.7, metadata={"resolver": "c_same_file"},
                    )
                )

    return nodes, edges


def _c_cross_file_edges(
    root: Path,
    c_files: list[Path],
    known_node_ids: set[str],
) -> list[EdgeCandidate]:
    rels = {path.relative_to(root).as_posix() for path in c_files}
    by_basename: dict[str, list[str]] = {}
    for rel in rels:
        by_basename.setdefault(Path(rel).name, []).append(rel)
    edges: list[EdgeCandidate] = []
    for path in c_files:
        rel = path.relative_to(root).as_posix()
        src_id = f"file:{rel}"
        if src_id not in known_node_ids:
            continue
        stripped = _strip_c_comments(_read_text(path))
        seen: set[str] = set()
        for match in _C_INCLUDE_RE.finditer(stripped):
            if match.group(1) != '"':
                continue
            target = _resolve_c_include(rel, match.group(2), rels, by_basename)
            if target is not None and target != rel and target not in seen:
                seen.add(target)
                edges.append(
                    EdgeCandidate(
                        src_id, f"file:{target}", "INCLUDES",
                        confidence=0.85, metadata={"resolver": "c_include"},
                    )
                )
    return edges


def _resolve_c_include(
    rel: str,
    include: str,
    rels: set[str],
    by_basename: dict[str, list[str]],
) -> str | None:
    direct = Path(os.path.normpath(Path(rel).parent / include)).as_posix()
    if direct in rels:
        return direct
    if include in rels:
        return include
    # Fall back to a unique basename match (common with -I include dirs).
    candidates = by_basename.get(Path(include).name, [])
    if len(candidates) == 1:
        return candidates[0]
    return None
