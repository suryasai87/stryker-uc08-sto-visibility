"""Lakebase (Postgres) connection pool with OAuth token minting.

* Host: PGHOST when injected, else resolved from the endpoint (`w.postgres.get_endpoint`).
* User: PGUSER → DATABRICKS_CLIENT_ID (the app service principal on Apps) → current user (local).
* Password: a database credential minted with `w.postgres.generate_database_credential`, cached ~45 min.
* psycopg 3 pool: max_lifetime 3000 s (< token lifetime), check_connection on checkout.
* macOS local dev: libpq cannot resolve the long host name, so `hostaddr` comes from `dig +short`.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from contextlib import contextmanager

from backend import settings, ws


class LakebaseUnavailable(RuntimeError):
    pass


_lock = threading.Lock()
_pool = None
_last_error: str | None = None
_last_attempt = 0.0
_token: tuple[float, str] | None = None
_resolved: dict = {}


def _endpoint() -> str:
    s = settings.get()
    if s.lakebase_endpoint:
        return s.lakebase_endpoint
    if s.lakebase_branch:
        return f"{s.lakebase_branch}/endpoints/primary"
    raise LakebaseUnavailable("LAKEBASE_ENDPOINT not configured")


def _host() -> str:
    if "host" in _resolved:
        return _resolved["host"]
    s = settings.get()
    host = s.pg_host
    if not host:
        ep = ws.client().postgres.get_endpoint(_endpoint())
        host = ep.status.hosts.host
    _resolved["host"] = host
    return host


def _user() -> str:
    if "user" in _resolved:
        return _resolved["user"]
    s = settings.get()
    user = s.pg_user or os.getenv("DATABRICKS_CLIENT_ID")
    if not user:
        user = ws.client().current_user.me().user_name
    _resolved["user"] = user
    return user


def _password() -> str:
    global _token
    now = time.time()
    if _token and now - _token[0] < 45 * 60:
        return _token[1]
    cred = ws.client().postgres.generate_database_credential(endpoint=_endpoint())
    _token = (now, cred.token)
    return cred.token


def _hostaddr(host: str) -> str | None:
    if sys.platform != "darwin":
        return None
    try:
        out = subprocess.run(["dig", "+short", host], capture_output=True, text=True, timeout=10).stdout.split()
        ips = [x for x in out if x[:1].isdigit()]
        return ips[-1] if ips else None
    except Exception:
        return None


def _make_pool():
    import psycopg
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    s = settings.get()
    host = _host()
    conninfo = f"host={host} port={s.pg_port} dbname={s.pg_database} user={_user()} sslmode=require application_name={s.app_name}"
    addr = _hostaddr(host)
    if addr:
        conninfo += f" hostaddr={addr}"

    class TokenConnection(psycopg.Connection):
        @classmethod
        def connect(cls, conninfo: str = "", **kwargs):
            kwargs["password"] = _password()
            return super().connect(conninfo, **kwargs)

    pool = ConnectionPool(conninfo=conninfo, connection_class=TokenConnection, min_size=1, max_size=8,
                          max_lifetime=3000, max_idle=600, timeout=20, check=ConnectionPool.check_connection,
                          kwargs={"row_factory": dict_row, "connect_timeout": 15}, open=False, name="uc08")
    pool.open(wait=True, timeout=30)
    return pool


def pool():
    global _pool, _last_error, _last_attempt
    s = settings.get()
    if s.disable_lakebase:
        raise LakebaseUnavailable("Lakebase disabled")
    with _lock:
        if _pool is not None:
            return _pool
        if _last_error and time.time() - _last_attempt < 20:
            raise LakebaseUnavailable(_last_error)
        _last_attempt = time.time()
        try:
            _pool = _make_pool()
            _last_error = None
            return _pool
        except Exception as e:
            _last_error = f"{type(e).__name__}: {str(e)[:240]}"
            raise LakebaseUnavailable(_last_error) from e


@contextmanager
def conn():
    """A pooled connection inside a transaction (commit on success, rollback on error)."""
    p = pool()
    try:
        with p.connection() as c:
            yield c
    except LakebaseUnavailable:
        raise
    except Exception as e:
        import psycopg
        if isinstance(e, (psycopg.OperationalError, psycopg.InterfaceError)):
            raise LakebaseUnavailable(f"{type(e).__name__}: {str(e)[:240]}") from e
        raise


def status() -> dict:
    return {"configured": not settings.get().disable_lakebase, "connected": _pool is not None, "last_error": _last_error}


def close() -> None:
    global _pool
    with _lock:
        if _pool is not None:
            try:
                _pool.close()
            finally:
                _pool = None
