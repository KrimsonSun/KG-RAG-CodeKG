"""SWE-bench Lite file-localization benchmark for repo-memory KG-RAG.

For each SWE-bench instance we index the target repo at its base commit, query
with the issue text, and measure whether the files the gold patch edits are
retrieved (file-localization recall@k / hit@k). Three retrieval shapes are
compared so we can see what the graph and the new flat fallback each buy:

  - graph        : GraphRetriever only (flat_fallback off)
  - graph+flat   : GraphRetriever + flat vector chunk fusion (flat_fallback on)
  - flat         : pure FlatVectorChunkRetriever (baseline)

Data is pulled from the HuggingFace datasets-server REST API (no `datasets`
dependency). Each repo snapshot is a shallow single-commit fetch and is deleted
right after indexing to keep disk usage low.

Usage:
    PYTHONPATH=src python -m scripts.benchmark_swebench_localization \
        --repos psf/requests pallets/flask marshmallow-code/marshmallow \
        --max-instances 9 --providers hashing openrouter --top-k 10 \
        --out cache/swebench_localization.json
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import time
import urllib.request
from dataclasses import dataclass, field

from adaptive_kg.api import KGService
from adaptive_kg.baselines import FlatVectorChunkRetriever

HF_ROWS_URL = (
    "https://datasets-server.huggingface.co/rows"
    "?dataset=princeton-nlp/SWE-bench_Lite&config=default&split=test"
)
# Small SWE-bench Lite repos keep the shallow checkout well under the disk budget.
DEFAULT_REPOS = ["psf/requests", "pallets/flask", "marshmallow-code/marshmallow"]


@dataclass
class Instance:
    instance_id: str
    repo: str
    base_commit: str
    problem_statement: str
    gold_files: list[str]


def load_dotenv(path: str = ".env") -> None:
    env = pathlib.Path(path)
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def fetch_rows(offset: int, length: int) -> list[dict]:
    url = f"{HF_ROWS_URL}&offset={offset}&length={length}"
    with urllib.request.urlopen(url, timeout=60) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return [item["row"] for item in payload.get("rows", [])]


def gold_files_from_patch(patch: str) -> list[str]:
    files: list[str] = []
    for line in patch.splitlines():
        if line.startswith("+++ b/"):
            path = line[len("+++ b/"):].strip()
            if path and path != "/dev/null" and path not in files:
                files.append(path)
    return files


def collect_instances(repos: set[str], max_instances: int) -> list[Instance]:
    instances: list[Instance] = []
    offset = 0
    while offset < 300 and len(instances) < max_instances:
        rows = fetch_rows(offset, 100)
        if not rows:
            break
        for row in rows:
            if row.get("repo") not in repos:
                continue
            gold = gold_files_from_patch(row.get("patch") or "")
            if not gold:
                continue
            instances.append(
                Instance(
                    instance_id=row["instance_id"],
                    repo=row["repo"],
                    base_commit=row["base_commit"],
                    problem_statement=row.get("problem_statement") or "",
                    gold_files=gold,
                )
            )
            if len(instances) >= max_instances:
                break
        offset += 100
    return instances


def shallow_checkout(repo: str, base_commit: str, dest: pathlib.Path) -> bool:
    """Fetch only the base commit's snapshot (no history) into dest."""
    dest.mkdir(parents=True, exist_ok=True)
    url = f"https://github.com/{repo}.git"
    cmds = [
        ["git", "init", "-q"],
        ["git", "remote", "add", "origin", url],
        ["git", "fetch", "-q", "--depth", "1", "origin", base_commit],
        ["git", "checkout", "-q", "FETCH_HEAD"],
    ]
    for cmd in cmds:
        result = subprocess.run(cmd, cwd=dest, capture_output=True, text=True)
        if result.returncode != 0:
            print(f"    ! git failed ({' '.join(cmd)}): {result.stderr.strip()[:160]}")
            return False
    return True


def _files_in_order(paths: list[str | None]) -> list[str]:
    seen: list[str] = []
    for path in paths:
        if path and path not in seen:
            seen.append(path.replace("\\", "/"))
    return seen


def _chunk_file(chunk_id: str) -> str:
    # chunk id is "rel/path.py:start-end"
    return chunk_id.rsplit(":", 1)[0].replace("\\", "/")


def _result_files(result: dict) -> list[str]:
    """Files in the payload the agent receives: ranked seed hits, then subgraph."""
    paths = [h.get("path") for h in result.get("hits", [])]
    paths += [n.get("path") for n in result.get("subgraph", {}).get("nodes", [])]
    return _files_in_order(paths)


def _recall_at_k(retrieved: list[str], gold: list[str], k: int) -> float:
    top = retrieved[:k]
    hit = sum(1 for g in gold if any(g in r or r in g for r in top))
    return hit / len(gold) if gold else 0.0


def _hit_at_k(retrieved: list[str], gold: list[str], k: int) -> bool:
    top = retrieved[:k]
    return any(any(g in r or r in g for r in top) for g in gold)


def evaluate_instance(
    service: KGService,
    root: pathlib.Path,
    graph_path: pathlib.Path,
    inst: Instance,
    *,
    top_k: int,
    hops: int,
    flat_retriever: FlatVectorChunkRetriever,
) -> dict:
    # The tool returns seed hits AND the expanded subgraph; the agent sees every
    # file in that payload, so localization must score the whole returned set
    # (ranked: seeds first, then subgraph neighbours).
    q0 = time.time()
    graph_only = service.query(
        inst.problem_statement, root=root, graph_path=graph_path,
        top_k=top_k, hops=hops, ensure_indexed=False, flat_fallback=False,
    )
    query_s = time.time() - q0
    graph_files = _result_files(graph_only)

    hybrid = service.query(
        inst.problem_statement, root=root, graph_path=graph_path,
        top_k=top_k, hops=hops, ensure_indexed=False, flat_fallback=True,
    )
    hybrid_files = list(graph_files)
    for chunk in hybrid.get("flat_fallback", {}).get("chunks", []):
        cf = _chunk_file(chunk["chunk_id"])
        if cf not in hybrid_files:
            hybrid_files.append(cf)

    flat_hits = flat_retriever.search(inst.problem_statement, top_k=max(top_k, 10))
    flat_files = _files_in_order([_chunk_file(h.chunk.id) for h in flat_hits])

    conditions = {"graph": graph_files, "graph+flat": hybrid_files, "flat": flat_files}
    scores = {}
    for name, files in conditions.items():
        scores[name] = {
            "recall@10": round(_recall_at_k(files, inst.gold_files, 10), 3),
            "hit@10": _hit_at_k(files, inst.gold_files, 10),
            "found": _hit_at_k(files, inst.gold_files, len(files)),  # anywhere in payload
            "returned_files": len(files),
        }
    return {
        "instance_id": inst.instance_id,
        "gold_files": inst.gold_files,
        "flat_fallback_triggered": hybrid.get("flat_fallback", {}).get("triggered"),
        "graph_returned_files": graph_files[:15],
        "graph_query_s": round(query_s, 4),
        "scores": scores,
    }


def aggregate(results: list[dict]) -> dict:
    summary: dict = {}
    n = len(results) or 1
    for cond in ("graph", "graph+flat", "flat"):
        summary[cond] = {
            "recall@10": round(sum(r["scores"][cond]["recall@10"] for r in results) / n, 3),
            "hit@10": round(sum(1 for r in results if r["scores"][cond]["hit@10"]) / n, 3),
            "found": round(sum(1 for r in results if r["scores"][cond]["found"]) / n, 3),
            "avg_returned_files": round(sum(r["scores"][cond]["returned_files"] for r in results) / n, 1),
        }
    return summary


def run_provider(provider: str, instances: list[Instance], *, top_k: int, hops: int, work_root: pathlib.Path) -> dict:
    print(f"\n=== provider: {provider} ===")
    # Remote embedding endpoints cap request size; OpenRouter returns empty for
    # large batches (e.g. 96). Use a conservative batch unless the user overrode it.
    if provider not in {"hashing", "hash", "local", ""} and not os.getenv("ADAPTIVE_KG_EMBEDDING_BATCH_SIZE"):
        os.environ["ADAPTIVE_KG_EMBEDDING_BATCH_SIZE"] = "16"
    service = KGService(embedding_provider=provider)
    results: list[dict] = []
    index_times: list[tuple[int, float]] = []  # (nodes, seconds) per indexed repo
    # Group by (repo, base_commit) so each snapshot is fetched and indexed once.
    groups: dict[tuple[str, str], list[Instance]] = {}
    for inst in instances:
        groups.setdefault((inst.repo, inst.base_commit), []).append(inst)

    for (repo, commit), group in groups.items():
        dest = work_root / f"{repo.replace('/', '__')}__{commit[:10]}"
        print(f"  {repo}@{commit[:10]} ({len(group)} instance(s)) -> shallow checkout")
        try:
            if not shallow_checkout(repo, commit, dest):
                continue
            graph_path = dest / ".adaptive_kg" / f"graph_{provider}.pkl"
            t0 = time.time()
            stats = service.index_workspace(dest, graph_path=graph_path, incremental=False, agent_export=False)
            index_s = time.time() - t0
            nodes = int(stats["stats"].get("graph_nodes") or 0)
            index_times.append((nodes, index_s))
            print(f"    indexed {nodes} nodes in {index_s:.1f}s ({nodes / index_s:.0f} nodes/s)")
            flat = FlatVectorChunkRetriever.from_root(dest, encoder=service.encoder)
            for inst in group:
                res = evaluate_instance(
                    service, dest, graph_path, inst, top_k=top_k, hops=hops, flat_retriever=flat
                )
                results.append(res)
                g = res["scores"]
                print(
                    f"    {inst.instance_id}: "
                    f"graph found={g['graph']['found']} hit@10={g['graph']['hit@10']} | "
                    f"flat found={g['flat']['found']} hit@10={g['flat']['hit@10']}"
                )
        except Exception as exc:  # keep one bad repo/commit from killing the run
            print(f"    ! skipped {repo}@{commit[:10]}: {type(exc).__name__}: {str(exc)[:160]}")
        finally:
            shutil.rmtree(dest, ignore_errors=True)  # keep disk usage bounded
    total_nodes = sum(n for n, _ in index_times)
    total_index_s = sum(s for _, s in index_times)
    perf = {
        "index_nodes_per_s": round(total_nodes / total_index_s, 1) if total_index_s else 0.0,
        "avg_index_s_per_repo": round(total_index_s / len(index_times), 2) if index_times else 0.0,
        "mean_query_s": round(sum(r["graph_query_s"] for r in results) / len(results), 4) if results else 0.0,
    }
    return {
        "provider": provider,
        "instances": len(results),
        "summary": aggregate(results),
        "perf": perf,
        "results": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repos", nargs="+", default=DEFAULT_REPOS)
    parser.add_argument("--max-instances", type=int, default=9)
    parser.add_argument("--providers", nargs="+", default=["hashing"], help="hashing and/or openrouter/openai/gemini")
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--hops", type=int, default=1)
    parser.add_argument("--out", type=pathlib.Path)
    args = parser.parse_args()

    load_dotenv()
    print(f"Collecting up to {args.max_instances} instances from: {', '.join(args.repos)}")
    instances = collect_instances(set(args.repos), args.max_instances)
    print(f"Collected {len(instances)} instances.")
    if not instances:
        print("No instances matched; try different --repos.")
        return 1

    payload = {"dataset": "SWE-bench_Lite", "top_k": args.top_k, "providers": {}}
    with tempfile.TemporaryDirectory(prefix="swebench_") as tmp:
        work_root = pathlib.Path(tmp)
        for provider in args.providers:
            payload["providers"][provider] = run_provider(
                provider, instances, top_k=args.top_k, hops=args.hops, work_root=work_root
            )

    print("\n================ SUMMARY (file-localization) ================")
    for provider, data in payload["providers"].items():
        print(f"\nprovider={provider}  (n={data['instances']})")
        for cond, m in data["summary"].items():
            print(
                f"  {cond:<10} found={m['found']:.3f} hit@10={m['hit@10']:.3f} "
                f"recall@10={m['recall@10']:.3f} avg_files={m['avg_returned_files']:.1f}"
            )
        p = data["perf"]
        print(
            f"  perf       index={p['index_nodes_per_s']:.0f} nodes/s "
            f"(avg {p['avg_index_s_per_repo']:.2f}s/repo) | query={p['mean_query_s'] * 1000:.1f} ms"
        )

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"\nWrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
