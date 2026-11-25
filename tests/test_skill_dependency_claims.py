"""Every `spa` subcommand, repository path, module and slash command a skill names exists.

References that docs/MAINTAINER_SCOPE.md lists as planned work are *pending*: they skip with a
list rather than fail, so the suite stays green while other parts of the template are built.
Anything else that is missing fails.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


parity = _load("check_plugin_parity")
FILES = parity.reference_files(REPO)


@pytest.fixture(scope="module")
def results() -> dict[str, tuple[list[str], list[str]]]:
    out = {}
    for path in FILES:
        errors, pending, _ = parity.check_references(REPO, [path])
        out[path.relative_to(REPO).as_posix()] = (errors, pending)
    return out


@pytest.mark.parametrize("rel", [p.relative_to(REPO).as_posix() for p in FILES])
def test_references_resolve(results, rel):
    errors, _ = results[rel]
    assert errors == [], "\n".join(errors)


@pytest.mark.parametrize("rel", [p.relative_to(REPO).as_posix() for p in FILES])
def test_no_pending_references(results, rel):
    _, pending = results[rel]
    if pending:
        pytest.skip("pending on other work: " + "; ".join(pending))


def test_skills_use_real_cli_subcommands():
    cli = parity.Cli(REPO)
    top = cli.choices()
    if top is None:
        pytest.skip("spa CLI not available yet")
    for expected in ("sql", "metric", "rca", "judge", "kg"):
        assert expected in top, f"spa {expected} missing from the CLI"
    used = set()
    for path in FILES:
        for span in parity.code_spans(path.read_text("utf-8")):
            used.update(sub for sub, _ in parity.extract_cli(span))
    assert used, "no skill names a spa subcommand"
    assert used <= set(top), sorted(used - set(top))
