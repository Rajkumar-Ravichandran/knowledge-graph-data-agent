# LangExtract source-span checks

[Google LangExtract](https://github.com/google/langextract) produces structured extractions
with character intervals that point back to source text. KGA can check those intervals after
export, without installing LangExtract or calling a model.

## Export and check

Save the annotated documents to JSONL with LangExtract, then run:

```bash
spa evidence verify-langextract ./extraction_results.jsonl
spa evidence verify-langextract ./extraction_results.jsonl --require-all-grounded
spa evidence verify-langextract ./extraction_results.jsonl --json
```

The checker reads each JSONL record's `text`, `extractions`, `extraction_text`, and
`char_interval`. It checks offset types and bounds, then compares the exact Python string
slice `text[start_pos:end_pos]` with `extraction_text`. It supports multiple annotated
documents in one file. Null intervals count as ungrounded. They are allowed by default and
fail only with `--require-all-grounded`.
The input must be a regular file no larger than 100 MiB. Each JSONL record is limited to 25 MiB.
The checker rejects symlinks and verifies file identity when it opens the file.

The checker reads local files and does not send document text to a service. Its output does
not include source text or extracted values. Keep the LangExtract export private when its
embedded document text is private.

This is an integrity check for recorded spans. It does not check whether an extraction is
factually correct, whether the model found every relevant fact, or whether the document is
authentic. The interval is checked against the text in that same JSONL record. To prove that
the record matches a separately stored original, compare or hash those source files in your
own ingestion process.

The JSON report includes document, extraction, grounded, and ungrounded counts, plus safe
record locations for invalid intervals and text mismatches.
