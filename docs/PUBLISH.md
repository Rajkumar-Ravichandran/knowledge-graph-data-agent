# Publishing the public template

Use this checklist before the first push to a **public** remote. Maintainer planning files
(`PLAN.md`, `PARITY.md`) must not ship; they describe a private twin and internal layout.

## Pre-push

1. Run `python scripts/verify_publish_ready.py` (fails if maintainer files remain).
2. Run `make check` on a fresh virtual environment with a temp `SPA_HOME`.
3. Run `python scripts/scan_sensitive.py` and confirm **0** findings.
4. Optional: `SPA_INTERNAL_REF=~/private/repo python scripts/verify_no_verbatim_internal.py`.
5. Squash history to a single root commit with a neutral author and UTC timestamps
   (`bash scripts/squash_for_publish.sh` on a clean tree after step 1 passes).
6. Set your real git identity locally; the template uses placeholder commits only until then.

## After push

- Keep checks local. This repository does not use GitHub Actions. Run `make check` and
  `python scripts/scan_sensitive.py` before each push.
- Turn on dependency updates if you use `dependabot.yml`.
- Optional: generate `requirements.txt` from `pyproject.toml` for readers who prefer pip locks.
