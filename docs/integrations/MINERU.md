# MinerU local provenance check

MinerU can parse documents into structured JSON with zero-based source page indices and
per-page block indices. KGA can validate those identifiers without installing MinerU or
loading its models. The report also retains the source file type, producer version, parse tier,
and parse mode when MinerU supplies them. These values help compare document-ingestion runs;
they do not prove that OCR or layout recognition is correct. Parsed content stays out of the
validator report.

## Run it

Export Middle JSON with MinerU, then check the file locally:

```sh
mineru-kit parse report.pdf --format middle_json -o report.json
spa evidence verify-mineru report.json
spa evidence verify-mineru report.json --require-full-document
spa evidence verify-mineru report.json --json
```

The bundled example is offline and does not require MinerU:

```sh
spa evidence verify-mineru examples/mineru-middle-json-demo.json --require-full-document
```

The check requires `docvortex.middle` schema version `2.1`, a non-empty page list, valid
non-negative page and block indices, and unique page indices and per-page block indices. The
full-document option fails when the file does not explicitly mark `is_full_document` as true.
The report reads `metadata.file_suffix`, `metadata.producer.version`, and
`extensions.mineru.tier` and `extensions.mineru.parse_mode` when those fields contain bounded,
printable strings. Missing or unsafe optional values appear as `null` in JSON or `not reported`
in text output.
Input must be a regular file no larger than 100 MiB. The validator rejects symlinks and checks
that the file does not change while it opens it.
It can detect structural problems and partial-parse metadata. It cannot confirm that OCR or
layout recognition is correct, that a source document has no omitted pages when the flag is
wrong, or that extracted claims are true. Findings contain only error codes and page/block
indices. They do not contain document text or extracted values.

This check does not replace `spa evidence verify-langextract`, which validates exact text spans
for LangExtract JSONL records.

See the [MinerU output format](https://opendatalab.github.io/MinerU/reference/output_files/)
for the documented Middle JSON contract and source page indexing.
