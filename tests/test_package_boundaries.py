from adaptive_kg.coding import CodeGraphIndexer, KGService
from adaptive_kg.memory import AdaptiveEMAUpdater, GraphRetriever, InMemoryKG


def test_memory_namespace_exports_core_primitives() -> None:
    assert AdaptiveEMAUpdater is not None
    assert InMemoryKG is not None
    assert GraphRetriever is not None


def test_coding_namespace_exports_plugin_primitives() -> None:
    assert CodeGraphIndexer is not None
    assert KGService is not None
