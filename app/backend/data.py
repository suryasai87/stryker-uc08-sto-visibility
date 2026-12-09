"""The ONE guarded read path: Lakebase serving copy → SQL warehouse (UC) → labeled synthetic snapshot.

Every read endpoint goes through `read()` / `rows()`, so reads never raise: the worst case is the snapshot that ships
with the app, labeled source="synthetic" (the UI shows an amber pill). Writes never come through here.
"""
from __future__ import annotations

import contextvars
import json
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Callable

from backend import lakebase, settings, warehouse
from backend.model import catalog

SNAPSHOT_FILE = Path(__file__).parent / "snapshot" / "uc_snapshot.json"
FORCE_SNAPSHOT: contextvars.ContextVar[bool] = contextvars.ContextVar("uc08_force_snapshot", default=False)
_snapshot: dict | None = None
_snap_lock = threading.Lock()


@dataclass
class Result:
    data: object
    source: str  # lakebase | warehouse | synthetic | catalog
    note: str | None = None

    def envelope(self, **extra) -> dict:
        out = {"source": self.source, "data": self.data}
        if self.note:
            out["note"] = self.note
        out.update(extra)
        return out


def snapshot() -> dict:
    global _snapshot
    with _snap_lock:
        if _snapshot is None:
            try:
                _snapshot = json.loads(SNAPSHOT_FILE.read_text())
            except Exception:
                _snapshot = {"tables": {}, "columns": {}, "exported_at": None}
        return _snapshot


def jsonable(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return v


def _clean(row: dict) -> dict:
    return {k: jsonable(v) for k, v in row.items()}


def guarded(attempts: list[tuple[str, Callable[[], object]]], fallback: Callable[[], object]) -> Result:
    errors = []
    if FORCE_SNAPSHOT.get():
        attempts = []
        errors.append("live sources skipped after an unexpected error")
    for source, fn in attempts:
        try:
            return Result(fn(), source, ("; ".join(errors)) or None)
        except Exception as e:  # noqa: BLE001 — the choke point must never raise
            errors.append(f"{source} unavailable ({type(e).__name__}: {str(e)[:140]})")
    try:
        data = fallback()
    except Exception as e:  # noqa: BLE001
        errors.append(f"snapshot unavailable ({type(e).__name__})")
        data = []
    return Result(data, "synthetic", "; ".join(errors) or "served from the bundled synthetic snapshot")


# ---------------------------------------------------------------------------------------------------------------------
# Serving readiness (Lakebase copies of gold / silver)
# ---------------------------------------------------------------------------------------------------------------------
_serving_ready: tuple[float, bool] | None = None


def serving_ready() -> bool:
    global _serving_ready
    now = time.time()
    if _serving_ready and now - _serving_ready[0] < 30:
        return _serving_ready[1]
    ok = False
    try:
        s = settings.get().pg_schema
        with lakebase.conn() as c, c.cursor() as cur:
            cur.execute(f"SELECT count(*) AS n FROM {s}.serving_sync_log WHERE status = 'SUCCEEDED'")
            ok = cur.fetchone()["n"] > 0
    except Exception:
        ok = False
    _serving_ready = (now, ok)
    return ok


def mark_serving(ok: bool | None = None) -> None:
    global _serving_ready
    _serving_ready = None if ok is None else (time.time(), ok)


def _columns_of(table: str) -> set[str]:
    spec = catalog.BY_NAME[table]
    return {c[0] for c in spec["columns"]}


def _validated(table: str, filters: dict | None) -> dict:
    filters = {k: v for k, v in (filters or {}).items() if v not in (None, "")}
    cols = _columns_of(table)
    bad = [k for k in filters if k not in cols]
    if bad:
        raise ValueError(f"unknown filter columns for {table}: {bad}")
    return filters


def rows(table: str, filters: dict | None = None, order_by: str | None = None) -> Result:
    """All rows of one of our UC tables (optionally filtered by equality), from the best available source."""
    filters = _validated(table, filters)
    if order_by and order_by not in _columns_of(table):
        order_by = None
    attempts = []
    pg_table = catalog.SERVED_BY.get(table)
    if pg_table:
        def from_lakebase():
            if not serving_ready():
                raise lakebase.LakebaseUnavailable("serving copy not loaded yet")
            s = settings.get().pg_schema
            where = " AND ".join(f'"{k}" = %s' for k in filters)
            sql = f"SELECT * FROM {s}.{pg_table}" + (f" WHERE {where}" if where else "") + (f' ORDER BY "{order_by}"' if order_by else "")
            with lakebase.conn() as c, c.cursor() as cur:
                cur.execute(sql, tuple(filters.values()))
                return [_clean(r) for r in cur.fetchall()]
        attempts.append(("lakebase", from_lakebase))

    def from_warehouse():
        where = " AND ".join(f"`{k}` = :p{i}" for i, k in enumerate(filters))
        sql = f"SELECT * FROM {warehouse.table(table)}" + (f" WHERE {where}" if where else "") + (f" ORDER BY `{order_by}`" if order_by else "")
        return warehouse.query(sql, {f"p{i}": v for i, v in enumerate(filters.values())})
    attempts.append(("warehouse", from_warehouse))

    def from_snapshot():
        data = snapshot()["tables"].get(table, [])
        out = [r for r in data if all(str(r.get(k)) == str(v) for k, v in filters.items())]
        if order_by:
            out.sort(key=lambda r: (r.get(order_by) is None, str(r.get(order_by))))
        return out
    return guarded(attempts, from_snapshot)


def sql_rows(sql_fn: Callable[[], list[dict]], snapshot_fn: Callable[[dict], list[dict]]) -> Result:
    """A custom warehouse query (e.g. bronze drill-down) with its own snapshot equivalent."""
    return guarded([("warehouse", sql_fn)], lambda: snapshot_fn(snapshot()["tables"]))


# ---------------------------------------------------------------------------------------------------------------------
# Serving sync: UC gold/silver → Lakebase serving_* (one transaction; the warehouse stays the fallback)
# ---------------------------------------------------------------------------------------------------------------------
PG_TYPES = {"STRING": "text", "INT": "integer", "BIGINT": "bigint", "LONG": "bigint", "SMALLINT": "integer", "DECIMAL": "numeric",
            "DOUBLE": "double precision", "FLOAT": "double precision", "DATE": "date", "TIMESTAMP": "timestamptz", "BOOLEAN": "boolean"}


def _to_pg(v, typ: str):
    if v is None:
        return None
    t = typ.upper()
    if t == "DATE":
        return date.fromisoformat(str(v)[:10])
    if t == "TIMESTAMP":
        return datetime.fromisoformat(str(v))
    if t == "DECIMAL":
        return Decimal(str(v))
    return v


def sync_serving(actor: str) -> dict:
    s = settings.get()
    pg = s.pg_schema
    fetched = {}
    for pg_table, uc_table in catalog.SERVING_TABLES.items():
        data, cols = warehouse.query_typed(f"SELECT * FROM {warehouse.table(uc_table)}")
        fetched[pg_table] = (uc_table, data, cols)
    built_at = None
    gold = fetched.get("serving_sto_item")
    if gold and gold[1]:
        built_at = str(gold[1][0].get("built_at"))
    counts = {}
    with lakebase.conn() as c:
        with c.cursor() as cur:
            cur.execute(f"INSERT INTO {pg}.serving_sync_log (status, actor, gold_built_at) VALUES ('RUNNING', %s, %s) RETURNING sync_id",
                        (actor, built_at))
            sync_id = cur.fetchone()["sync_id"]
        c.commit()
        try:
            with c.cursor() as cur:
                for pg_table, (uc_table, data, cols) in fetched.items():
                    want = [(n, PG_TYPES.get(t.upper(), "text")) for n, t in cols]
                    cur.execute("""SELECT column_name, data_type FROM information_schema.columns
                                   WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position""", (pg, pg_table))
                    have = [r["column_name"] for r in cur.fetchall()]
                    if have and have != [n for n, _ in want]:
                        cur.execute(f"DROP TABLE {pg}.{pg_table}")
                        have = []
                    if not have:
                        pk = catalog.LAKEBASE[pg_table][1]
                        coldefs = ", ".join(f'"{n}" {t}' for n, t in want)
                        cur.execute(f'CREATE TABLE {pg}.{pg_table} ({coldefs}, PRIMARY KEY ({", ".join(chr(34) + k + chr(34) for k in pk)}))')
                        comment = catalog.LAKEBASE[pg_table][0].replace("'", "''")
                        cur.execute(f"COMMENT ON TABLE {pg}.{pg_table} IS '{comment}'")
                    cur.execute(f"TRUNCATE {pg}.{pg_table}")
                    if data:
                        names = [n for n, _ in want]
                        types = dict(cols)
                        ph = ", ".join(["%s"] * len(names))
                        cur.executemany(f'INSERT INTO {pg}.{pg_table} ({", ".join(chr(34) + n + chr(34) for n in names)}) VALUES ({ph})',
                                        [tuple(_to_pg(r.get(n), types[n]) for n in names) for r in data])
                    counts[pg_table] = len(data)
                cur.execute(f"""UPDATE {pg}.serving_sync_log SET status = 'SUCCEEDED', finished_at = now(), tables = %s::jsonb
                                WHERE sync_id = %s""", (json.dumps(counts), sync_id))
            c.commit()
        except Exception as e:
            c.rollback()
            with c.cursor() as cur:
                cur.execute(f"UPDATE {pg}.serving_sync_log SET status = 'FAILED', finished_at = now(), error = %s WHERE sync_id = %s",
                            (f"{type(e).__name__}: {str(e)[:400]}", sync_id))
            c.commit()
            raise
    mark_serving(True)
    return {"sync_id": sync_id, "tables": counts, "gold_built_at": built_at}


def serving_stale() -> bool:
    """True when the serving copy is missing or older than the current gold build."""
    try:
        s = settings.get().pg_schema
        with lakebase.conn() as c, c.cursor() as cur:
            cur.execute(f"SELECT gold_built_at FROM {s}.serving_sync_log WHERE status = 'SUCCEEDED' ORDER BY sync_id DESC LIMIT 1")
            r = cur.fetchone()
        if not r:
            return True
        cur_built = warehouse.query(f"SELECT max(built_at) AS b FROM {warehouse.table('gold_sto_item')}", cache=False)[0]["b"]
        return str(cur_built) != str(r["gold_built_at"])
    except Exception:
        return False
