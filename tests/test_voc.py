"""VOC: synthetic transcripts, search relevance, trending, friction monitoring, CLI, KG drafts."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest
import yaml

from spa.analytics import MissingDependency, has_module
from spa.data.generate import write_warehouse
from spa.data.transcripts import (
    FRICTION_POINTS,
    TranscriptConfig,
    build_transcripts,
    write_transcripts,
)
from spa.voc import (
    HybridIndex,
    TfidfIndex,
    build_index,
    detect_trending,
    load_transcripts,
    monitor_friction,
    topic_counts,
)
from spa.voc.audio import transcribe_local_audio
from spa.voc.search import EmbeddingIndex, SearchHit, load_index, tokenize

REPO = Path(__file__).resolve().parents[1]


def test_local_audio_transcription_creates_searchable_isolated_database(tmp_path, monkeypatch):
    source = tmp_path / "customer-call.wav"
    source.write_bytes(b"local audio fixture")
    output = tmp_path / "voice.duckdb"
    monkeypatch.setattr("spa.voc.audio.shutil.which", lambda _: "/usr/local/bin/tinyasr")
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(
            command, 0, stdout=json.dumps({"text": "The refund took three weeks."}), stderr=""
        )

    text = transcribe_local_audio(
        source,
        output,
        topic="billing",
        contact_date=date(2026, 12, 1),
        model="en",
        runner=fake_run,
    )

    assert text == "The refund took three weeks."
    assert "--offline" in calls[0][0]
    assert calls[0][1]["capture_output"] is True
    frame = load_transcripts(output)
    assert frame.iloc[0]["topic"] == "billing"
    assert frame.iloc[0]["contact_date"].date().isoformat() == "2026-12-01"
    assert frame.iloc[0]["transcript"] == text
    assert frame.iloc[0]["source_name"] == source.name
    assert not output.with_suffix(".wav").exists()


def test_local_audio_transcription_rejects_existing_target_and_bad_output(tmp_path, monkeypatch):
    source = tmp_path / "customer-call.wav"
    source.write_bytes(b"audio")
    output = tmp_path / "existing.duckdb"
    output.write_bytes(b"preserve")
    monkeypatch.setattr("spa.voc.audio.shutil.which", lambda _: "/usr/local/bin/tinyasr")

    with pytest.raises(FileExistsError):
        transcribe_local_audio(
            source,
            output,
            topic="billing",
            contact_date=date(2026, 12, 1),
            model="en",
            runner=lambda *args, **kwargs: pytest.fail("must not transcribe before target check"),
        )
    assert output.read_bytes() == b"preserve"

    with pytest.raises(ValueError, match="valid JSON"):
        transcribe_local_audio(
            source,
            tmp_path / "bad.duckdb",
            topic="billing",
            contact_date=date(2026, 12, 1),
            model="en",
            runner=lambda command, **kwargs: subprocess.CompletedProcess(
                command, 0, stdout="not json", stderr=""
            ),
        )


def test_local_audio_checks_destination_before_starting_tinyasr(tmp_path, monkeypatch):
    source = tmp_path / "customer-call.wav"
    source.write_bytes(b"audio")
    output = tmp_path / "unusable" / "voice.duckdb"
    monkeypatch.setattr("spa.voc.audio.shutil.which", lambda _: "/usr/local/bin/tinyasr")

    def reject_destination(*args, **kwargs):
        raise PermissionError("destination is not writable")

    monkeypatch.setattr("spa.voc.audio.tempfile.NamedTemporaryFile", reject_destination)

    with pytest.raises(RuntimeError, match="cannot use the destination folder"):
        transcribe_local_audio(
            source,
            output,
            topic="billing",
            contact_date=date(2026, 12, 1),
            model="en",
            runner=lambda *args, **kwargs: pytest.fail(
                "must validate destination before transcription"
            ),
        )

    assert not output.exists()


def test_local_audio_reports_database_write_failures_without_raw_error(tmp_path, monkeypatch):
    source = tmp_path / "customer-call.wav"
    source.write_bytes(b"audio")
    output = tmp_path / "voice.duckdb"
    monkeypatch.setattr("spa.voc.audio.shutil.which", lambda _: "/usr/local/bin/tinyasr")

    def fail_database_connect(*_args, **_kwargs):
        raise duckdb.IOException("private path detail")

    monkeypatch.setattr("spa.voc.audio.duckdb.connect", fail_database_connect)

    with pytest.raises(RuntimeError, match="could not write the VOC database") as error:
        transcribe_local_audio(
            source,
            output,
            topic="billing",
            contact_date=date(2026, 12, 1),
            model="en",
            runner=lambda command, **kwargs: subprocess.CompletedProcess(
                command, 0, stdout=json.dumps({"text": "A local transcript."}), stderr=""
            ),
        )

    assert "private path detail" not in str(error.value)
    assert not output.exists()


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def voc_db(tmp_path_factory) -> Path:
    db = tmp_path_factory.mktemp("voc") / "acme.duckdb"
    write_warehouse(db)
    write_transcripts(db)
    return db


@pytest.fixture(scope="module")
def transcripts(voc_db) -> pd.DataFrame:
    return load_transcripts(voc_db)


@pytest.fixture(scope="module")
def index(transcripts) -> TfidfIndex:
    return TfidfIndex.build(transcripts)


def test_transcripts_consistent_with_contacts(voc_db, transcripts):
    con = duckdb.connect(str(voc_db), read_only=True)
    joined = con.execute("""
        SELECT COUNT(*) AS n,
               SUM(CASE WHEN t.topic = c.topic AND t.channel = c.channel
                        AND t.contact_date = c.contact_date THEN 1 ELSE 0 END) AS same,
               SUM(CASE WHEN c.is_test THEN 1 ELSE 0 END) AS test_rows
        FROM transcripts t JOIN contacts c USING (contact_id)
    """).fetchone()
    con.close()
    assert joined[0] == len(transcripts) > 5000
    assert joined[1] == joined[0] and joined[2] == 0
    known = {fp for fps in FRICTION_POINTS.values() for fp in fps} | {"service_outage"}
    assert set(transcripts["friction_point"]) <= known
    unresolved = transcripts[~transcripts["resolved"]]
    assert unresolved["transcript"].str.contains("still").mean() > 0.6
    transferred = transcripts[transcripts["transferred"]]
    assert transferred["transcript"].str.contains("specialist").all()


def test_transcripts_are_deterministic(voc_db):
    con = duckdb.connect(str(voc_db), read_only=True)
    contacts = con.execute("SELECT * FROM contacts").fetchdf()
    con.close()
    a = build_transcripts(contacts, TranscriptConfig(sample_rate=0.02))
    b = build_transcripts(contacts, TranscriptConfig(sample_rate=0.02))
    pd.testing.assert_frame_equal(a, b)


def test_write_transcripts_errors(tmp_path):
    with pytest.raises(FileNotFoundError):
        write_transcripts(tmp_path / "missing.duckdb")
    empty = tmp_path / "empty.duckdb"
    duckdb.connect(str(empty)).close()
    with pytest.raises(RuntimeError, match="contacts"):
        write_transcripts(empty)
    with pytest.raises(RuntimeError, match="transcripts"):
        load_transcripts(empty)


def test_load_transcripts_includes_the_full_end_day_for_timestamp_columns(tmp_path):
    db = tmp_path / "timestamp-transcripts.duckdb"
    con = duckdb.connect(str(db))
    con.execute(
        "CREATE TABLE transcripts ("
        "contact_id INTEGER, contact_date TIMESTAMP, topic VARCHAR, transcript VARCHAR)"
    )
    con.executemany(
        "INSERT INTO transcripts VALUES (?, ?, ?, ?)",
        [
            (1, "2025-04-30 00:00:00", "billing", "midnight"),
            (2, "2025-04-30 15:30:00", "billing", "afternoon"),
            (3, "2025-05-01 00:00:00", "billing", "next day"),
        ],
    )
    con.close()

    result = load_transcripts(db, start="2025-04-30", end="2025-04-30")

    assert result["contact_id"].tolist() == [1, 2]
    assert result["transcript"].tolist() == ["midnight", "afternoon"]


def test_tokenize():
    assert tokenize("Charged twice!", bigrams=False) == ["charg", "twice"]
    assert "charg_twice" in tokenize("charged twice")


@pytest.mark.parametrize(
    ("query", "friction_point"),
    [
        ("I was billed two times on my card", "double_charge"),
        ("password reset link expired", "password_reset"),
        ("export to csv is not working", "export_failure"),
        ("cannot log in, server error on sign in page", "service_outage"),
        ("we are closing the company", "business_closed"),
    ],
)
def test_search_returns_relevant_transcripts(index, query, friction_point):
    hits = index.search(query, k=10)
    assert len(hits) == 10
    share = sum(h.friction_point == friction_point for h in hits) / len(hits)
    assert share >= 0.8, [h.friction_point for h in hits]
    assert hits[0].score >= hits[-1].score > 0


def test_search_filters_and_encode(index):
    hits = index.search("refund", k=5, topic="cancel")
    assert all(h.topic == "cancel" for h in hits)
    dated = index.search("charged twice", k=20, start="2025-06-01", end="2025-06-30")
    assert all(
        pd.Timestamp("2025-06-01") <= pd.Timestamp(h.contact_date) <= pd.Timestamp("2025-06-30")
        for h in dated
    )
    vec = index.encode("charged twice")
    assert vec and abs(sum(v * v for v in vec.values()) - 1) < 1e-9
    assert index.search("zzzz qqqq", k=5) == []


def test_hybrid_search_fuses_sparse_and_dense_ranks_deterministically(transcripts):
    lexical = TfidfIndex.build(transcripts.head(3))
    semantic = EmbeddingIndex(lexical.meta.copy(), np.ones((3, 2), dtype=np.float32))
    first, second, third = lexical.meta["contact_id"].tolist()

    def hit(contact_id: int, score: float) -> SearchHit:
        row = lexical.meta.loc[lexical.meta["contact_id"] == contact_id].iloc[0]
        return SearchHit(
            contact_id,
            score,
            row["topic"],
            row.get("friction_point"),
            row["contact_date"],
            row["transcript"],
        )

    lexical.search = lambda *args, **kwargs: [hit(first, 0.9), hit(second, 0.8), hit(second, 0.7)]
    semantic.search = lambda *args, **kwargs: [hit(second, 0.95), hit(third, 0.8)]
    hybrid = HybridIndex(lexical, semantic)

    results = hybrid.search("paraphrase", k=3)

    assert [result.contact_id for result in results] == [second, first, third]
    assert results[0].score == pytest.approx(1 / 62 + 1 / 61)
    assert results[1].score == pytest.approx(1 / 61)
    assert results[2].score == pytest.approx(1 / 62)
    assert results[0].text == hit(second, 0).text


def test_hybrid_search_applies_same_filters_and_candidate_depth(monkeypatch, transcripts):
    lexical = TfidfIndex.build(transcripts.head(3))
    semantic = EmbeddingIndex(lexical.meta.copy(), np.ones((3, 2), dtype=np.float32))
    calls = []

    def search(*args, **kwargs):
        calls.append((args, kwargs))
        return []

    monkeypatch.setattr(lexical, "search", search)
    monkeypatch.setattr(semantic, "search", search)

    HybridIndex(lexical, semantic).search("refund", k=4, topic="billing", start="2025-01-01")

    assert len(calls) == 2
    for args, kwargs in calls:
        assert args[1] == 20
        assert kwargs == {"topic": "billing", "start": "2025-01-01", "end": None}


def test_hybrid_index_rejects_misaligned_corpora(transcripts):
    lexical = TfidfIndex.build(transcripts.head(3))
    other_meta = lexical.meta.copy()
    other_meta.loc[0, "transcript"] = "different corpus row"
    semantic = EmbeddingIndex(other_meta, np.ones((3, 2), dtype=np.float32))

    with pytest.raises(ValueError, match="same rows and metadata"):
        HybridIndex(lexical, semantic)


def test_hybrid_index_round_trip_preserves_components_and_search(transcripts, tmp_path):
    lexical = TfidfIndex.build(transcripts.head(3))
    vectors = np.array([[1, 0], [0, 1], [0.8, 0.6]], dtype=np.float32)

    class FixedEncoder:
        def encode(self, _texts, **_kwargs):
            return np.array([[1, 0]], dtype=np.float32)

    semantic = EmbeddingIndex(lexical.meta.copy(), vectors, "local-test-model")
    semantic._model = FixedEncoder()
    index = HybridIndex(lexical, semantic, rrf_constant=12, candidate_multiplier=3)
    path = index.save(tmp_path / "hybrid.npz")

    loaded = load_index(path)

    assert isinstance(loaded, HybridIndex)
    assert loaded.rrf_constant == 12
    assert loaded.candidate_multiplier == 3
    assert loaded.semantic.model_name == "local-test-model"
    np.testing.assert_array_equal(loaded.semantic.vectors, vectors)
    loaded.semantic._model = FixedEncoder()
    original_hits = index.search("charged twice", k=3)
    loaded_hits = loaded.search("charged twice", k=3)
    assert [hit.contact_id for hit in loaded_hits] == [hit.contact_id for hit in original_hits]
    assert [hit.score for hit in loaded_hits] == pytest.approx([hit.score for hit in original_hits])


def test_hybrid_index_rejects_bad_embedding_shape(transcripts):
    lexical = TfidfIndex.build(transcripts.head(3))
    semantic = EmbeddingIndex(lexical.meta.copy(), np.ones((2, 2), dtype=np.float32))

    with pytest.raises(ValueError, match="one row per hybrid index record"):
        HybridIndex(lexical, semantic)


@pytest.mark.parametrize("kwargs", [{"rrf_constant": 0}, {"candidate_multiplier": 0}])
def test_hybrid_index_rejects_invalid_fusion_settings(transcripts, kwargs):
    lexical = TfidfIndex.build(transcripts.head(3))
    semantic = EmbeddingIndex(lexical.meta.copy(), np.ones((3, 2), dtype=np.float32))

    with pytest.raises(ValueError):
        HybridIndex(lexical, semantic, **kwargs)


def test_index_round_trip(index, tmp_path):
    path = index.save(tmp_path / "idx.npz")
    assert path == tmp_path / "idx.npz"
    again = load_index(path)
    assert len(again) == len(index)
    assert (
        again.search("account locked", k=3)[0].contact_id
        == index.search("account locked", k=3)[0].contact_id
    )
    pd.testing.assert_frame_equal(again.meta, index.meta, check_dtype=False)
    assert again.search("refund", k=5, start="2025-06-01") == index.search(
        "refund", k=5, start="2025-06-01"
    )


def test_index_loading_never_unpickles(tmp_path):
    import pickle

    class Boom:
        def __reduce__(self):
            return (exec, ("raise SystemExit('pickle payload ran')",))

    bad = tmp_path / "evil.npz"
    bad.write_bytes(pickle.dumps(Boom()))
    with pytest.raises(TypeError, match="VOC index"):
        load_index(bad)
    obj = tmp_path / "obj.npz"
    with obj.open("wb") as fh:
        np.savez(fh, header=np.array([Boom()], dtype=object))
    with pytest.raises(TypeError, match="VOC index"):
        load_index(obj)


def test_no_pickle_in_the_package():
    import spa

    root = Path(spa.__file__).parent
    offenders = [
        str(p.relative_to(root))
        for p in root.rglob("*.py")
        if re.search(r"^\s*(import pickle|from pickle )", p.read_text(), re.M)
    ]
    assert offenders == []


def test_embedding_backend_optional(transcripts):
    if has_module("sentence_transformers"):
        pytest.skip("embedding model download not exercised in unit tests")
    with pytest.raises(MissingDependency, match="sentence_transformers"):
        EmbeddingIndex.build(transcripts.head(5))
    with pytest.raises(ValueError):
        build_index(transcripts.head(5), backend="nope")  # type: ignore[arg-type]


def test_topic_counts_and_trending_find_outage(transcripts):
    weekly = topic_counts(transcripts, grain="W")
    assert (weekly.index.day_of_week == 6).all()  # Sunday week starts
    assert weekly.sum().sum() == len(transcripts)
    shares = topic_counts(transcripts, grain="M", share=True)
    assert shares.sum(axis=1).to_numpy() == pytest.approx(1.0)
    t = detect_trending(transcripts, by="topic", current_period="2025-10-05")
    top = t.iloc[0]
    assert top["value"] == "login" and top["trending"] and top["lift"] > 2
    midweek = detect_trending(transcripts, by="topic", current_period="2025-10-08")
    pd.testing.assert_frame_equal(midweek, t)
    weekly_timestamp = detect_trending(
        transcripts, by="topic", current_period=pd.Timestamp("2025-10-08 12:00")
    )
    pd.testing.assert_frame_equal(weekly_timestamp, t)
    daily_start = detect_trending(transcripts, by="topic", grain="D", current_period="2025-10-08")
    daily_timestamp = detect_trending(
        transcripts, by="topic", grain="D", current_period=pd.Timestamp("2025-10-08 12:00")
    )
    pd.testing.assert_frame_equal(daily_timestamp, daily_start)
    monthly_start = detect_trending(transcripts, by="topic", grain="M", current_period="2025-10-01")
    midmonth = detect_trending(transcripts, by="topic", grain="M", current_period="2025-10-17")
    pd.testing.assert_frame_equal(midmonth, monthly_start)
    monthly_timestamp = detect_trending(
        transcripts, by="topic", grain="M", current_period=pd.Timestamp("2025-10-17 12:00")
    )
    pd.testing.assert_frame_equal(monthly_timestamp, monthly_start)
    quiet = detect_trending(transcripts, by="topic", current_period="2025-06-01")
    assert not quiet["trending"].any()


def test_detect_trending_aligns_current_period_to_date_column_timezone():
    dates = pd.date_range("2025-09-01", "2025-10-31", freq="D")
    naive = pd.DataFrame(
        {"contact_date": dates, "topic": ["login" if d.month == 10 else "other" for d in dates]}
    )
    naive_daily = detect_trending(naive, grain="D", current_period="2025-10-08")
    aware_cutoff_daily = detect_trending(
        naive, grain="D", current_period=pd.Timestamp("2025-10-08T20:00:00-07:00")
    )
    pd.testing.assert_frame_equal(aware_cutoff_daily, naive_daily)

    aware = naive.copy()
    aware["contact_date"] = aware["contact_date"].dt.tz_localize("America/Los_Angeles")
    local_week = detect_trending(aware, grain="W", current_period="2025-10-04")
    utc_cutoff_week = detect_trending(aware, grain="W", current_period="2025-10-05T00:30:00+00:00")
    pd.testing.assert_frame_equal(utc_cutoff_week, local_week)


def test_friction_monitor_flags_outage_only_during_window(transcripts):
    during = monitor_friction(transcripts, as_of="2025-10-12")
    first = during[0]
    assert first.friction_point == "service_outage" and first.status == "emerging"
    assert first.topic == "login" and first.recent_count > 50
    assert any("login" in p or "sign" in p for p in first.key_phrases)
    before = monitor_friction(transcripts, as_of="2025-09-15")
    assert all(s.status not in ("emerging", "elevated") for s in before)
    with pytest.raises(KeyError):
        monitor_friction(transcripts.drop(columns="friction_point"))


def test_voc_query_cli(voc_db, capsys):
    cli = _load_script("voc_query")
    assert cli.main(["--db", str(voc_db), "--health-check"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ready"] and report["checks"]["transcripts_rows"] > 0
    assert cli.main(["--db", str(voc_db), "search", "charged twice", "-k", "3", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 3 and rows[0]["friction_point"] == "double_charge"
    assert cli.main(["search", "--db", str(voc_db), "account locked", "-k", "2"]) == 0
    assert "account_locked" in capsys.readouterr().out
    assert cli.main(["--db", str(voc_db), "encode", "charged twice"]) == 0
    assert "charg" in json.loads(capsys.readouterr().out)
    assert cli.main(["--db", str(voc_db), "trending", "--json"]) == 0
    assert cli.main(["--db", str(voc_db), "friction", "--as-of", "2025-10-12", "--json"]) == 0
    out = capsys.readouterr().out
    assert "service_outage" in out
    missing = str(voc_db.parent / "nope.duckdb")
    assert cli.main(["--db", missing, "--health-check"]) == 1
    capsys.readouterr()
    assert cli.main(["--db", missing, "search", "x y z"]) == 1


def test_hybrid_cli_requires_local_embedding_extra_and_parses_backend(voc_db, monkeypatch):
    cli = _load_script("voc_query")
    args = cli.build_parser().parse_args(["search", "password reset", "--backend", "hybrid"])
    assert args.backend == "hybrid"

    monkeypatch.setattr(cli, "has_module", lambda _name: False)
    unavailable = cli.health_check(str(voc_db), "hybrid")
    assert not unavailable["ready"]
    assert "--embeddings" in unavailable["fix"]

    monkeypatch.setattr(cli, "has_module", lambda _name: True)
    available = cli.health_check(str(voc_db), "hybrid")
    assert available["ready"]


def test_voc_health_check_does_not_expose_database_exception_text(voc_db, monkeypatch):
    cli = _load_script("voc_query")
    from spa.voc import store

    sensitive_fixture = "synthetic-db-password-do-not-print"

    def fail_to_load(*_args, **_kwargs):
        raise RuntimeError(f"connection rejected; password={sensitive_fixture}")

    monkeypatch.setattr(store, "load_transcripts", fail_to_load)
    report = cli.health_check(str(voc_db), "tfidf")

    assert report["checks"]["transcripts_error"] == "RuntimeError"
    assert sensitive_fixture not in json.dumps(report)


def test_generate_friction_point_drafts(voc_db, tmp_path, capsys):
    gen = _load_script("generate_friction_point_nodes")
    out = tmp_path / "staged"
    assert (
        gen.main(["--db", str(voc_db), "--as-of", "2025-10-12", "--top", "2", "--out", str(out)])
        == 0
    )
    files = sorted(out.glob("*.md"))
    assert (out / "fp-service-outage.md") in files and len(files) >= 2
    text = (out / "fp-service-outage.md").read_text()
    meta = yaml.safe_load(text.split("---")[1])
    assert meta["type"] == "reference" and meta["reference_kind"] == "friction-point"
    assert meta["staging"]["change_type"] == "new"
    assert meta["staging"]["target_node"] == "reference/friction-points/fp-service-outage.md"
    assert meta["id"] == "fp-service-outage"
    assert "## Purpose" in text
    assert gen.main(["--db", str(voc_db), "--dry-run", "--out", str(tmp_path / "dry")]) == 0
    assert not (tmp_path / "dry").exists()


def test_detect_trending_defaults_to_the_last_complete_week():
    """Data end on Wednesday 2025-10-15: the week starting 2025-10-12 has three days in it and
    looks like a drop; the default must be the last complete week, 2025-10-05."""
    days = pd.date_range("2025-08-04", "2025-10-15", freq="D")
    df = pd.DataFrame({"contact_date": days.repeat(20), "topic": "billing"})
    default = detect_trending(df, by="topic")
    explicit = detect_trending(df, by="topic", current_period="2025-10-05")
    pd.testing.assert_frame_equal(default, explicit)
    assert default.loc[0, "current"] == 140
