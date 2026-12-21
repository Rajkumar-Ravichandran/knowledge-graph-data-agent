# Quickstart for the next agent

You received a **zip of the public Acme Support data-agent template**. This repo is a
**mock business** (fictional support operation). All numbers must come from the warehouse
via `spa` commands, not from memory. There is **no live company data**, no cloud warehouse,
and no credentials.

Read this file first, then `AGENTS.md` (routing rules) and `skills/kg-resolver/SKILL.md`
(resolver gate).

---

## 1. Unpack and one-time setup

**Prerequisites:** Python **3.13–3.15**, `make`, and a shell.

```bash
unzip service_performance_data_agent_public-0.1.0.zip
cd service_performance_data_agent_public

# Editable install is required so Python can see knowledge_graph/
python3.15 --version                  # Confirm the current default interpreter.
make setup                            # Use Python 3.15; pass PYTHON=python3.13 or python3.14 to select another.
make setup PYTHON=python3             # Use this alias only when it resolves to Python 3.13–3.15.

# Synthetic warehouse + transcripts (writes outside the repo)
.venv/bin/spa data generate           # default: ~/.spa/demo/acme.duckdb

# Optional: prove the install (about one minute)
make check
```

**Paths agents should know**

| Variable | Default | Purpose |
|----------|---------|---------|
| `SPA_HOME` | `~/.spa` | Demo DB, cache, eval scorecards, outputs |
| `SPA_KG_ROOT` | `<repo>/knowledge_graph` | Override only if you fork the KG |

Use the venv for every command: `.venv/bin/spa …` or `source .venv/bin/activate`.

**Health check**

```bash
.venv/bin/spa doctor
.venv/bin/spa kg validate --strict
```

`doctor` must **not** report "0 nodes loaded". If it does, reinstall with
`pip install -e '.[dev]'`.

---

## 2. How to answer any mock business question

Follow this order **every time**. Skipping the resolver is how agents invent filters and
wrong date windows.

### Step A — Resolve (mandatory gate)

```bash
mkdir -p /tmp/spa-session
.venv/bin/spa kg resolve "YOUR QUESTION HERE" --out /tmp/spa-session/kg_resolution.md
```

Read `/tmp/spa-session/kg_resolution.md`. It gives:

- `tier` (1–4) and which **skills** to load
- **metrics**, **segments**, **filters**, **dimensions**
- **start** / **end** dates (and comparison window if any)
- **tables**, mandatory filters (e.g. `is_test = FALSE`), joins, caveats

If `needs_clarification` is non-empty, **ask the user**; do not guess.

**Search the KG for unknown terms**

```bash
grep -rniw "TERM" knowledge_graph/ --include='*.md'
```

Do **not** open `~/.spa/demo/ground_truth.json` (eval answer key).

### Step B — Query or metric pull

**Tier 1 (definition):** answer from KG nodes; no SQL.

**Tier 2+ (numbers):**

```bash
# Generated SQL from the graph (preferred)
.venv/bin/spa metric fcr_rate --start 2025-08-01 --end 2025-08-31 --show-sql
.venv/bin/spa metric fcr_rate --start 2025-08-01 --end 2025-08-31

# Or SQL that matches the resolution artifact (contract-enforced)
.venv/bin/spa sql "SELECT …"
```

Every query must include documented mandatory filters (usually `contacts.is_test = FALSE`).

### Step C — “Why / what drove” (Tier 3+)

```bash
.venv/bin/spa rca fcr_rate \
  --baseline 2025-07-21:2025-08-03 \
  --current 2025-08-04:2025-08-17 \
  --out /tmp/spa-session/rca.md
```

### Step D — Written deliverable (L1 gate)

Before you give the user a report with numbers:

```bash
.venv/bin/spa judge /tmp/spa-session/rca.md
```

Exit code **0** means PASS. Fix FAIL items; do not hand-wave.

### Calendar

Weeks are **Sunday through Saturday** (`operating-calendar` in the KG). Use resolved
windows; do not invent ISO Monday weeks.

### Tier 4 (significance or causal)

1. Resolve; confirm the artifact lists **Methodology (Tier 4)**.
2. Read `knowledge_graph/methodology/analytical/causal-dag.md` (confounders + mediators).
3. Write `modeling_brief.md`; get explicit user confirmation.
4. Use skills `stats` (is the move real? forecast?) or `causal` (DiD, PSM, …).
5. Append results to the DAG **Evidence Log** via `contribute` (never rewrite old log rows).

Workflow table: `knowledge_graph/methodology/analysis-patterns/causal-analysis-workflow.md`.

---

## 3. Example mock questions (copy-paste)

These match the **demo data** and eval golden set. After `spa data generate`, they should
return real rows.

| Question | Typical tier | Commands |
|----------|--------------|----------|
| What is FCR? | 1 | `spa kg resolve` → read metric node / resolution |
| FCR for partner_b in August 2025 | 2 | resolve → `spa metric fcr_rate --start 2025-08-01 --end 2025-08-31 --segment outsourced` |
| Weekly contact volume in October 2025 | 2 | resolve → `spa metric contact_volume … --grain week` or SQL from resolution |
| Why did FCR drop between 2025-08-04 and 2025-08-17? | 3 | resolve → `spa rca fcr_rate --baseline … --current …` |
| Is the August 2025 FCR change significant? | 4 | resolve → read `causal-dag` → `stats` after confirmed brief |
| Did the staffing change cause the August FCR drop? | 4 | resolve → `causal` + `ModelingBrief.confirm()` |
| How many contacts by topic in the week of 2025-10-06? | 2 | resolve (window snaps to Sun–Sat) → SQL with `topic` breakdown |
| AHT by channel in 2025 | 2 | `spa metric aht_minutes --by channel --start 2025-01-01 --end 2025-12-31` |

**Planted demo stories** (for RCA / VOC practice):

- FCR drop **2025-08-04 → 2025-08-17** (partner B + chat mix)
- Login **volume spike** around **2025-10-06** week
- CSAT **gap** in December 2025 (survey ingestion incident in KG)

---

## 4. If you are Cursor or Claude Code

1. Read **`AGENTS.md`** (tiers, policies, skill table).
2. On every data question, run **`kg-resolver`** first (`skills/kg-resolver/SKILL.md`).
3. Repo hooks: **`.claude/settings.json`** (clone) or install the **`plugin/`** bundle
   (`PLUGINS.md`).
4. Cursor rules: **`.cursor/rules/data-agent.mdc`** points at the same routing core.

**Subagents**

- `agents/analyst.md` — parallel metric pulls and RCA sections (Tier 3).
- `agents/specialist.md` — Tier 4 stats/causal (after a Modeling Brief).

---

## 5. Skills map (what to open)

| User intent | Skill file |
|-------------|------------|
| Any data question | `skills/kg-resolver/SKILL.md` |
| SQL / ad hoc pulls | `skills/sql/SKILL.md` |
| Metric definitions & pulls | `skills/metrics/SKILL.md` |
| Why / drivers | `skills/rca/SKILL.md` |
| Multi-part analysis | `skills/orchestration/SKILL.md` |
| Before shipping text | `skills/judge/SKILL.md` |
| Learn an analytics concept | `skills/analyst-coach/SKILL.md` |
| VOC / transcripts | `skills/voc/SKILL.md` |
| New company domain | `skills/new-domain/SKILL.md` |

---

## 6. Verify your harness

```bash
.venv/bin/spa eval                    # golden SQL vs demo DB (17 prompts)
.venv/bin/spa eval-agent              # resolver + SQL + RCA suites
```

Both should pass after a fresh `spa data generate`.

---

## 7. Troubleshooting

| Symptom | Fix |
|---------|-----|
| `0 nodes` / empty KG | `pip install -e '.[dev]'` from repo root |
| No such table / empty DB | `spa data generate` |
| Query rejected (contract) | Re-read resolution; add mandatory filters from table nodes |
| Judge FAIL | Numbers/directions in prose must match `spa rca --out` / SQL results |
| `module not found` for stats/VOC/MCP | `pip install -e '.[stats]'` or `.[voc,mcp,graph]` |

More detail: `docs/TROUBLESHOOTING.md`, `docs/ONBOARDING.md`, `docs/ARCHITECTURE.md`.

---

## 8. What you must not do

- Run **mutating SQL** (`DELETE`, `INSERT`, …) against the demo DB (hooks and executor block it).
- **Guess** metric formulas, filters, or date windows — use the resolver artifact.
- **Stage KG changes** without human review (`spa kg review`); never edit production nodes in place.
- Treat this template as a **real production warehouse** — it is **Acme Support** fiction only.

When in doubt: `spa kg resolve` → read the artifact → `spa metric` / `spa sql` / `spa rca` →
`spa judge` on anything you write for the user.
