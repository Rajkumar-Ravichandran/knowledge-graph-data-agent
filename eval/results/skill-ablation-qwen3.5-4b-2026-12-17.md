# Local SQL skill ablation result

This is one paired run of the local Knowledge Graph Data Agent benchmark. It compares the
installed `qwen3.5:4b` model with the existing prompt and with `skills/sql/SKILL.md` added as an
untrusted data field.

## Run record

| Field | Value |
|---|---|
| Run ID | `20261217T111509125099Z` |
| Model | `qwen3.5:4b` |
| Temperature | `0` |
| Thinking | disabled |
| Seed | not set |
| Prompts | 14 SQL golden prompts |
| Skill SHA-256 | `c4bc2857adfcca89aa77a664bf4d3a1cdf5173d03731f7985ee84646d46b40aa` |
| Golden file SHA-256 | `b789157cd8662b0db39ba9573b08bb57d05d094f32e54580b86851f5b2fd68c8` |

The model, resolver, synthetic warehouse, guarded SQL executor, scoring rules, and questions were
the same in both conditions. The run alternated which condition ran first by prompt. It used no
hosted model API and no API key. The full local answers and scorecards were written under
`$SPA_HOME/output/eval/skill-ablation/20261217T111509125099Z/` and are not committed because they
are run artifacts.

## Results

| Measure | Baseline prompt | SQL skill included |
|---|---:|---:|
| Passed | 3 / 14 | 6 / 14 |
| Pass rate | 21.4% | 42.9% |

There were 3 paired wins, 0 losses, and 11 ties. The pass-rate change was +21.4 percentage points.

The four `rca`-category rows below were tested as direct SQL-drafting prompts. This harness does
not give Ollama tools, so those cases did not call the repository's `spa rca` workflow. Their
0/4 result does not indicate that the deterministic RCA engine fails. The separate canonical
RCA suite passed 5/5 with `spa eval-agent --suites rca` on the same synthetic warehouse.

| Prompt | Category | Baseline | With skill | Outcome |
|---|---|---:|---:|---|
| `fcr_2025` | single metric | pass | pass | tie |
| `aht_2025` | single metric | pass | pass | tie |
| `csat_2025` | single metric | fail | pass | win |
| `nps_2025` | single metric | fail | fail | tie |
| `volume_2025_test_filter` | filter trap | fail | pass | win |
| `aht_by_channel` | segmented | fail | fail | tie |
| `csat_by_plan_tier` | segmented | fail | pass | win |
| `fcr_by_vendor` | segmented | pass | pass | tie |
| `chat_transfer_rate_literal` | literal trap | fail | fail | tie |
| `enterprise_customers_contacting` | fanout trap | fail | fail | tie |
| `rca_fcr_drop_august` | root-cause analysis | fail | fail | tie |
| `rca_volume_spike_october` | root-cause analysis | fail | fail | tie |
| `rca_aht_decline_mix` | root-cause analysis | fail | fail | tie |
| `rca_csat_missing_december` | root-cause analysis | fail | fail | tie |

## Interpretation

In this single run, the skill guidance helped with the CSAT formula, a test-contact filter, and a
segmented CSAT query. It did not improve the four root-cause prompts, the NPS formula, or the
fanout-trap query. The model passed fewer than half of the tested prompts with the skill included.
This is evidence that the guidance helps some basic SQL tasks, while larger query-planning limits
remain. It is not evidence that the skill improves all models or workloads.

This result is descriptive. It has 14 prompts, one model, one quantization, one run, and no fixed
random seed. It does not include a confidence interval or test skill discovery and routing in a
real skill host. Repeat runs and other installed models are needed before general claims. Do not
treat this result as a production-quality threshold. The separate RCA-suite pass rate measures
the deterministic tool path, not model or skill performance.
