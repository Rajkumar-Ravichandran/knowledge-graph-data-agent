"""Optional Google Workspace API access (Docs, Sheets, Slides, Drive) for report delivery.

Nothing here runs unless you call it, and nothing is preconfigured. To enable:

1. Create an OAuth client ("Desktop app") in your own Google Cloud project and download the
   client secrets JSON.
2. `pip install google-auth google-auth-oauthlib google-api-python-client`
3. Set `SPA_GOOGLE_CLIENT_SECRETS=/path/to/client_secret.json`. The token is cached at
   `$SPA_GOOGLE_TOKEN` (default `~/.spa/google/token.json`).
4. Run `python -m spa.integrations.google login` once to authorise in a browser.

Behind a TLS-inspecting proxy, set `SPA_CA_BUNDLE` to your CA bundle; the HTTP client used by
the Google API library ignores the usual SSL environment variables.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

from spa.paths import spa_home

# drive.file only: the app can create files and open the ones a person picks or it created,
# which covers Docs, Sheets and Slides delivery. It cannot read the rest of the Drive.
DEFAULT_SCOPES = ("https://www.googleapis.com/auth/drive.file",)


class GoogleNotConfigured(RuntimeError):
    pass


def token_path() -> Path:
    return Path(os.environ.get("SPA_GOOGLE_TOKEN") or spa_home() / "google" / "token.json")


def client_secrets_path() -> Path | None:
    value = os.environ.get("SPA_GOOGLE_CLIENT_SECRETS")
    return Path(value) if value else None


def libraries_available() -> bool:
    try:
        import google.oauth2.credentials  # noqa: F401
        import googleapiclient.discovery  # noqa: F401
    except ImportError:
        return False
    return True


def status() -> dict[str, Any]:
    """What is and is not set up. Never raises; used by `spa doctor`."""
    secrets = client_secrets_path()
    return {
        "libraries": libraries_available(),
        "client_secrets": bool(secrets and secrets.exists()),
        "token": token_path().exists(),
        "ca_bundle": os.environ.get("SPA_CA_BUNDLE") or None,
    }


def load_credentials(scopes: tuple[str, ...] = DEFAULT_SCOPES, interactive: bool = False):
    """Cached credentials, refreshed when expired. Opens a browser only if `interactive`."""
    if not libraries_available():
        raise GoogleNotConfigured(
            "pip install google-auth google-auth-oauthlib google-api-python-client"
        )
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    path = token_path()
    creds = (
        Credentials.from_authorized_user_file(str(path), list(scopes)) if path.exists() else None
    )
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    elif interactive:
        secrets = client_secrets_path()
        if not secrets or not secrets.exists():
            raise GoogleNotConfigured("set SPA_GOOGLE_CLIENT_SECRETS to your OAuth client JSON")
        from google_auth_oauthlib.flow import InstalledAppFlow

        creds = InstalledAppFlow.from_client_secrets_file(
            str(secrets), list(scopes)
        ).run_local_server(port=0)
    else:
        raise GoogleNotConfigured(
            "no valid Google token; run: python -m spa.integrations.google login"
        )
    write_token(path, creds.to_json())
    return creds


def write_token(path: Path, text: str) -> None:
    """Write the token so it is never readable by others, not even for a moment: a fresh file
    created 0600 (O_EXCL, no symlink following) and renamed over the old one."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(tmp, flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def build_service(api: str, version: str, scopes: tuple[str, ...] = DEFAULT_SCOPES):
    """A googleapiclient service, e.g. build_service("sheets", "v4")."""
    creds = load_credentials(scopes)
    from googleapiclient.discovery import build

    ca_bundle = os.environ.get("SPA_CA_BUNDLE")
    if ca_bundle:
        import google_auth_httplib2
        import httplib2

        http = google_auth_httplib2.AuthorizedHttp(creds, http=httplib2.Http(ca_certs=ca_bundle))
        return build(api, version, http=http, cache_discovery=False)
    return build(api, version, credentials=creds, cache_discovery=False)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Optional Google Workspace access.")
    ap.add_argument("action", choices=["status", "login"])
    args = ap.parse_args(argv)
    if args.action == "status":
        for k, v in status().items():
            print(f"{k:15} {v}")
        return 0
    try:
        load_credentials(interactive=True)
    except GoogleNotConfigured as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"token saved to {token_path()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
