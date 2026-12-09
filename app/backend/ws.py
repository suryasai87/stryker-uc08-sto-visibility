"""One WorkspaceClient for the process. On Apps the SDK uses the injected service-principal env (profile unset);
locally `DATABRICKS_PROFILE` picks the CLI profile."""
from __future__ import annotations

import threading

from backend import settings

_lock = threading.Lock()
_client = None


def client():
    global _client
    with _lock:
        if _client is None:
            from databricks.sdk import WorkspaceClient
            s = settings.get()
            _client = WorkspaceClient(profile=s.profile) if s.profile else WorkspaceClient()
        return _client


def host() -> str | None:
    s = settings.get()
    h = s.host
    if not h:
        try:
            h = client().config.host
        except Exception:  # never fail a page on a host lookup
            h = None
    if h and not h.startswith("http"):
        h = "https://" + h
    return h.rstrip("/") if h else None
