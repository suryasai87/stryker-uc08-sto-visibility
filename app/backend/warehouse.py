"""Read-only SQL warehouse access (statement execution API) with typed rows and a short TTL cache.

Only SELECTs from the app's own UC schema go through here. Parameters are bound (named `:p`), never formatted in.
"""
from __future__ import annotations

import threading
import time
from datetime import date, datetime
from decimal import Decimal

from backend import settings, ws

CACHE_TTL = 120.0
_cache: dict[tuple, tuple[float, list[dict]]] = {}
_lock = threading.Lock()


class WarehouseUnavailable(RuntimeError):
    pass


def _convert(value, type_name: str):
    if value is None:
        return None
    t = (type_name or "").upper()
    try:
        if t in ("INT", "BIGINT", "SMALLINT", "TINYINT", "LONG", "SHORT", "BYTE"):
            return int(value)
        if t in ("DECIMAL",):
            return float(Decimal(value))
        if t in ("DOUBLE", "FLOAT"):
            return float(value)
        if t == "BOOLEAN":
            return str(value).lower() == "true"
        if t == "DATE":
            return date.fromisoformat(str(value)[:10]).isoformat()
        if t == "TIMESTAMP":
            v = str(value).replace("Z", "+00:00")
            return datetime.fromisoformat(v).isoformat()
    except (ValueError, ArithmeticError):
        return value
    return value


def _execute(sql: str, params: dict | None) -> tuple[list[dict], list[tuple[str, str]]]:
    s = settings.get()
    if s.disable_warehouse or not s.warehouse_id:
        raise WarehouseUnavailable("SQL warehouse not configured")
    from databricks.sdk.service.sql import StatementParameterListItem, StatementState
    w = ws.client()
    plist = [StatementParameterListItem(name=k, value=None if v is None else str(v)) for k, v in (params or {}).items()]
    try:
        r = w.statement_execution.execute_statement(warehouse_id=s.warehouse_id, statement=sql, parameters=plist or None,
                                                    wait_timeout="30s", catalog=s.catalog, schema=s.uc_schema)
        deadline = time.time() + 40
        while r.status and r.status.state in (StatementState.PENDING, StatementState.RUNNING) and time.time() < deadline:
            time.sleep(1.0)
            r = w.statement_execution.get_statement(r.statement_id)
    except Exception as e:  # network / auth / permission
        raise WarehouseUnavailable(f"warehouse call failed: {type(e).__name__}: {str(e)[:200]}") from e
    if not r.status or r.status.state != StatementState.SUCCEEDED:
        msg = r.status.error.message if r.status and r.status.error else str(r.status.state if r.status else "no status")
        raise WarehouseUnavailable(f"statement failed: {msg[:300]}")
    cols = [(c.name, c.type_name.value if hasattr(c.type_name, "value") else str(c.type_name))
            for c in (r.manifest.schema.columns or [])] if r.manifest and r.manifest.schema else []
    data = list(r.result.data_array or []) if r.result else []
    chunk = r.result.next_chunk_index if r.result else None
    while chunk:
        c = w.statement_execution.get_statement_result_chunk_n(r.statement_id, chunk)
        data.extend(c.data_array or [])
        chunk = c.next_chunk_index
    rows = [{name: _convert(v, typ) for (name, typ), v in zip(cols, row)} for row in data]
    return rows, cols


def query(sql: str, params: dict | None = None, cache: bool = True) -> list[dict]:
    key = (sql, tuple(sorted((params or {}).items())))
    now = time.time()
    if cache:
        with _lock:
            hit = _cache.get(key)
            if hit and now - hit[0] < CACHE_TTL:
                return hit[1]
    rows, _ = _execute(sql, params)
    if cache:
        with _lock:
            _cache[key] = (now, rows)
    return rows


def query_typed(sql: str, params: dict | None = None) -> tuple[list[dict], list[tuple[str, str]]]:
    return _execute(sql, params)


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def table(name: str) -> str:
    """Fully qualified name of one of the app's own tables (names come from the model catalog, never from users)."""
    from backend.model import catalog
    if name not in catalog.BY_NAME:
        raise ValueError(f"unknown table {name}")
    return f"{settings.get().fq}.{name}"
