"""Adaptive KG: repo-local knowledge graph memory for coding agents.

Currently exposes adaptive memory primitives plus a repo-memory KG scaffold for
offline code-repository indexing, MCP tools, and optional API-backed evaluation.
"""
from .baselines import FlatVectorChunkRetriever, KeywordChunkRetriever
from .agent_export import export_agent_graph
from .api import KGService
from .code_graph import CodeGraphIndexer
from .code_query import CodeRelationQuery
from .encoder import (
    GeminiEmbeddingEncoder,
    HashingTextEncoder,
    OpenAICompatibleEmbeddingEncoder,
    TextEncoder,
    code_tokens,
    create_text_encoder,
    expanded_code_tokens,
)
from .ema import (
    AdaptiveEMAUpdater,
    NodeMemory,
    cosine,
    random_unit_vector,
    perturb_unit_vector,
)
from .evaluation import CodeQuestion, CodeRAGEvaluator
from .graph import InMemoryKG, KGEdge, KGNode, Subgraph
from .llm import (
    AnthropicClient,
    GeminiClient,
    LocalLLM,
    OllamaClient,
    OpenAICompatibleClient,
    OpenRouterClient,
    create_api_llm,
    load_dotenv,
    require_env,
)
from .retriever import GraphRetriever

__all__ = [
    "AdaptiveEMAUpdater",
    "AnthropicClient",
    "CodeGraphIndexer",
    "CodeRelationQuery",
    "FlatVectorChunkRetriever",
    "GeminiEmbeddingEncoder",
    "GraphRetriever",
    "HashingTextEncoder",
    "InMemoryKG",
    "KGEdge",
    "KGNode",
    "KeywordChunkRetriever",
    "KGService",
    "CodeQuestion",
    "CodeRAGEvaluator",
    "LocalLLM",
    "NodeMemory",
    "OllamaClient",
    "OpenAICompatibleClient",
    "OpenAICompatibleEmbeddingEncoder",
    "OpenRouterClient",
    "GeminiClient",
    "Subgraph",
    "TextEncoder",
    "code_tokens",
    "cosine",
    "create_api_llm",
    "create_text_encoder",
    "expanded_code_tokens",
    "export_agent_graph",
    "load_dotenv",
    "random_unit_vector",
    "require_env",
    "perturb_unit_vector",
]
