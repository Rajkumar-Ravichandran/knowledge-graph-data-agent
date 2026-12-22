"""Voice-of-customer (VOC) analytics over contact transcripts.

* :mod:`spa.voc.store` -- load transcripts from a DuckDB file.
* :mod:`spa.voc.search` -- semantic search (TF-IDF by default, sentence-transformers optional).
* :mod:`spa.voc.trending` -- topic counts over time and trend detection.
* :mod:`spa.voc.friction` -- friction-point monitoring (emerging / elevated / declining).
"""

from spa.voc.friction import FrictionStatus, monitor_friction
from spa.voc.search import EmbeddingIndex, HybridIndex, SearchHit, TfidfIndex, build_index
from spa.voc.store import load_transcripts
from spa.voc.trending import detect_trending, topic_counts

__all__ = [
    "EmbeddingIndex",
    "FrictionStatus",
    "HybridIndex",
    "SearchHit",
    "TfidfIndex",
    "build_index",
    "detect_trending",
    "load_transcripts",
    "monitor_friction",
    "topic_counts",
]
