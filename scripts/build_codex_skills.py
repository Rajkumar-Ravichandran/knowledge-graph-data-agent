#!/usr/bin/env python3
"""Build and verify the project-local Codex skill bundle from skills/ sources."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO / "skills"
DESTINATION = REPO / ".agents" / "skills"
MANIFEST = ".spa-skill-bundle.json"
NAME_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
EXCLUDED_PARTS = {"__pycache__", ".pytest_cache", ".ruff_cache", ".DS_Store"}


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _skills(source: Path) -> list[Path]:
    if source.is_symlink():
        raise ValueError(f"skills source directory cannot be a symlink: {source}")
    if not source.is_dir():
        raise ValueError(f"skills source directory does not exist: {source}")
    entries = sorted(source.iterdir())
    if any(path.is_symlink() and path.is_dir() for path in entries):
        linked = next(path for path in entries if path.is_symlink() and path.is_dir())
        raise ValueError(f"skill directory cannot be a symlink: {linked}")
    skills = [path for path in entries if path.is_dir()]
    if not skills:
        raise ValueError(f"no skill directories found in {source}")
    for skill in skills:
        manifest = skill / "SKILL.md"
        if not manifest.is_file():
            raise ValueError(f"skill {skill.name!r} is missing SKILL.md")
        content = manifest.read_text(encoding="utf-8")
        if not content.startswith("---\n"):
            raise ValueError(f"{manifest} must start with YAML front matter")
        _, _, rest = content.partition("---\n")
        header, separator, _ = rest.partition("\n---\n")
        if not separator:
            raise ValueError(f"{manifest} has unterminated YAML front matter")
        metadata = yaml.safe_load(header)
        if not isinstance(metadata, dict):
            raise ValueError(f"{manifest} front matter must be a YAML object")
        name = metadata.get("name")
        description = metadata.get("description")
        if not isinstance(name, str) or not NAME_PATTERN.fullmatch(name) or name != skill.name:
            raise ValueError(f"{manifest} name must be a valid skill name matching its directory")
        if not isinstance(description, str) or not description.strip() or len(description) > 1024:
            raise ValueError(f"{manifest} description must contain 1–1024 characters")
        skill_metadata = metadata.get("metadata")
        if not isinstance(skill_metadata, dict):
            raise ValueError(f"{manifest} metadata must be a YAML object")
        if skill_metadata.get("author") != "Rajkumar-Ravichandran":
            raise ValueError(f"{manifest} metadata.author must identify the skill author")
        tags = skill_metadata.get("tags")
        if (
            not isinstance(tags, list)
            or not 1 <= len(tags) <= 5
            or any(not isinstance(tag, str) or not NAME_PATTERN.fullmatch(tag) for tag in tags)
            or len(tags) != len(set(tags))
        ):
            raise ValueError(f"{manifest} metadata.tags must contain 1–5 unique slug values")
    return skills


def _files(skills: list[Path], source: Path) -> dict[str, str]:
    result = {}
    for skill in skills:
        for path in sorted(skill.rglob("*")):
            if any(part in EXCLUDED_PARTS for part in path.parts):
                continue
            if path.is_symlink():
                raise ValueError(f"symlinks are not supported in skill bundles: {path}")
            if path.is_file():
                result[path.relative_to(source).as_posix()] = _digest(path)
    return result


def _manifest(skills: list[Path], source: Path) -> dict[str, object]:
    return {
        "schema_version": 1,
        "generator": "scripts/build_codex_skills.py",
        "skills": [skill.name for skill in skills],
        "files": _files(skills, source),
    }


def _read_previous_manifest(destination: Path) -> set[str]:
    path = destination / MANIFEST
    if path.is_symlink():
        raise ValueError(f"generated bundle manifest cannot be a symlink: {path}")
    if not path.exists():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read generated bundle manifest: {path}") from exc
    names = data.get("skills") if isinstance(data, dict) else None
    if (
        not isinstance(data, dict)
        or data.get("schema_version") != 1
        or data.get("generator") != "scripts/build_codex_skills.py"
        or not isinstance(names, list)
        or any(not isinstance(name, str) or not NAME_PATTERN.fullmatch(name) for name in names)
        or len(names) != len(set(names))
    ):
        raise ValueError(f"generated bundle manifest has invalid skill list: {path}")
    files = data.get("files")
    if not isinstance(files, dict) or any(
        not isinstance(relative, str)
        or not isinstance(digest, str)
        or not re.fullmatch(r"[0-9a-f]{64}", digest)
        or Path(relative).is_absolute()
        or ".." in Path(relative).parts
        or not Path(relative).parts
        or Path(relative).parts[0] not in names
        for relative, digest in files.items()
    ):
        raise ValueError(f"generated bundle manifest has invalid file list: {path}")
    return set(names)


def build(source: Path = SOURCE, destination: Path = DESTINATION) -> None:
    if destination.is_symlink():
        raise ValueError(f"generated skill directory cannot be a symlink: {destination}")
    skills = _skills(source)
    bundle = _manifest(skills, source)
    current_names = {skill.name for skill in skills}
    previous_names = _read_previous_manifest(destination) if destination.exists() else set()

    if destination.exists():
        collisions = {
            path.name
            for path in destination.iterdir()
            if path.name in current_names and path.name not in previous_names
        }
        if collisions:
            names = ", ".join(sorted(collisions))
            raise ValueError(f"refusing to overwrite unmanaged Codex skill(s): {names}")

    destination.mkdir(parents=True, exist_ok=True)
    for name in sorted(previous_names - current_names):
        stale = destination / name
        if stale.is_dir():
            shutil.rmtree(stale)
        elif stale.exists():
            stale.unlink()

    for skill in skills:
        target = destination / skill.name
        if target.is_symlink():
            raise ValueError(f"generated skill directory cannot be a symlink: {target}")
        if target.exists():
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
        shutil.copytree(skill, target, ignore=shutil.ignore_patterns(*EXCLUDED_PARTS))

    manifest_path = destination / MANIFEST
    manifest_path.write_text(json.dumps(bundle, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def check(source: Path = SOURCE, destination: Path = DESTINATION) -> None:
    if destination.is_symlink():
        raise ValueError(f"generated skill directory cannot be a symlink: {destination}")
    skills = _skills(source)
    expected = _manifest(skills, source)
    manifest_path = destination / MANIFEST
    if manifest_path.is_symlink():
        raise ValueError(f"generated bundle manifest cannot be a symlink: {manifest_path}")
    if not manifest_path.is_file():
        raise ValueError(f"generated Codex skill bundle is missing: {manifest_path}")
    try:
        actual = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read generated bundle manifest: {manifest_path}") from exc
    if actual != expected:
        raise ValueError(
            "generated Codex skill manifest is stale; run scripts/build_codex_skills.py"
        )

    expected_paths = set(expected["files"])
    actual_paths = {
        path.relative_to(destination).as_posix()
        for skill in skills
        for path in (destination / skill.name).rglob("*")
        if path.is_file()
    }
    if actual_paths != expected_paths:
        raise ValueError("generated Codex skill files differ; run scripts/build_codex_skills.py")
    for relative_path, digest in expected["files"].items():
        if _digest(destination / relative_path) != digest:
            raise ValueError(f"generated Codex skill file differs: {relative_path}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--out", type=Path, default=DESTINATION)
    parser.add_argument(
        "--check", action="store_true", help="verify the generated bundle without writing"
    )
    args = parser.parse_args(argv)
    try:
        if args.check:
            check(args.source, args.out)
            print("Codex skill bundle matches skills/ sources.")
        else:
            build(args.source, args.out)
            print(f"Built Codex skills in {args.out}.")
        return 0
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"Codex skill bundle: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
