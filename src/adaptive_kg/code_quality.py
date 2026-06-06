"""Static code-quality scoring for local repositories."""

from __future__ import annotations

import ast
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .code_graph import DEFAULT_IGNORE_DIRS


QUALITY_EXTENSIONS = {".py"}
DEFAULT_MAX_FILE_BYTES = 512_000
DEFAULT_MAX_ISSUES = 100
QUALITY_CATEGORIES = ("syntax", "data_structure", "loop", "nesting", "security")

_SECRET_NAME_RE = re.compile(r"(password|passwd|secret|token|api[_-]?key|private[_-]?key)", re.IGNORECASE)
_PLACEHOLDER_SECRET_VALUES = {"", "changeme", "change_me", "example", "placeholder", "todo", "none", "null"}
_NON_SECRET_NAME_SUFFIXES = ("_header", "_headers", "_prefix", "_suffix", "_meta", "_metadata")


@dataclass(frozen=True)
class CodeQualityIssue:
    category: str
    severity: str
    penalty: int
    path: str
    line: int
    message: str
    suggestion: str


def evaluate_code_quality(
    root: str | Path,
    *,
    paths: list[str | Path] | None = None,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_issues: int = DEFAULT_MAX_ISSUES,
) -> dict[str, Any]:
    """Evaluate local Python code quality with deterministic static checks."""

    root_path = Path(root).resolve()
    candidate_paths = _resolve_candidate_paths(root_path, paths)
    files: list[Path] = []
    skipped: list[dict[str, str]] = []
    for path in candidate_paths:
        if path.suffix not in QUALITY_EXTENSIONS:
            skipped.append({"path": _display_path(root_path, path), "reason": "unsupported_extension"})
            continue
        if path.stat().st_size > max_file_bytes:
            skipped.append({"path": _display_path(root_path, path), "reason": "file_too_large"})
            continue
        files.append(path)

    file_results: list[dict[str, Any]] = []
    all_issues: list[CodeQualityIssue] = []
    for path in files:
        result = _evaluate_python_file(root_path, path)
        file_results.append(result)
        all_issues.extend(result["issues"])

    score = _overall_score(file_results)
    category_scores = _category_scores(file_results)
    sorted_issues = sorted(all_issues, key=lambda issue: (-issue.penalty, issue.path, issue.line, issue.message))
    return {
        "root": str(root_path),
        "score": score,
        "label": quality_label(score),
        "files_evaluated": len(files),
        "files_skipped": len(skipped),
        "issues_count": len(all_issues),
        "category_scores": category_scores,
        "rubric": {
            "syntax": "Python parse errors and invalid source structure.",
            "data_structure": "Mutable defaults, inefficient membership containers, and heavy literals in loops.",
            "loop": "Redundant iteration patterns such as range(len(...)) and excessive loop depth.",
            "nesting": "Deep conditionals and high local control-flow complexity.",
            "security": "Dangerous dynamic execution, shell usage, unsafe loaders, and hardcoded secrets.",
        },
        "issues": [asdict(issue) for issue in sorted_issues[:max_issues]],
        "truncated_issues": max(0, len(sorted_issues) - max_issues),
        "files": [
            {
                "path": item["path"],
                "score": item["score"],
                "label": quality_label(item["score"]),
                "issues_count": len(item["issues"]),
                "category_scores": item["category_scores"],
            }
            for item in file_results
        ],
        "skipped": skipped[:max_issues],
        "truncated_skipped": max(0, len(skipped) - max_issues),
    }


def quality_label(score: int) -> str:
    if score >= 80:
        return "Great"
    if score >= 70:
        return "Good"
    if score >= 60:
        return "Fair"
    return "Poor"


def _evaluate_python_file(root: Path, path: Path) -> dict[str, Any]:
    rel = _display_path(root, path)
    text = _read_text(path)
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        line = int(exc.lineno or 1)
        issue = CodeQualityIssue(
            category="syntax",
            severity="critical",
            penalty=70,
            path=rel,
            line=line,
            message=f"Python syntax error: {exc.msg}",
            suggestion="Fix the parse error before deeper quality checks can run.",
        )
        return _file_payload(rel, [issue])

    issues: list[CodeQualityIssue] = []
    visitor = _QualityVisitor(rel)
    visitor.visit(tree)
    issues.extend(visitor.issues)
    return _file_payload(rel, issues)


def _file_payload(path: str, issues: list[CodeQualityIssue]) -> dict[str, Any]:
    penalties = _penalties_by_category(issues)
    score = max(0, 100 - sum(issue.penalty for issue in issues))
    return {
        "path": path,
        "score": score,
        "issues": issues,
        "category_scores": {
            category: max(0, 100 - penalties.get(category, 0))
            for category in QUALITY_CATEGORIES
        },
    }


class _QualityVisitor(ast.NodeVisitor):
    def __init__(self, path: str) -> None:
        self.path = path
        self.issues: list[CodeQualityIssue] = []
        self._loop_depth = 0
        self._if_depth = 0
        self._function_stack: list[_FunctionComplexity] = []

    def visit_FunctionDef(self, node: ast.FunctionDef) -> Any:
        self._check_mutable_defaults(node)
        self._visit_function_body(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> Any:
        self._check_mutable_defaults(node)
        self._visit_function_body(node)

    def visit_For(self, node: ast.For) -> Any:
        self._record_complexity(1)
        self._check_range_len_loop(node)
        self._check_loop_literal_work(node)
        self._visit_loop(node)

    def visit_AsyncFor(self, node: ast.AsyncFor) -> Any:
        self._record_complexity(1)
        self._check_loop_literal_work(node)
        self._visit_loop(node)

    def visit_While(self, node: ast.While) -> Any:
        self._record_complexity(1)
        self._check_loop_literal_work(node)
        self._visit_loop(node)

    def visit_If(self, node: ast.If) -> Any:
        bool_ops = sum(1 for item in ast.walk(node.test) if isinstance(item, ast.BoolOp))
        self._record_complexity(1 + bool_ops)
        self._if_depth += 1
        if self._if_depth == 4:
            self._add(
                "nesting",
                "medium",
                8,
                node,
                "Nested conditional depth exceeds 3 levels.",
                "Flatten guard clauses or split the logic into smaller functions.",
            )
        elif self._if_depth > 4:
            self._add(
                "nesting",
                "low",
                3,
                node,
                "Additional nested conditional layer increases local complexity.",
                "Move one branch into a named helper or return early.",
            )
        self.generic_visit(node)
        self._if_depth -= 1

    def visit_Compare(self, node: ast.Compare) -> Any:
        for operator, comparator in zip(node.ops, node.comparators):
            if isinstance(operator, (ast.In, ast.NotIn)) and _large_sequence_literal(comparator):
                self._add(
                    "data_structure",
                    "low",
                    4,
                    node,
                    "Membership test uses a large list or tuple literal.",
                    "Use a set or frozenset for repeated membership checks.",
                )
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> Any:
        name = _call_name(node.func)
        if name in {"eval", "exec"}:
            self._add(
                "security",
                "critical",
                25,
                node,
                f"Dangerous dynamic execution via {name}().",
                "Replace dynamic execution with explicit parsing or dispatch.",
            )
        elif name in {"os.system", "commands.getoutput", "commands.getstatusoutput"}:
            self._add(
                "security",
                "high",
                16,
                node,
                f"Shell command execution via {name}().",
                "Use subprocess with an argument list and validate inputs.",
            )
        elif name in {"subprocess.run", "subprocess.call", "subprocess.Popen", "subprocess.check_output"}:
            if _keyword_is_true(node, "shell"):
                self._add(
                    "security",
                    "high",
                    18,
                    node,
                    "subprocess call enables shell=True.",
                    "Pass arguments as a list and keep shell=False unless there is a documented need.",
                )
        elif name in {"pickle.load", "pickle.loads", "dill.load", "dill.loads"}:
            self._add(
                "security",
                "high",
                16,
                node,
                f"Unsafe deserialization via {name}().",
                "Avoid loading untrusted serialized objects; prefer JSON or a validated schema.",
            )
        elif name in {"yaml.load", "ruamel.yaml.load"} and not _has_loader_keyword(node):
            self._add(
                "security",
                "high",
                14,
                node,
                "YAML load is missing an explicit safe loader.",
                "Use safe_load or pass SafeLoader explicitly.",
            )
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> Any:
        self._check_hardcoded_secret(node.targets, node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> Any:
        self._check_hardcoded_secret([node.target], node.value)
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> Any:
        self._record_complexity(1)
        if node.type is None or _node_name(node.type) in {"Exception", "BaseException"}:
            self._add(
                "nesting",
                "low",
                4,
                node,
                "Broad exception handler can hide unrelated failures.",
                "Catch the narrow exception type expected by this block.",
            )
        self.generic_visit(node)

    def _visit_function_body(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        complexity = _FunctionComplexity(name=node.name, line=node.lineno)
        self._function_stack.append(complexity)
        self.generic_visit(node)
        finished = self._function_stack.pop()
        if finished.score > 14:
            self._add(
                "nesting",
                "medium",
                min(16, 5 + finished.score - 14),
                node,
                f"Function control-flow complexity is high ({finished.score}).",
                "Split independent branches or loops into smaller named helpers.",
            )

    def _visit_loop(self, node: ast.For | ast.AsyncFor | ast.While) -> None:
        self._loop_depth += 1
        if self._loop_depth == 3:
            self._add(
                "loop",
                "medium",
                8,
                node,
                "Loop nesting exceeds 2 levels.",
                "Consider pre-indexing data, extracting a helper, or using clearer iteration stages.",
            )
        elif self._loop_depth > 3:
            self._add(
                "loop",
                "low",
                3,
                node,
                "Additional nested loop layer raises runtime and readability risk.",
                "Flatten the loop or document why the nested traversal is necessary.",
            )
        self.generic_visit(node)
        self._loop_depth -= 1

    def _check_mutable_defaults(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        defaults = list(node.args.defaults) + [default for default in node.args.kw_defaults if default is not None]
        for default in defaults:
            if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                self._add(
                    "data_structure",
                    "high",
                    12,
                    default,
                    f"Function {node.name} uses a mutable default argument.",
                    "Default to None and create the list/dict/set inside the function.",
                )

    def _check_range_len_loop(self, node: ast.For) -> None:
        if not _is_range_len_call(node.iter):
            return
        self._add(
            "loop",
            "low",
            5,
            node,
            "Loop iterates with range(len(...)).",
            "Use direct iteration or enumerate() when the index is also needed.",
        )

    def _check_loop_literal_work(self, node: ast.For | ast.AsyncFor | ast.While) -> None:
        for child in ast.walk(node):
            if child is node:
                continue
            if isinstance(child, (ast.List, ast.Tuple, ast.Set, ast.Dict)) and _literal_size(child) >= 8:
                self._add(
                    "data_structure",
                    "low",
                    4,
                    child,
                    "Large literal is rebuilt inside a loop.",
                    "Hoist the constant outside the loop or store it as a module-level set/tuple.",
                )
                return

    def _check_hardcoded_secret(self, targets: list[ast.expr], value: ast.AST | None) -> None:
        if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
            return
        secret_value = value.value.strip()
        if not _looks_like_secret_value(secret_value):
            return
        for target in targets:
            for name in _target_names(target):
                if _SECRET_NAME_RE.search(name) and not _looks_like_config_name(name):
                    self._add(
                        "security",
                        "high",
                        14,
                        value,
                        f"Potential hardcoded secret assigned to {name}.",
                        "Load secrets from environment variables or a local ignored config file.",
                    )
                    return

    def _record_complexity(self, amount: int) -> None:
        if self._function_stack:
            self._function_stack[-1].score += amount

    def _add(
        self,
        category: str,
        severity: str,
        penalty: int,
        node: ast.AST,
        message: str,
        suggestion: str,
    ) -> None:
        self.issues.append(
            CodeQualityIssue(
                category=category,
                severity=severity,
                penalty=penalty,
                path=self.path,
                line=int(getattr(node, "lineno", 1) or 1),
                message=message,
                suggestion=suggestion,
            )
        )


@dataclass
class _FunctionComplexity:
    name: str
    line: int
    score: int = 1


def _resolve_candidate_paths(root: Path, paths: list[str | Path] | None) -> list[Path]:
    if paths:
        resolved: list[Path] = []
        for item in paths:
            path = Path(item)
            if not path.is_absolute():
                path = root / path
            path = path.resolve()
            if path.is_dir():
                resolved.extend(_iter_quality_files(path))
            elif path.exists():
                resolved.append(path)
        return sorted(set(resolved))
    return _iter_quality_files(root)


def _iter_quality_files(root: Path) -> list[Path]:
    paths: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            name for name in dirnames
            if name not in DEFAULT_IGNORE_DIRS and not name.startswith(".codex")
        ]
        base = Path(dirpath)
        for filename in filenames:
            path = base / filename
            if path.suffix in QUALITY_EXTENSIONS:
                paths.append(path)
    return sorted(paths)


def _overall_score(file_results: list[dict[str, Any]]) -> int:
    if not file_results:
        return 0
    return round(sum(int(item["score"]) for item in file_results) / len(file_results))


def _category_scores(file_results: list[dict[str, Any]]) -> dict[str, int]:
    if not file_results:
        return {category: 0 for category in QUALITY_CATEGORIES}
    return {
        category: round(sum(int(item["category_scores"][category]) for item in file_results) / len(file_results))
        for category in QUALITY_CATEGORIES
    }


def _penalties_by_category(issues: list[CodeQualityIssue]) -> dict[str, int]:
    penalties: dict[str, int] = {}
    for issue in issues:
        penalties[issue.category] = penalties.get(issue.category, 0) + issue.penalty
    return penalties


def _display_path(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="utf-8", errors="replace")


def _call_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _call_name(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    return None


def _node_name(node: ast.AST | None) -> str | None:
    if node is None:
        return None
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _node_name(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    return None


def _target_names(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, ast.Attribute):
        return [node.attr]
    if isinstance(node, (ast.Tuple, ast.List)):
        names: list[str] = []
        for item in node.elts:
            names.extend(_target_names(item))
        return names
    return []


def _keyword_is_true(node: ast.Call, name: str) -> bool:
    for keyword in node.keywords:
        if keyword.arg == name and isinstance(keyword.value, ast.Constant):
            return keyword.value.value is True
    return False


def _has_loader_keyword(node: ast.Call) -> bool:
    return any(keyword.arg in {"Loader", "loader"} for keyword in node.keywords)


def _looks_like_config_name(name: str) -> bool:
    return name.lower().endswith(_NON_SECRET_NAME_SUFFIXES)


def _looks_like_secret_value(value: str) -> bool:
    if value.lower() in _PLACEHOLDER_SECRET_VALUES or len(value) < 8:
        return False
    if value.startswith("_") or any(char.isspace() for char in value):
        return False
    return True


def _is_range_len_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call) or _call_name(node.func) != "range" or len(node.args) != 1:
        return False
    inner = node.args[0]
    return isinstance(inner, ast.Call) and _call_name(inner.func) == "len" and len(inner.args) == 1


def _large_sequence_literal(node: ast.AST) -> bool:
    return isinstance(node, (ast.List, ast.Tuple, ast.Set)) and len(node.elts) >= 5


def _literal_size(node: ast.AST) -> int:
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return len(node.elts)
    if isinstance(node, ast.Dict):
        return len(node.keys)
    return 0
