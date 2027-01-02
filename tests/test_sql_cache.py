import os
import stat

import pandas as pd
import pytest

from spa.sql import cache as cache_module
from spa.sql.cache import QueryCache, _key


@pytest.mark.parametrize("ttl_s", [-1, float("nan"), float("inf"), float("-inf"), 10**1000, True])
def test_cache_rejects_invalid_ttl(ttl_s):
    with pytest.raises(ValueError, match="ttl_s must be finite and non-negative"):
        QueryCache(ttl_s=ttl_s)


def test_key_ignores_whitespace_outside_literals():
    assert _key("SELECT  1\n FROM t;", "duckdb") == _key("SELECT 1 FROM t", "duckdb")


def test_key_keeps_literal_case_and_spacing():
    base = "SELECT COUNT(*) FROM contacts WHERE channel = 'chat'"
    assert _key(base, "duckdb") != _key(base.replace("'chat'", "'Chat'"), "duckdb")
    assert _key("SELECT 'a  b'", "duckdb") != _key("SELECT 'a b'", "duckdb")


def test_key_depends_on_backend():
    assert _key("SELECT 1", "duckdb") != _key("SELECT 1", "postgres")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT CURRENT_DATE",
        "SELECT now()",
        "SELECT random()",
        "SELECT current_user",
        "SELECT uuid()",
    ],
)
def test_volatile_queries_are_not_cached(tmp_path, sql):
    cache = QueryCache(root=tmp_path)
    frame = pd.DataFrame({"value": [1]})

    cache.put(sql, "duckdb", frame)

    assert cache.get(sql, "duckdb") is None
    assert not list(tmp_path.glob("*.json"))


def test_round_trip_and_clear(tmp_path):
    cache = QueryCache(root=tmp_path)
    df = pd.DataFrame({"n": [1, 2]})
    cache.put("SELECT n FROM t", "duckdb", df)
    assert cache.get("SELECT  n FROM t", "duckdb")["n"].tolist() == [1, 2]
    assert cache.get("SELECT n FROM t WHERE x = 'A'", "duckdb") is None
    assert cache.clear() == 1


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits are required")
def test_cache_data_is_owner_only_even_when_cache_directory_preexists(tmp_path):
    root = tmp_path / "queries"
    root.mkdir(mode=0o755)
    root.chmod(0o755)
    cache = QueryCache(root=root)

    cache.put("SELECT private_value FROM contacts", "duckdb", pd.DataFrame({"n": [1]}))

    entry = next(root.glob("*.json"))
    assert stat.S_IMODE(root.stat().st_mode) == 0o700
    assert stat.S_IMODE(entry.stat().st_mode) == 0o600


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits are required")
def test_read_restricts_permissions_on_legacy_cache_entry(tmp_path):
    cache = QueryCache(root=tmp_path)
    frame = pd.DataFrame({"n": [1]})
    cache.put("q", "duckdb", frame)
    entry = next(tmp_path.glob("*.json"))
    tmp_path.chmod(0o755)
    entry.chmod(0o644)

    pd.testing.assert_frame_equal(cache.get("q", "duckdb"), frame)

    assert stat.S_IMODE(tmp_path.stat().st_mode) == 0o700
    assert stat.S_IMODE(entry.stat().st_mode) == 0o600


@pytest.mark.skipif(
    not hasattr(os, "O_NOFOLLOW"),
    reason="opening entries without following symlinks requires POSIX",
)
def test_symlinked_cache_entry_is_not_read_or_chmodded(tmp_path):
    source = QueryCache(root=tmp_path / "source")
    frame = pd.DataFrame({"private_value": [42]})
    source.put("q", "duckdb", frame)
    source_entry = next(source.root.glob("*.json"))
    source_entry.chmod(0o644)
    original = source_entry.read_text()

    cache = QueryCache(root=tmp_path / "queries")
    cache.root.mkdir()
    entry = cache._path("q", "duckdb")
    entry.symlink_to(source_entry)

    assert cache.get("q", "duckdb") is None
    assert stat.S_IMODE(source_entry.stat().st_mode) == 0o644
    assert source_entry.read_text() == original


def test_symlinked_cache_root_is_not_read_written_or_cleared(tmp_path):
    target = tmp_path / "outside"
    target.mkdir()
    keep = target / "keep.json"
    keep.write_text("preserve")
    link = tmp_path / "queries"
    link.symlink_to(target, target_is_directory=True)
    cache = QueryCache(root=link)

    assert cache.get("q", "duckdb") is None
    cache.put("q", "duckdb", pd.DataFrame({"n": [1]}))

    assert cache.clear() == 0
    assert keep.read_text() == "preserve"
    assert list(target.glob("*.json")) == [keep]


def test_interval_column_is_not_cached_and_never_crashes(tmp_path):
    import duckdb

    cache = QueryCache(root=tmp_path)
    df = duckdb.connect().execute("SELECT INTERVAL 3 DAY AS i, 1 AS x").fetchdf()
    cache.put("q", "duckdb", df)
    assert cache.get("q", "duckdb") is None  # used to raise NotImplementedError on the hit
    assert not list(tmp_path.glob("*.json"))


def test_undecodable_entry_is_a_miss(tmp_path):
    import json

    cache = QueryCache(root=tmp_path)
    cache.put("q", "duckdb", pd.DataFrame({"n": [1]}))
    path = next(tmp_path.glob("*.json"))
    payload = json.loads(path.read_text())
    payload["table"] = payload["table"].replace('"integer"', '"duration"')
    path.write_text(json.dumps(payload))
    assert cache.get("q", "duckdb") is None


def test_cache_write_failure_is_a_miss(monkeypatch, tmp_path):
    cache = QueryCache(root=tmp_path)

    def fail_write(*args, **kwargs):
        raise OSError("cache volume is read-only")

    monkeypatch.setattr(cache_module, "_write_private_json", fail_write)

    cache.put("q", "duckdb", pd.DataFrame({"n": [1]}))

    assert cache.get("q", "duckdb") is None


def test_failed_cache_replacement_preserves_previous_entry(monkeypatch, tmp_path):
    cache = QueryCache(root=tmp_path)
    previous = pd.DataFrame({"n": [1]})
    cache.put("q", "duckdb", previous)

    def fail_after_partial_write(payload, stream):
        stream.write('{"partial":')
        raise OSError("simulated interrupted cache write")

    monkeypatch.setattr(cache_module.json, "dump", fail_after_partial_write)
    cache.put("q", "duckdb", pd.DataFrame({"n": [2]}))

    pd.testing.assert_frame_equal(cache.get("q", "duckdb"), previous)
    assert list(tmp_path.glob("*.tmp")) == []


def test_entry_removed_during_stat_is_a_miss(monkeypatch, tmp_path):
    cache = QueryCache(root=tmp_path)

    class RemovedEntry:
        def exists(self):
            return True

        def stat(self):
            raise FileNotFoundError("cache entry removed during lookup")

    monkeypatch.setattr(cache, "_path", lambda _sql, _backend: RemovedEntry())

    assert cache.get("q", "duckdb") is None


def test_integer_widths_are_restored(tmp_path):
    import numpy as np

    cache = QueryCache(root=tmp_path)
    df = pd.DataFrame(
        {
            "a": np.array([1, 2], dtype="int32"),
            "b": np.array([3, 4], dtype="uint8"),
            "f": [0.1, float("nan")],
        }
    )
    cache.put("q", "duckdb", df)
    got = cache.get("q", "duckdb")
    pd.testing.assert_frame_equal(got, df)


def test_frames_that_cannot_round_trip_are_skipped(tmp_path):
    import datetime as dt

    cache = QueryCache(root=tmp_path)
    cases = {
        "inf": pd.DataFrame({"x": [1.0, float("inf")]}),
        "time": pd.DataFrame({"t": [dt.time(9, 30), dt.time(17, 0)]}),
        "timedelta": pd.DataFrame({"d": pd.to_timedelta([1, 2], unit="D")}),
    }
    for sql, df in cases.items():
        cache.put(sql, "duckdb", df)
        assert cache.get(sql, "duckdb") is None, sql
