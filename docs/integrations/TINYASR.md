# Local audio transcription with TinyASR

This optional workflow turns one local audio recording into a separate DuckDB transcript
corpus. The existing VOC search command can query that corpus. The audio file is not copied
into the database. Review the draft transcript before you use it for analysis.

## Install and prepare

Install the TinyASR command-line package in a separate environment. The Python package
requires Python 3.12 or newer. Download the chosen model to its verified local cache by
running TinyASR once while online. Then use the same model ID below. The Knowledge Graph
Data Agent does not install TinyASR or download model files.

TinyASR's PyPI command package is licensed GPL-3.0-or-later. Review that license before
installing it. TinyASR's upstream Rust repository reports Apache-2.0 for its source and
models; the PyPI wrapper has a separate license.

## Transcribe

```bash
spa voc transcribe ./recording.wav \
  --topic billing \
  --date 2026-12-01 \
  --model en \
  --out ./private-voc.duckdb
```

The command uses TinyASR's `--offline` mode. It fails if the model is not already cached,
if the transcript is empty, or if the destination file already exists. It does not print
transcript text to the terminal. Keep the resulting DuckDB file private because it contains
customer speech as text.

## Search

```bash
python scripts/voc_query.py --db ./private-voc.duckdb --backend tfidf search "refund delay"
```

This corpus contains the topic and date supplied by the user. It does not infer friction
labels, resolution status, or transfer status. Do not use friction monitoring on this
single-recording corpus. Transcription errors can change search results; check the text
against the audio before making decisions.

## Scope

TinyASR supports many audio formats and languages, but accuracy varies by language and
recording conditions. Use trusted local audio and models. The adapter runs a local process,
sets offline mode, and does not send audio to a cloud service. Model accuracy and speaker
identity are not independently verified by this project.
