# Known Limitations

Adaptive KG is a public beta. It is useful for local repo-memory experiments,
but it is not yet a mature graph database or fully language-complete code
intelligence system.

## Language Coverage

Python, TypeScript/JavaScript, Java, Markdown, JSON/YAML, and config files have
the best current coverage. Go, Ruby, Rust, C/C++, and other languages may still
index as files/docs/configs, but they need dedicated extractors for deeper
symbol/import/call/test edges.

This does not require training a model. Language coverage is mostly an
extractor problem:

- Add static parsers such as Tree-sitter grammars.
- Add language-specific AST walkers for functions, methods, imports, tests, and calls.
- Optionally use LSP symbol/call-hierarchy APIs where available.
- Keep LLM extraction optional for ambiguous docs or memory facts.

## Embeddings

Hash/KG mode is the recommended default for local, low-latency use. Real
embedding backends are a quality mode for fuzzy semantic retrieval, but they
need batching, persistent cache, budget controls, and explicit user consent for
external API calls.

Embedding model changes are guarded by a profile check. If provider/model/vector
settings change, rebuild the graph or use a separate embedding profile.

## Large Repositories

Very large monorepos need more sharding and background indexing. Full graph
exports can be too large for agent context windows, so query-time graph slices
and token-budget packing are the intended path.

## VS Code Extension

The VS Code extension is a beta wrapper. It packages the Python module for local
use, but Python and required Python dependencies still need to be available on
the user's machine.
