# Release checklist

This repository is public. Use normal commits on a branch and open a pull request. Do not
rewrite published history, change commit authors or timestamps, or force-push.

## Before a release

1. Run `make setup` to create the local environment.
2. Run `SPA_HOME="$(mktemp -d)" make check`.
3. Run `make publish-check` to confirm that maintainer-only root files are absent.
4. Run `python scripts/scan_sensitive.py` and review any findings before release.
5. Review the full diff. Do not include credentials, `.env` files, private data, or generated
   local state.

GitHub Actions are disabled for this repository. Run all checks locally.
