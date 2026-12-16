"""Lexical, semantic, and hybrid search over transcripts.

All indexes expose ``search`` and ``save``. The hybrid index also exposes ``encode`` by composing
the query representations from both component backends:

* :class:`TfidfIndex` (default) -- a dependency-free TF-IDF index with an inverted list, light
  suffix stemming, unigrams and bigrams, and cosine scoring. Good at keyword-ish queries and
  fast to build, so it can be rebuilt on every run.
* :class:`EmbeddingIndex` -- dense sentence embeddings via the optional
  ``sentence-transformers`` package; better at paraphrases.
* :class:`HybridIndex` -- runs both indexes and fuses their ranked results with reciprocal rank
  fusion (RRF). Its scores are ranking scores, not probabilities or cosine similarities.

``save`` writes a NumPy ``.npz`` archive of plain arrays plus a JSON header, and
``load_index`` reads it with ``allow_pickle=False``, so loading an index never runs code.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd

from spa.analytics import optional_import

DEFAULT_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

STOPWORDS = frozenset(
    """
a about after again all am an and any are as at be because been before being but by can
could did do does doing for from had has have having he her here hi hello him his how i if in
into is it its just me more my no nor not of off on once only or our out over own please same
she should so some such than thanks thank that the their them then there these they this those
through to too under until up very was we were what when where which while who why will with
would you your agent customer let take look sorry about today
""".split()
)

_WORD = re.compile(r"[a-z0-9]+")


def _stem(w: str) -> str:
    for suf in ("ing", "ed", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def tokenize(text: str, bigrams: bool = True, stem: bool = True) -> list[str]:
    """Lowercase word tokens without stopwords, lightly stemmed, plus adjacent bigrams."""
    words = [
        _stem(w) if stem else w for w in _WORD.findall(str(text).lower()) if w not in STOPWORDS
    ]
    if bigrams:
        words += [f"{a}_{b}" for a, b in zip(words, words[1:], strict=False)]
    return words


@dataclass(frozen=True)
class SearchHit:
    """One search result."""

    contact_id: Any
    score: float
    topic: str
    friction_point: str | None
    contact_date: Any
    text: str


def _filter_mask(meta: pd.DataFrame, topic: str | None, start: Any, end: Any) -> np.ndarray:
    mask = np.ones(len(meta), bool)
    if topic is not None:
        mask &= (meta["topic"] == topic).to_numpy()
    if start is not None or end is not None:
        d = pd.to_datetime(meta["contact_date"])
        if start is not None:
            mask &= (d >= pd.Timestamp(start)).to_numpy()
        if end is not None:
            mask &= (d <= pd.Timestamp(end)).to_numpy()
    return mask


def _hits(meta: pd.DataFrame, scores: np.ndarray, k: int, mask: np.ndarray) -> list[SearchHit]:
    if k <= 0:
        return []
    eligible = np.flatnonzero(mask & np.isfinite(scores) & (scores > 0))
    if not len(eligible):
        return []
    # Stable sorting keeps equal-score ordering tied to the source row order.
    top = eligible[np.argsort(-scores[eligible], kind="stable")[:k]]
    out = []
    for i in top:
        r = meta.iloc[i]
        out.append(
            SearchHit(
                r["contact_id"],
                float(scores[i]),
                str(r["topic"]),
                r.get("friction_point"),
                r["contact_date"],
                str(r["transcript"]),
            )
        )
    return out


def _meta(df: pd.DataFrame) -> pd.DataFrame:
    cols = [
        c
        for c in ("contact_id", "contact_date", "topic", "friction_point", "transcript")
        if c in df.columns
    ]
    return df[cols].reset_index(drop=True).copy()


@dataclass
class TfidfIndex:
    """Sparse TF-IDF index over transcript text (see module docstring)."""

    meta: pd.DataFrame = field(repr=False)
    idf: dict[str, float] = field(repr=False)
    postings: dict[str, tuple[np.ndarray, np.ndarray]] = field(repr=False)
    backend: str = "tfidf"

    @classmethod
    def build(cls, df: pd.DataFrame, text_column: str = "transcript") -> TfidfIndex:
        """Index ``df[text_column]``; ``df`` should carry ``contact_id``, ``topic`` and
        ``contact_date`` for result metadata."""
        meta = _meta(df.rename(columns={text_column: "transcript"}))
        docs = [Counter(tokenize(t)) for t in meta["transcript"]]
        n = len(docs)
        df_counts: Counter[str] = Counter()
        for d in docs:
            df_counts.update(d.keys())
        idf = {t: math.log((1 + n) / (1 + c)) + 1.0 for t, c in df_counts.items()}
        rows: dict[str, list[tuple[int, float]]] = {}
        for i, d in enumerate(docs):
            w = {t: (1 + math.log(c)) * idf[t] for t, c in d.items()}
            norm = math.sqrt(sum(v * v for v in w.values())) or 1.0
            for t, v in w.items():
                rows.setdefault(t, []).append((i, v / norm))
        postings = {
            t: (np.array([i for i, _ in p], np.int64), np.array([v for _, v in p]))
            for t, p in rows.items()
        }
        return cls(meta, idf, postings)

    def __len__(self) -> int:
        return len(self.meta)

    def encode(self, query: str) -> dict[str, float]:
        """L2-normalised TF-IDF weights of the query's known terms."""
        counts = Counter(t for t in tokenize(query) if t in self.idf)
        w = {t: (1 + math.log(c)) * self.idf[t] for t, c in counts.items()}
        norm = math.sqrt(sum(v * v for v in w.values())) or 1.0
        return {t: v / norm for t, v in sorted(w.items(), key=lambda kv: -kv[1])}

    def scores(self, query: str) -> np.ndarray:
        """Cosine similarity of every document to ``query``."""
        out = np.zeros(len(self.meta))
        for t, qw in self.encode(query).items():
            idx, vals = self.postings[t]
            np.add.at(out, idx, qw * vals)
        return out

    def search(
        self, query: str, k: int = 10, topic: str | None = None, start: Any = None, end: Any = None
    ) -> list[SearchHit]:
        """Top ``k`` transcripts for ``query``, optionally filtered by topic and date range."""
        return _hits(self.meta, self.scores(query), k, _filter_mask(self.meta, topic, start, end))

    def save(self, path: str | Path) -> Path:
        terms = sorted(self.postings)
        lengths = np.array([len(self.postings[t][0]) for t in terms], np.int64)
        empty_i, empty_v = np.zeros(0, np.int64), np.zeros(0)
        arrays = {
            "terms": np.array(terms, dtype=str),
            "idf": np.array([self.idf[t] for t in terms], float),
            "offsets": np.concatenate([[0], np.cumsum(lengths)]).astype(np.int64),
            "post_idx": np.concatenate([self.postings[t][0] for t in terms] or [empty_i]),
            "post_val": np.concatenate([self.postings[t][1] for t in terms] or [empty_v]),
        }
        return _write_archive(path, self.backend, self.meta, arrays, {})


@dataclass
class EmbeddingIndex:
    """Dense embedding index using the optional ``sentence-transformers`` package."""

    meta: pd.DataFrame = field(repr=False)
    vectors: np.ndarray = field(repr=False)
    model_name: str = DEFAULT_EMBEDDING_MODEL
    backend: str = "embedding"
    _model: Any = field(default=None, repr=False, compare=False)

    @staticmethod
    def _load_model(name: str) -> Any:
        st = optional_import("sentence_transformers", "Embedding search", "voc")
        return st.SentenceTransformer(name)

    @classmethod
    def build(
        cls,
        df: pd.DataFrame,
        text_column: str = "transcript",
        model_name: str = DEFAULT_EMBEDDING_MODEL,
        batch_size: int = 64,
    ) -> EmbeddingIndex:
        meta = _meta(df.rename(columns={text_column: "transcript"}))
        model = cls._load_model(model_name)
        vecs = model.encode(
            list(meta["transcript"]),
            batch_size=batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return cls(meta, np.asarray(vecs, np.float32), model_name, _model=model)

    def __len__(self) -> int:
        return len(self.meta)

    def encode(self, query: str) -> list[float]:
        if self._model is None:
            self._model = self._load_model(self.model_name)
        v = self._model.encode([query], normalize_embeddings=True, show_progress_bar=False)[0]
        return [float(x) for x in v]

    def scores(self, query: str) -> np.ndarray:
        return self.vectors @ np.asarray(self.encode(query), np.float32)

    def search(
        self, query: str, k: int = 10, topic: str | None = None, start: Any = None, end: Any = None
    ) -> list[SearchHit]:
        return _hits(
            self.meta,
            self.scores(query).astype(float),
            k,
            _filter_mask(self.meta, topic, start, end),
        )

    def save(self, path: str | Path) -> Path:
        arrays = {"vectors": np.asarray(self.vectors, np.float32)}
        return _write_archive(path, self.backend, self.meta, arrays, {"model": self.model_name})


@dataclass
class HybridIndex:
    """Fuse lexical and dense retrieval without comparing their incompatible raw scores."""

    lexical: TfidfIndex = field(repr=False)
    semantic: EmbeddingIndex = field(repr=False)
    rrf_constant: int = 60
    candidate_multiplier: int = 5
    backend: str = "hybrid"

    def __post_init__(self) -> None:
        if not self.lexical.meta.equals(self.semantic.meta):
            raise ValueError(
                "hybrid indexes must contain the same rows and metadata in the same order"
            )
        vectors = np.asarray(self.semantic.vectors)
        if vectors.ndim != 2 or vectors.shape[0] != len(self.lexical.meta):
            raise ValueError("embedding vectors must have one row per hybrid index record")
        if not np.isfinite(vectors).all():
            raise ValueError("embedding vectors must be finite")
        if (
            not isinstance(self.rrf_constant, int)
            or isinstance(self.rrf_constant, bool)
            or self.rrf_constant < 1
        ):
            raise ValueError("rrf_constant must be a positive integer")
        if (
            not isinstance(self.candidate_multiplier, int)
            or isinstance(self.candidate_multiplier, bool)
            or self.candidate_multiplier < 1
        ):
            raise ValueError("candidate_multiplier must be a positive integer")

    @classmethod
    def build(
        cls,
        df: pd.DataFrame,
        text_column: str = "transcript",
        model_name: str = DEFAULT_EMBEDDING_MODEL,
        batch_size: int = 64,
        rrf_constant: int = 60,
        candidate_multiplier: int = 5,
    ) -> HybridIndex:
        """Build both local retrievers. Dense model weights stay in the local model cache."""
        lexical = TfidfIndex.build(df, text_column=text_column)
        semantic = EmbeddingIndex.build(
            df, text_column=text_column, model_name=model_name, batch_size=batch_size
        )
        return cls(lexical, semantic, rrf_constant, candidate_multiplier)

    def __len__(self) -> int:
        return len(self.lexical)

    def save(self, path: str | Path) -> Path:
        """Save both components as plain arrays in one pickle-free archive."""
        terms = sorted(self.lexical.postings)
        lengths = np.array([len(self.lexical.postings[t][0]) for t in terms], np.int64)
        empty_i, empty_v = np.zeros(0, np.int64), np.zeros(0)
        arrays = {
            "tfidf_terms": np.array(terms, dtype=str),
            "tfidf_idf": np.array([self.lexical.idf[t] for t in terms], float),
            "tfidf_offsets": np.concatenate([[0], np.cumsum(lengths)]).astype(np.int64),
            "tfidf_post_idx": np.concatenate(
                [self.lexical.postings[t][0] for t in terms] or [empty_i]
            ),
            "tfidf_post_val": np.concatenate(
                [self.lexical.postings[t][1] for t in terms] or [empty_v]
            ),
            "embedding_vectors": np.asarray(self.semantic.vectors, np.float32),
        }
        extra = {
            "model": self.semantic.model_name,
            "rrf_constant": self.rrf_constant,
            "candidate_multiplier": self.candidate_multiplier,
        }
        return _write_archive(path, self.backend, self.lexical.meta, arrays, extra)

    def encode(self, query: str) -> dict[str, Any]:
        """Return each backend's query representation for inspection."""
        return {"tfidf": self.lexical.encode(query), "embedding": self.semantic.encode(query)}

    def search(
        self, query: str, k: int = 10, topic: str | None = None, start: Any = None, end: Any = None
    ) -> list[SearchHit]:
        """Fuse the top candidate lists with RRF, then return at most ``k`` unique contacts."""
        if k <= 0:
            return []
        candidate_k = max(k, k * self.candidate_multiplier)
        lists = (
            self.lexical.search(query, candidate_k, topic=topic, start=start, end=end),
            self.semantic.search(query, candidate_k, topic=topic, start=start, end=end),
        )
        fused: dict[tuple[str, str], float] = {}
        examples: dict[tuple[str, str], SearchHit] = {}
        for hits in lists:
            seen: set[tuple[str, str]] = set()
            rank = 0
            for hit in hits:
                identity = (type(hit.contact_id).__name__, str(hit.contact_id))
                if identity in seen:
                    continue
                seen.add(identity)
                rank += 1
                fused[identity] = fused.get(identity, 0.0) + 1.0 / (self.rrf_constant + rank)
                examples.setdefault(identity, hit)
        ordered = sorted(fused, key=lambda identity: (-fused[identity], identity))[:k]
        return [
            SearchHit(
                contact_id=examples[key].contact_id,
                score=fused[key],
                topic=examples[key].topic,
                friction_point=examples[key].friction_point,
                contact_date=examples[key].contact_date,
                text=examples[key].text,
            )
            for key in ordered
        ]


_FORMAT = 1


def _write_archive(
    path: str | Path, backend: str, meta: pd.DataFrame, arrays: dict, extra: dict
) -> Path:
    """Write the index as plain arrays: every metadata column becomes a typed array (dates as
    int64 nanoseconds, everything else as strings) with a null mask."""
    columns = []
    for name in meta.columns:
        col = meta[name]
        nulls = col.isna().to_numpy()
        if pd.api.types.is_datetime64_any_dtype(col):
            stamps = col.dt.tz_convert(None) if col.dt.tz is not None else col
            kind, values = "datetime", stamps.astype("datetime64[ns]").astype("int64").to_numpy()
        elif pd.api.types.is_integer_dtype(col):
            kind, values = "int", col.to_numpy(np.int64)
        elif pd.api.types.is_float_dtype(col):
            kind, values = "float", col.to_numpy(float)
        else:
            kind, values = (
                "str",
                np.array(["" if n else str(v) for v, n in zip(col, nulls, strict=True)]),
            )
        columns.append({"name": str(name), "kind": kind})
        arrays[f"meta_{len(columns) - 1}"] = values
        arrays[f"null_{len(columns) - 1}"] = nulls
    header = {"format": _FORMAT, "backend": backend, "columns": columns, **extra}
    arrays["header"] = np.array(json.dumps(header))
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("wb") as fh:  # a file object, so numpy does not append ".npz" to the name
        np.savez(fh, **arrays)
    return p


def _read_meta(data: Any, header: dict) -> pd.DataFrame:
    cols = {}
    for i, c in enumerate(header["columns"]):
        values, nulls = data[f"meta_{i}"], data[f"null_{i}"]
        if c["kind"] == "datetime":
            s = pd.Series(pd.to_datetime(values))
            s[nulls] = pd.NaT
        elif c["kind"] in {"int", "float"}:
            s = pd.Series(values)
        else:
            s = pd.Series(values.astype(object))
            s[nulls] = None
        cols[c["name"]] = s
    return pd.DataFrame(cols)


def build_index(
    df: pd.DataFrame,
    backend: Literal["tfidf", "embedding", "hybrid"] = "tfidf",
    model_name: str = DEFAULT_EMBEDDING_MODEL,
) -> TfidfIndex | EmbeddingIndex | HybridIndex:
    """Build a search index with the requested backend."""
    if backend == "tfidf":
        return TfidfIndex.build(df)
    if backend == "embedding":
        return EmbeddingIndex.build(df, model_name=model_name)
    if backend == "hybrid":
        return HybridIndex.build(df, model_name=model_name)
    raise ValueError("backend must be 'tfidf', 'embedding', or 'hybrid'")


def load_index(path: str | Path) -> TfidfIndex | EmbeddingIndex | HybridIndex:
    """Load an index written by ``save``. Plain arrays only: object arrays are refused."""
    try:
        data = np.load(Path(path), allow_pickle=False)
        header = json.loads(str(data["header"]))
    except (OSError, ValueError, KeyError) as e:
        raise TypeError(f"{path} does not contain a VOC index") from e
    if not isinstance(header, dict) or header.get("format") != _FORMAT:
        raise TypeError(f"{path} does not contain a VOC index (format {header!r})")
    meta = _read_meta(data, header)
    if header["backend"] == "tfidf":
        terms, offsets = [str(t) for t in data["terms"]], data["offsets"]
        idx, val = data["post_idx"], data["post_val"]
        postings = {
            t: (idx[offsets[i] : offsets[i + 1]], val[offsets[i] : offsets[i + 1]])
            for i, t in enumerate(terms)
        }
        return TfidfIndex(meta, dict(zip(terms, map(float, data["idf"]), strict=True)), postings)
    if header["backend"] == "embedding":
        return EmbeddingIndex(meta, data["vectors"], str(header.get("model")))
    if header["backend"] == "hybrid":
        terms = [str(term) for term in data["tfidf_terms"]]
        offsets = data["tfidf_offsets"]
        indices, values = data["tfidf_post_idx"], data["tfidf_post_val"]
        postings = {
            term: (indices[offsets[i] : offsets[i + 1]], values[offsets[i] : offsets[i + 1]])
            for i, term in enumerate(terms)
        }
        lexical = TfidfIndex(
            meta.copy(),
            dict(zip(terms, map(float, data["tfidf_idf"]), strict=True)),
            postings,
        )
        semantic = EmbeddingIndex(meta.copy(), data["embedding_vectors"], str(header.get("model")))
        return HybridIndex(
            lexical,
            semantic,
            header.get("rrf_constant", 60),
            header.get("candidate_multiplier", 5),
        )
    raise TypeError(f"{path} has unknown index backend {header['backend']!r}")


def hits_to_frame(hits: Sequence[SearchHit]) -> pd.DataFrame:
    """Search hits as a DataFrame (text truncated to one line)."""
    return pd.DataFrame(
        [
            {
                "contact_id": h.contact_id,
                "score": round(h.score, 4),
                "topic": h.topic,
                "friction_point": h.friction_point,
                "contact_date": h.contact_date,
                "snippet": h.text.replace("\n", " ")[:160],
            }
            for h in hits
        ]
    )


__all__ = [
    "DEFAULT_EMBEDDING_MODEL",
    "EmbeddingIndex",
    "HybridIndex",
    "SearchHit",
    "TfidfIndex",
    "build_index",
    "hits_to_frame",
    "load_index",
    "tokenize",
]
