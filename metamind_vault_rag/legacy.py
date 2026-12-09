"""Settings named by the bundled copy of this engine that predates this package.

That copy read METALMIND_* where this package reads VAULT_*. A machine that
moves over keeps the old names in its watcher environment, so they are adopted
when the matching VAULT_ name is unset. The VAULT_ name always wins.
"""

from collections.abc import MutableMapping
import os

LEGACY_NAMES = (
    "BACKEND",
    "CHUNK_IDENTITY",
    "CONFIDENCE",
    "CONFIDENCE_HIGH_PCT",
    "CONFIDENCE_LOW_PCT",
    "EMBED_CONTEXT",
    "MAX_CHUNKS_PER_FILE",
    "RECALL_LOG_PATH",
    "RECALL_REQUIRE_TOKEN",
    "RECALL_TOKEN_PATH",
    "RERANKER_MODEL",
    "RERANKER_ONNX_FILE",
    "RERANK_ALPHA",
    "RERANK_MAX_LEN",
    "RERANK_MIN_CANDIDATES",
    "RERANK_OVERFETCH",
    "RERANK_THREADS",
    "RRF_ADAPTIVE",
    "RRF_KEYWORD_WEIGHT",
    "RRF_KEYWORD_WEIGHT_EXACT",
    "RRF_OVERFETCH",
    "RRF_SEMANTIC_WEIGHT",
    "STALE_VAULT_DAYS",
    "TEMPORAL_OVERFETCH",
)


def adopt_legacy_settings(environ: MutableMapping[str, str] = os.environ) -> None:
    for name in LEGACY_NAMES:
        legacy = environ.get(f"METALMIND_{name}")
        if legacy is not None and f"VAULT_{name}" not in environ:
            environ[f"VAULT_{name}"] = legacy
