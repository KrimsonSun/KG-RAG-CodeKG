"""Coding-agent RAG integration surface.

This namespace groups repo-indexing, agent export, and service adapters without
moving the underlying modules yet.
"""

from adaptive_kg.agent_export import export_agent_graph
from adaptive_kg.api import KGService
from adaptive_kg.baselines import FlatVectorChunkRetriever, KeywordChunkRetriever
from adaptive_kg.code_graph import CodeGraphIndexer
from adaptive_kg.code_query import CodeRelationQuery
from adaptive_kg.evaluation import CodeQuestion, CodeRAGEvaluator
from adaptive_kg.llm import LocalLLM, OllamaClient

__all__ = [
    "CodeGraphIndexer",
    "CodeQuestion",
    "CodeRAGEvaluator",
    "CodeRelationQuery",
    "FlatVectorChunkRetriever",
    "KGService",
    "KeywordChunkRetriever",
    "LocalLLM",
    "OllamaClient",
    "export_agent_graph",
]
