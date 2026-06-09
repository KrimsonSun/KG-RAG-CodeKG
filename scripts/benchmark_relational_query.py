"""Relational-query benchmark: where a code graph beats flat RAG.

Task: given a target function F, recover F's true *callers* (and 2-hop callers).
This is a structural fact (who-calls-whom), independent of naming quality or
semantics -- exactly what edge traversal does and flat vector RAG cannot.

Ground truth is built INDEPENDENTLY from the adaptive_kg graph: a separate
Python `ast` pass reconstructs the call graph, so we are not testing the graph
against itself. We then compare:

  - graph : traverse incoming CALLS edges in the adaptive_kg graph
  - flat  : FlatVectorChunkRetriever — search the target name, map returned
            chunks to the functions they overlap (the only relational signal a
            chunk retriever can offer)

Usage:
    PYTHONPATH=src python -m scripts.benchmark_relational_query --repo psf/requests \
        --max-targets 40 --top-k 10 --out cache/relational_query.json
    PYTHONPATH=src python -m scripts.benchmark_relational_query --root . --max-targets 40
"""

from __future__ import annotations

import argparse
import ast
import json
import pathlib
import shutil
import subprocess
import tempfile

from adaptive_kg.api import KGService
from adaptive_kg.baselines import FlatVectorChunkRetriever
from adaptive_kg.ignore_rules import load_ignore_rules


# ---------------------------------------------------------------------------
# Independent reference call graph (Python ast) -- the ground truth.
# ---------------------------------------------------------------------------
class _Def:
    __slots__ = ("name", "rel", "start", "end", "calls")

    def __init__(self, name, rel, start, end):
        self.name = name
        self.rel = rel
        self.start = start
        self.end = end
        self.calls: set[str] = set()


def _called_names(node: ast.AST) -> set[str]:
    names: set[str] = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            fn = child.func
            if isinstance(fn, ast.Name):
                names.add(fn.id)
            elif isinstance(fn, ast.Attribute):
                names.add(fn.attr)
    return names


def build_reference(root: pathlib.Path) -> list[_Def]:
    ignore = load_ignore_rules(root)
    defs: list[_Def] = []
    import os

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not ignore.ignores(pathlib.Path(dirpath) / d, is_dir=True)]
        for name in filenames:
            if not name.endswith(".py"):
                continue
            path = pathlib.Path(dirpath) / name
            if ignore.ignores(path, is_dir=False):
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:
                continue
            rel = path.relative_to(root).as_posix()
            for fn in ast.walk(tree):
                if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    d = _Def(fn.name, rel, fn.lineno, getattr(fn, "end_lineno", fn.lineno))
                    d.calls = _called_names(fn)
                    defs.append(d)
    return defs


# ---------------------------------------------------------------------------
# Scoring helpers.
# ---------------------------------------------------------------------------
def _recall_precision(pred: set[str], gold: set[str]) -> tuple[float, float]:
    if not gold:
        return 0.0, 0.0
    inter = len(pred & gold)
    recall = inter / len(gold)
    precision = inter / len(pred) if pred else 0.0
    return recall, precision


def shallow_clone_head(repo: str, dest: pathlib.Path) -> bool:
    dest.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(
        ["git", "clone", "--depth", "1", f"https://github.com/{repo}.git", str(dest)],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        print(f"  ! clone failed: {r.stderr.strip()[:160]}")
        return False
    return True


def run(root: pathlib.Path, *, max_targets: int, top_k: int) -> dict:
    print(f"Building independent reference call graph for {root} ...")
    defs = build_reference(root)
    by_name: dict[str, list[_Def]] = {}
    for d in defs:
        by_name.setdefault(d.name, []).append(d)
    unique = {name for name, lst in by_name.items() if len(lst) == 1}

    # 1-hop true callers (restricted to unique-named callers + callees for clean matching).
    true_callers: dict[str, set[str]] = {name: set() for name in unique}
    for d in defs:
        if d.name not in unique:
            continue
        for callee in d.calls:
            if callee in true_callers and callee != d.name:
                true_callers[callee].add(d.name)
    targets = [name for name in unique if true_callers[name]]
    targets.sort()
    targets = targets[:max_targets]
    print(f"  {len(defs)} defs, {len(unique)} unique-named, {len(targets)} targets with >=1 caller")

    # 2-hop true callers (callers of callers).
    true_callers_2: dict[str, set[str]] = {}
    for t in targets:
        two = set()
        for c in true_callers[t]:
            two |= true_callers.get(c, set())
        true_callers_2[t] = (two | true_callers[t]) - {t}

    print("Indexing with adaptive_kg (hashing; graph traversal is encoder-independent) ...")
    service = KGService(embedding_provider="hashing")
    graph_path = root / ".adaptive_kg" / "graph_rel.pkl"
    service.index_workspace(root, graph_path=graph_path, incremental=False, agent_export=False)
    graph = service._load_graph(graph_path)

    # Graph: incoming CALLS edges. node leaf name = name after last '.'.
    leaf = lambda n: n.rsplit(".", 1)[-1]
    func_types = {"Function", "Method"}
    id_to_leaf = {nid: leaf(node.name) for nid, node in graph.nodes.items() if node.type in func_types}
    callers_by_callee_id: dict[str, set[str]] = {}
    for e in graph.edges.values():
        if e.type == "CALLS" and e.src in id_to_leaf:
            callers_by_callee_id.setdefault(e.dst, set()).add(id_to_leaf[e.src])
    # target leaf -> node id (only unique-leaf function nodes)
    leaf_to_ids: dict[str, list[str]] = {}
    for nid, lf in id_to_leaf.items():
        leaf_to_ids.setdefault(lf, []).append(nid)

    def graph_callers(target: str, hops: int) -> set[str]:
        ids = leaf_to_ids.get(target, [])
        if len(ids) != 1:
            return set()
        frontier = {ids[0]}
        seen_names: set[str] = set()
        for _ in range(hops):
            next_frontier: set[str] = set()
            for nid in frontier:
                for caller_name in callers_by_callee_id.get(nid, set()):
                    if caller_name not in seen_names:
                        seen_names.add(caller_name)
                        next_frontier |= set(leaf_to_ids.get(caller_name, []))
            frontier = next_frontier
        return seen_names - {target}

    flat = FlatVectorChunkRetriever.from_root(root, encoder=service.encoder)
    # reference function ranges per file for chunk->function mapping.
    ranges: dict[str, list[tuple[int, int, str]]] = {}
    for d in defs:
        if d.name in unique:
            ranges.setdefault(d.rel, []).append((d.start, d.end, d.name))

    def flat_callers(target: str) -> set[str]:
        hits = flat.search(target, top_k=top_k)
        found: set[str] = set()
        for h in hits:
            cid = h.chunk.id
            rel, _, span = cid.rpartition(":")
            try:
                cs, ce = (int(x) for x in span.split("-"))
            except ValueError:
                continue
            for fs, fe, fname in ranges.get(rel, []):
                if fs <= ce and fe >= cs and fname != target:  # overlap
                    found.add(fname)
        return found

    rows = []
    agg = {"graph_1hop": [0.0, 0.0], "flat_1hop": [0.0, 0.0], "graph_2hop": [0.0, 0.0], "flat_2hop": [0.0, 0.0]}
    for t in targets:
        g1 = graph_callers(t, 1)
        f1 = flat_callers(t)
        g2 = graph_callers(t, 2)
        gr1, gp1 = _recall_precision(g1, true_callers[t])
        fr1, fp1 = _recall_precision(f1, true_callers[t])
        gr2, gp2 = _recall_precision(g2, true_callers_2[t])
        fr2, fp2 = _recall_precision(f1, true_callers_2[t])  # flat's single-query set vs 2-hop gold
        agg["graph_1hop"][0] += gr1; agg["graph_1hop"][1] += gp1
        agg["flat_1hop"][0] += fr1; agg["flat_1hop"][1] += fp1
        agg["graph_2hop"][0] += gr2; agg["graph_2hop"][1] += gp2
        agg["flat_2hop"][0] += fr2; agg["flat_2hop"][1] += fp2
        rows.append({
            "target": t, "n_callers": len(true_callers[t]), "n_callers_2hop": len(true_callers_2[t]),
            "graph_1hop_recall": round(gr1, 3), "flat_1hop_recall": round(fr1, 3),
            "graph_2hop_recall": round(gr2, 3),
        })

    n = len(targets) or 1
    summary = {k: {"recall": round(v[0] / n, 3), "precision": round(v[1] / n, 3)} for k, v in agg.items()}
    shutil.rmtree(graph_path.parent, ignore_errors=True)
    return {"root": str(root), "targets": len(targets), "top_k": top_k, "summary": summary, "rows": rows}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", help="GitHub owner/name to shallow-clone (HEAD)")
    parser.add_argument("--root", type=pathlib.Path, help="Local repo path (skip cloning)")
    parser.add_argument("--max-targets", type=int, default=40)
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--out", type=pathlib.Path)
    args = parser.parse_args()

    if args.root:
        payload = run(args.root.resolve(), max_targets=args.max_targets, top_k=args.top_k)
    else:
        repo = args.repo or "psf/requests"
        with tempfile.TemporaryDirectory(prefix="relq_") as tmp:
            dest = pathlib.Path(tmp) / "repo"
            if not shallow_clone_head(repo, dest):
                return 1
            payload = run(dest, max_targets=args.max_targets, top_k=args.top_k)
        payload["repo"] = repo

    print("\n================ RELATIONAL QUERY (recover a function's callers) ================")
    s = payload["summary"]
    print(f"targets={payload['targets']}  top_k={payload['top_k']}")
    print(f"  1-hop callers   graph: recall={s['graph_1hop']['recall']:.3f} prec={s['graph_1hop']['precision']:.3f}"
          f"  | flat: recall={s['flat_1hop']['recall']:.3f} prec={s['flat_1hop']['precision']:.3f}")
    print(f"  2-hop callers   graph: recall={s['graph_2hop']['recall']:.3f}"
          f"  | flat: recall={s['flat_2hop']['recall']:.3f} (single query cannot compose hops)")

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"\nWrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
