"""Import one local audio recording into an isolated VOC DuckDB corpus."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from datetime import date
from pathlib import Path

import duckdb


def transcribe_local_audio(
    audio_path: str | Path,
    database_path: str | Path,
    *,
    topic: str,
    contact_date: date,
    model: str,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    """Transcribe with the TinyASR CLI in offline mode and write a new VOC database.

    The destination must not exist. The source recording is read by TinyASR and is not copied.
    """
    source = Path(audio_path).expanduser()
    target = Path(database_path).expanduser()
    if not source.is_file():
        raise FileNotFoundError(f"audio file not found: {source}")
    if not topic.strip():
        raise ValueError("topic must not be empty")
    if not model.strip():
        raise ValueError("model must not be empty")
    if target.exists():
        raise FileExistsError(f"refusing to replace existing database: {target}")
    executable = shutil.which("tinyasr")
    if executable is None:
        raise RuntimeError("TinyASR CLI not found; install the tinyasr package first")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=target.parent, prefix=".spa-voc-write-check-", delete=True
        ):
            pass
    except OSError as exc:
        raise RuntimeError("cannot use the destination folder for the VOC database") from exc

    try:
        result = runner(
            [executable, "transcribe", str(source), "--model", model, "--json", "--offline"],
            check=False,
            capture_output=True,
            text=True,
            timeout=1800,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"could not run TinyASR: {type(exc).__name__}") from exc
    if result.returncode:
        # Do not echo model output, which can contain private transcript content.
        raise RuntimeError(f"TinyASR failed with exit code {result.returncode}")
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise ValueError("TinyASR did not return valid JSON") from exc
    transcript = payload.get("text") if isinstance(payload, dict) else None
    if not isinstance(transcript, str) or not transcript.strip():
        raise ValueError("TinyASR returned an empty transcript")

    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=target.parent, prefix=f".{target.name}.", suffix=".tmp", delete=False
        ) as temp:
            temp_path = Path(temp.name)
        temp_path.unlink()
        connection = duckdb.connect(str(temp_path))
        try:
            connection.execute(
                "CREATE TABLE transcripts (contact_id VARCHAR, contact_date DATE, topic VARCHAR, "
                "transcript VARCHAR, friction_point VARCHAR, resolved BOOLEAN, transferred BOOLEAN, "
                "transcription_model VARCHAR, source_name VARCHAR)"
            )
            connection.execute(
                "INSERT INTO transcripts VALUES (?, ?, ?, ?, NULL, NULL, NULL, ?, ?)",
                [source.stem, contact_date, topic.strip(), transcript.strip(), model, source.name],
            )
        finally:
            connection.close()
        # Hard-link creation is atomic and fails if another process created the target.
        os.link(temp_path, target)
    except FileExistsError:
        raise
    except (OSError, duckdb.Error) as exc:
        raise RuntimeError("could not write the VOC database") from exc
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return transcript.strip()
