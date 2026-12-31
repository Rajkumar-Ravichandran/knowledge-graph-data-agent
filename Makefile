PYTHON ?= python3.15
PY ?= .venv/bin/python

.PHONY: setup data lint test kg scan eval plugin-parity skill-security codex-skills codex-plugin codex-plugin-check publish-check skillevaluator-catalog skillevaluator-compose autofa-compose discover-stack-sketch check

setup:
	@"$(PYTHON)" -c 'import sys; raise SystemExit(0 if (3, 13) <= sys.version_info[:2] < (3, 16) else 1)' || { echo "error: setup needs Python 3.13–3.15 (set PYTHON=...)" >&2; exit 1; }
	@target_version=$$("$(PYTHON)" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")'); \
	current_version=""; \
	if [ -x .venv/bin/python ]; then current_version=$$(.venv/bin/python -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || true); fi; \
	if [ "$$current_version" != "$$target_version" ]; then \
		echo "Creating .venv with Python $$target_version"; \
		"$(PYTHON)" -m venv --clear .venv; \
	else \
		"$(PYTHON)" -m venv .venv; \
	fi
	$(PY) -m pip install -q --upgrade pip
	$(PY) -m pip install -q -e '.[dev]'

data:
	$(PY) -m spa.cli data generate

lint:
	$(PY) -m ruff check .
	$(PY) -m ruff format --check .

test:
	$(PY) -m pytest -q

kg:
	$(PY) -m spa.cli kg validate --strict

scan:
	$(PY) -m spa.cli scan

eval: data
	$(PY) -m spa.cli eval --mode gold
	$(PY) -m spa.cli eval-agent

plugin-parity:
	$(PY) scripts/check_plugin_parity.py --strict

skill-security:
	$(PY) scripts/audit_agent_skills.py

codex-skills:
	$(PY) scripts/build_codex_skills.py --check

codex-plugin:
	$(PY) scripts/build_codex_plugin.py

codex-plugin-check:
	$(PY) scripts/build_codex_plugin.py --check

publish-check:
	$(PY) scripts/verify_publish_ready.py

skillevaluator-catalog:
	$(PY) -c "from eval.skillevaluator_catalog import assert_catalog_matches_disk; assert_catalog_matches_disk()"

autofa-compose:
	$(PY) eval/build_autofa_discover_export.py \
		--rows examples/skillevaluator/discover-rows-sketch.json \
		--export-id kga-skillevaluator-sketch \
		--out output/autofa-export.json
	$(PY) eval/compose_autofa_discover.py \
		--export output/autofa-export.json \
		--discover-out output/autofa-discover.json

skillevaluator-compose: skillevaluator-catalog
	$(PY) eval/run_skillevaluator_tier1_matrix.py --dry-run --out output/skillevaluator-rows.json
	$(PY) eval/compose_skillevaluator_discover.py \
		--rows output/skillevaluator-rows.json \
		--run-id local-dry \
		--portable-out output/skillevaluator-portable.json \
		--tracebench-discover-out output/skillevaluator-discover.json \
		--require-pass

discover-stack-sketch:
	$(PY) eval/compose_tier1_discover_stack.py \
		--rows examples/skillevaluator/discover-rows-sketch.json \
		--run-id local-sketch \
		--out-dir output/discover-stack \
		--tracebench-import

check: lint test kg scan eval plugin-parity codex-skills codex-plugin-check skillevaluator-compose autofa-compose discover-stack-sketch
