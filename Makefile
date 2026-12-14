PYTHON ?= python3
PY ?= .venv/bin/python

.PHONY: setup data lint test kg scan eval plugin-parity codex-skills publish-check check

setup:
	$(PYTHON) -m venv .venv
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

codex-skills:
	$(PY) scripts/build_codex_skills.py --check

publish-check:
	$(PY) scripts/verify_publish_ready.py

check: lint test kg scan eval plugin-parity codex-skills
