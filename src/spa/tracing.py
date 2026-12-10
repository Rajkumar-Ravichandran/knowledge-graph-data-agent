"""Lightweight tracing of queries and analysis steps.

By default spans are appended as JSON lines to `$SPA_HOME/traces/<date>.jsonl` when
`$SPA_TRACE=1`, and are free otherwise. If OpenTelemetry is installed and `$SPA_TRACE=otel`,
spans go to the configured OTel exporter instead. SQL fingerprints are recorded; query text and
result rows never are.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import time
import uuid
from collections.abc import Iterator
from typing import Any

from spa.paths import spa_home


def _mode() -> str:
    return os.environ.get("SPA_TRACE", "").lower()


@contextlib.contextmanager
def span(name: str, **attrs: Any) -> Iterator[dict[str, Any]]:
    """Context manager; callers may add attributes to the yielded dict."""
    mode = _mode()
    record: dict[str, Any] = {"name": name, **attrs}
    if mode == "otel":
        try:
            from opentelemetry import trace  # optional dependency
        except ImportError:
            mode = "file"
        else:
            with trace.get_tracer("spa").start_as_current_span(name) as s:
                yield record
                for k, v in record.items():
                    if isinstance(v, str | int | float | bool):
                        s.set_attribute(f"spa.{k}", v)
            return
    if mode not in {"1", "true", "file"}:
        yield record
        return
    t0 = time.perf_counter()
    record["span_id"] = uuid.uuid4().hex[:16]
    record["start"] = dt.datetime.now(dt.UTC).isoformat(timespec="milliseconds")
    try:
        yield record
        record["status"] = "ok"
    except BaseException as e:
        record["status"] = f"error: {type(e).__name__}"
        raise
    finally:
        record["duration_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        path = spa_home() / "traces" / f"{dt.date.today().isoformat()}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, default=str) + "\n")
