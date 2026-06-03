# Local model notes for code KG-RAG

Local models are for **evaluation and optional answer generation**, not the
source of graph truth. The code graph should stay high quality even when the
local model is weak because indexing is driven by static parsing, embeddings,
and explicit graph edges. If a local model cannot reliably name symbols from
retrieved context, keep graph updates on deterministic/static paths or a cloud
model.

## Current defaults

- `OllamaClient.think` defaults to `None`, so the client does not force
  thinking on or off. Use `--no-think` only for latency smoke tests.
- `scripts/evaluate_local_llm.py` measures both:
  - `context_hit`: did retrieval include the expected symbol?
  - `answer_symbol_hit`: did the model actually cite the expected symbol?

## Practical model tiers

These are starting points, not hard rules. Quantization, context length, RAM,
VRAM, and thermal limits matter as much as parameter count.

| Hardware target | Smoke test | Practical local eval | Higher-quality local eval |
| --- | --- | --- | --- |
| RTX 5060 Laptop, 8GB VRAM class | `qwen3:4b` or `qwen3:8b` | `qwen3:8b`, short context | cloud fallback for graph-changing decisions |
| RTX 5060 Laptop, 12GB VRAM class | `qwen3:8b` | `qwen3:14b` if latency is acceptable | try Qwen3.6 27B only with aggressive quantization, a known-good local tag, and small context |
| M4 Pro, 24GB unified memory | `qwen3:8b` | `qwen3:14b` or a Qwen3.6 27B local quant with modest context | Qwen3.6 35B-A3B Q4/IQ4 if it fits and stays responsive |
| M4 Pro, 48GB unified memory | `qwen3:14b` | `qwen3:30b` / `qwen3:32b` or Qwen3.6 27B | Qwen3.6 35B-A3B with larger context |

Recommended evaluation order:

1. Start with `qwen3:8b` to confirm the harness, retrieval, and prompts.
2. Move to `qwen3:14b`, `qwen3:30b`, or a verified Qwen3.6 27B local tag for
   actual quality checks.
3. Try Qwen3.6 35B-A3B on M4 Pro or sufficiently large VRAM only if the
   latency is acceptable.
4. Compare against a cloud model on the same JSONL questions before trusting a
   local model to update persistent graph facts.

## Commands

```bash
# Fast smoke test
PYTHONPATH=src python -m scripts.evaluate_local_llm . --model qwen3:8b --no-think

# Quality-oriented local eval with an official Ollama Qwen3 tag
PYTHONPATH=src python -m scripts.evaluate_local_llm . --model qwen3:30b

# Custom question set
PYTHONPATH=src python -m scripts.evaluate_local_llm . \
  --model qwen3:30b \
  --questions questions.jsonl \
  --top-k 8 \
  --hops 2 \
  --max-tokens 1536
```

## Quality gate before graph mutation

Do not let a local model write graph facts unless it passes a small repository
benchmark:

- Retrieval `context_hit` >= 0.9
- Model `answer_symbol_hit` >= 0.8
- No unsupported symbol names in answers during manual spot checks
- Similar pass rate on at least one cloud model or stronger local model

Until then, local models should answer from graph context, while graph updates
come from static parsing plus deterministic merge logic.
