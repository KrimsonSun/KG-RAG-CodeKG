from __future__ import annotations

from pathlib import Path

from adaptive_kg.code_graph import DEFAULT_EXTENSIONS, CodeGraphIndexer
from adaptive_kg.graph import InMemoryKG


def _write_c_project(root: Path) -> None:
    """A small ipcamera-style C project: header + two translation units."""
    include = root / "include"
    include.mkdir()
    (include / "camera.h").write_text(
        """
#ifndef CAMERA_H
#define CAMERA_H

#include <stdint.h>

#define MAX_STREAMS 4

typedef enum {
    CAMERA_OK = 0,
    CAMERA_ERR = -1
} camera_status_t;

struct camera_config {
    int width;
    int height;
};

typedef struct camera_device {
    int fd;
    struct camera_config config;
} camera_device_t;

/* Prototypes (declarations, not definitions). */
camera_status_t camera_open(camera_device_t *dev);
void camera_close(camera_device_t *dev);

#endif /* CAMERA_H */
""".strip()
        + "\n",
        encoding="utf-8",
    )

    src = root / "src"
    src.mkdir()
    (src / "camera.c").write_text(
        """
#include "camera.h"
#include <stdio.h>

static int validate_config(const struct camera_config *cfg) {
    if (cfg == NULL) {
        return -1;
    }
    return cfg->width > 0 && cfg->height > 0;
}

camera_status_t camera_open(camera_device_t *dev) {
    // camera_open validates before opening
    if (!validate_config(&dev->config)) {
        return CAMERA_ERR;
    }
    return CAMERA_OK;
}

void camera_close(camera_device_t *dev) {
    dev->fd = -1;
}
""".strip()
        + "\n",
        encoding="utf-8",
    )
    (src / "main.c").write_text(
        """
#include "../include/camera.h"

int main(void) {
    camera_device_t dev;
    for (int i = 0; i < MAX_STREAMS; i++) {
        dev.fd = i;
    }
    return camera_open(&dev);
}
""".strip()
        + "\n",
        encoding="utf-8",
    )


def _has_edge(graph: InMemoryKG, src_ext: str, dst_ext: str, edge_type: str) -> bool:
    src = graph.get_by_external_id(src_ext)
    dst = graph.get_by_external_id(dst_ext)
    assert src is not None, src_ext
    assert dst is not None, dst_ext
    return any(
        edge.src == src.id and edge.dst == dst.id and edge.type == edge_type
        for edge in graph.edges.values()
    )


def _external_ids(graph: InMemoryKG) -> set[str]:
    return {node.metadata.get("external_id") for node in graph.nodes.values()}


def test_c_and_h_are_indexable_extensions() -> None:
    for ext in (".c", ".h", ".cpp", ".cc", ".hpp"):
        assert ext in DEFAULT_EXTENSIONS


def test_c_files_become_file_nodes(tmp_path: Path) -> None:
    _write_c_project(tmp_path)
    indexer = CodeGraphIndexer()
    indexer.index(tmp_path)
    ids = _external_ids(indexer.graph)
    assert "file:include/camera.h" in ids
    assert "file:src/camera.c" in ids
    assert "file:src/main.c" in ids


def test_c_extractor_captures_records_typedefs_macros_and_functions(tmp_path: Path) -> None:
    _write_c_project(tmp_path)
    indexer = CodeGraphIndexer()
    indexer.index(tmp_path)
    ids = _external_ids(indexer.graph)

    # Header-level declarations.
    assert "symbol:include/camera.h:MAX_STREAMS" in ids  # macro
    assert "symbol:include/camera.h:struct camera_config" in ids  # named struct
    assert "symbol:include/camera.h:struct camera_device" in ids
    assert "symbol:include/camera.h:typedef camera_status_t" in ids  # anonymous enum alias
    assert "symbol:include/camera.h:typedef camera_device_t" in ids

    # Function *definitions* live in the .c files.
    assert "symbol:src/camera.c:validate_config" in ids
    assert "symbol:src/camera.c:camera_open" in ids
    assert "symbol:src/camera.c:camera_close" in ids
    assert "symbol:src/main.c:main" in ids


def test_c_prototypes_and_control_flow_are_not_functions(tmp_path: Path) -> None:
    _write_c_project(tmp_path)
    indexer = CodeGraphIndexer()
    indexer.index(tmp_path)
    ids = _external_ids(indexer.graph)

    # Prototypes in the header end with ';' and must not be function definitions.
    assert "symbol:include/camera.h:camera_open" not in ids
    # Control-flow keywords must never be mistaken for functions.
    for keyword in ("if", "for", "while", "switch", "return", "sizeof"):
        assert f"symbol:src/main.c:{keyword}" not in ids
        assert f"symbol:src/camera.c:{keyword}" not in ids
    names = {node.name for node in indexer.graph.nodes.values()}
    assert "if" not in names
    assert "for" not in names


def test_c_extractor_edges_includes_imports_and_calls(tmp_path: Path) -> None:
    _write_c_project(tmp_path)
    indexer = CodeGraphIndexer()
    indexer.index(tmp_path)
    graph = indexer.graph

    # DEFINES edges from file to its symbols.
    assert _has_edge(graph, "file:src/camera.c", "symbol:src/camera.c:camera_open", "DEFINES")

    # System include -> Module IMPORTS.
    assert _has_edge(graph, "file:src/camera.c", "module:stdio.h", "IMPORTS")
    assert _has_edge(graph, "file:include/camera.h", "module:stdint.h", "IMPORTS")

    # Local "..." include -> file->file INCLUDES (basename + relative resolution).
    assert _has_edge(graph, "file:src/camera.c", "file:include/camera.h", "INCLUDES")
    assert _has_edge(graph, "file:src/main.c", "file:include/camera.h", "INCLUDES")

    # Unambiguous intra-file call edge.
    assert _has_edge(
        graph,
        "symbol:src/camera.c:camera_open",
        "symbol:src/camera.c:validate_config",
        "CALLS",
    )


def test_c_incremental_index_removes_stale_symbols(tmp_path: Path) -> None:
    _write_c_project(tmp_path)
    indexer = CodeGraphIndexer()
    indexer.index_incremental(tmp_path)
    assert indexer.graph.get_by_external_id("symbol:src/camera.c:camera_close") is not None

    # Drop camera_close from the translation unit and re-index.
    (tmp_path / "src" / "camera.c").write_text(
        """
#include "camera.h"
#include <stdio.h>

static int validate_config(const struct camera_config *cfg) {
    return cfg != NULL && cfg->width > 0;
}

camera_status_t camera_open(camera_device_t *dev) {
    if (!validate_config(&dev->config)) {
        return CAMERA_ERR;
    }
    return CAMERA_OK;
}
""".strip()
        + "\n",
        encoding="utf-8",
    )
    stats = indexer.index_incremental(tmp_path)
    assert stats.changed_files == 1
    assert indexer.graph.get_by_external_id("symbol:src/camera.c:camera_open") is not None
    assert indexer.graph.get_by_external_id("symbol:src/camera.c:camera_close") is None
