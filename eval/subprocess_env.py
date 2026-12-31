"""Build small environments for local Python helper processes."""

from __future__ import annotations

import os
from pathlib import Path

_SAFE_HOST_KEYS = (
    "PATH",
    "HOME",
    "USERPROFILE",
    "TMPDIR",
    "TEMP",
    "TMP",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
)


def isolated_python_env(import_root: Path) -> dict[str, str]:
    """Keep basic process settings and one explicit import root; omit caller secrets."""
    env = {key: os.environ[key] for key in _SAFE_HOST_KEYS if key in os.environ}
    env["PYTHONPATH"] = str(import_root.resolve())
    return env
