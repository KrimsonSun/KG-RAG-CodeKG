"""Cross-dialog memory primitives.

This namespace marks the core research surface. It intentionally re-exports the
existing flat modules so the project can clarify boundaries before doing a risky
physical package split.
"""

from adaptive_kg.encoder import HashingTextEncoder, TextEncoder
from adaptive_kg.ema import AdaptiveEMAUpdater, NodeMemory, cosine
from adaptive_kg.extractor import EdgeCandidate, FunctionExtractor, NodeCandidate
from adaptive_kg.graph import InMemoryKG, KGEdge, KGNode, Subgraph
from adaptive_kg.retriever import GraphRetriever
from adaptive_kg.writer import GraphWriter

__all__ = [
    "AdaptiveEMAUpdater",
    "EdgeCandidate",
    "FunctionExtractor",
    "GraphRetriever",
    "HashingTextEncoder",
    "InMemoryKG",
    "KGEdge",
    "KGNode",
    "GraphWriter",
    "NodeCandidate",
    "NodeMemory",
    "Subgraph",
    "TextEncoder",
    "cosine",
]
