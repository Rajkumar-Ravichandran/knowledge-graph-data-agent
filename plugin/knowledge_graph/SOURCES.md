# Knowledge sources

Where the facts in this knowledge graph come from. Nodes cite a source by its id (for example
"`src-generator`") in their `## Source` section or in a staged draft's `evidence`.
Run `spa kg provenance` to measure live-node citation coverage and check that every cited id is
listed here. Add `--details` to list nodes without citations and `--fail-missing` to make any
missing citation fail the audit. `tests/test_kg_content.py` also checks that cited `src-*` ids
are listed here.

Everything below describes the fictional Acme Support organisation. In a real deployment,
replace each entry with the real document, system or role, and keep the id stable.

## Data sources (verifiable by query)

| id | Source | What it establishes | How to re-verify |
|---|---|---|---|
| `src-generator` | `src/spa/data/generate.py` (seed 7) | Table shapes, literals, routing, planted events | Read the generator; `spa data generate` |
| `src-profiling` | Profiling queries against the demo warehouse, run 2026-11-24 | Every share, rate and count quoted in nodes | Re-run the node's sql-pattern; numbers are rounded to "about" |
| `src-warehouse-schema` | `core/tables/*` nodes (maintained by the core team) | Columns, mandatory filters, known literals | `spa kg drift` against the live schema |

## Organisational sources (fictional, not verifiable by query)

| id | Source | What it establishes | Owner role |
|---|---|---|---|
| `src-ops-interviews` | Interviews with support team leads | How routing, transfers and agent reviews work in practice | Support operations manager |
| `src-plan-policy` | Plan and entitlement policy page | What each plan is entitled to | Product marketing |
| `src-survey-vendor` | Survey tool configuration | Survey questions, timing, scales | Customer insights analyst |
| `src-finance-calendar` | Finance planning calendar | Fiscal year, week definition, planning cycle | Finance planning |
| `src-vendor-contracts` | Outsourcing contracts summary | Contract terms and contracted staffing shares | Vendor management |
| `src-cs-playbook` | Customer success playbook | Health score rules, outreach triggers | Customer success lead |
| `src-program-office` | Program charters (FCR uplift, AI assist) | Scope, rollout plans, success criteria | Program manager |
| `src-partner-team` | Sales partner team brief | Partner types and open questions | Partner team lead |
| `src-targets-plan` | Annual operating plan | Every value in `TARGETS.md` | Support finance partner |

## Rules

- Numbers in nodes come from `src-profiling` or `src-generator` only. Organisational sources
  supply definitions, policies and context, never metric values.
- When a source changes, update `last_verified` on every node that cites it.
- Run `spa kg source-impact <source-id>` first to list those live nodes and their current
  `last_verified` dates.
- External material that is not listed here follows `external-kb-policy`.
