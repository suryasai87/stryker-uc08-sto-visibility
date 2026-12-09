"""Build the UC medallion for UC08 from the deterministic generator + the SQL files.

One ordered statement list, two executors:
  * WarehouseExecutor — SQL statement execution API (local runs, `scripts/build_uc.py`)
  * SparkExecutor     — spark.sql (the serverless refresh job, `pipeline/jobs/refresh_job.py`)

Steps: schema → bronze + reference tables (DDL with types and comments, then INSERT VALUES) → silver → gold →
reconciliation → column comments from the model catalog → verification (every column commented, every table 1–100
rows, every reconciliation check PASS). Raises on any failure so a job run is marked FAILED.
"""
from __future__ import annotations

import re
import sys
import time
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "app", ROOT):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from backend.model import catalog  # noqa: E402
from pipeline.synth import generate  # noqa: E402

SQL_DIR = ROOT / "pipeline" / "sql"
SQL_FILES = ["10_silver.sql", "20_gold.sql", "30_recon.sql"]


def lit(v, typ: str | None = None) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, datetime):
        return f"TIMESTAMP'{v.strftime('%Y-%m-%d %H:%M:%S')}'"
    if isinstance(v, date):
        return f"DATE'{v.isoformat()}'"
    if isinstance(v, (int, Decimal, float)):
        return str(v)
    return catalog.comment_sql(str(v))


def table_ddl(fq: str, spec: dict) -> str:
    cols = ",\n  ".join(f"`{c}` {t} COMMENT {catalog.comment_sql(d)}" for c, t, d in spec["columns"])
    return f"CREATE OR REPLACE TABLE {fq}.{spec['name']} (\n  {cols}\n) COMMENT {catalog.comment_sql(spec['comment'])}"


def table_insert(fq: str, spec: dict, rows: list[dict]) -> str:
    names = [c for c, _, _ in spec["columns"]]
    types = {c: t for c, t, _ in spec["columns"]}
    missing = [n for n in names if n not in rows[0]]
    if missing:
        raise ValueError(f"{spec['name']}: generator rows lack columns {missing}")
    values = ",\n".join("(" + ", ".join(lit(r[n], types[n]) for n in names) + ")" for r in rows)
    return f"INSERT INTO {fq}.{spec['name']} ({', '.join('`' + n + '`' for n in names)}) VALUES\n{values}"


def split_sql(text: str) -> list[str]:
    body = "\n".join(line for line in text.splitlines() if not line.strip().startswith("--"))
    return [s.strip() for s in re.split(r";\s*(?:\n|$)", body) if s.strip()]


def comment_statements(fq: str) -> list[tuple[str, str]]:
    out = []
    for spec in catalog.SILVER + catalog.GOLD:
        out.append((f"comment {spec['name']}", f"COMMENT ON TABLE {fq}.{spec['name']} IS {catalog.comment_sql(spec['comment'])}"))
        cols = ", ".join(f"`{c}` COMMENT {catalog.comment_sql(d)}" for c, _, d in spec["columns"])
        out.append((f"column comments {spec['name']}", f"ALTER TABLE {fq}.{spec['name']} ALTER COLUMN {cols}"))
    return out


def statements(catalog_name: str, schema: str, tables: dict | None = None, include_bronze: bool = True) -> list[tuple[str, str]]:
    """Ordered build statements. include_bronze=False rebuilds only reference + silver + gold + reconciliation (the
    routine refresh: bronze is what the SAP extract landed and is left untouched)."""
    fq = f"{catalog_name}.{schema}"
    tables = tables if tables is not None else generate.build()
    out: list[tuple[str, str]] = [("schema", f"CREATE SCHEMA IF NOT EXISTS {fq} COMMENT {catalog.comment_sql(SCHEMA_COMMENT)}")]
    specs = catalog.bronze_and_reference() if include_bronze else catalog.REFERENCE
    for spec in specs:
        rows = tables[spec["name"]]
        out.append((f"ddl {spec['name']}", table_ddl(fq, spec)))
        out.append((f"load {spec['name']} ({len(rows)})", table_insert(fq, spec, rows)))
    for f in SQL_FILES:
        for i, s in enumerate(split_sql((SQL_DIR / f).read_text())):
            m = re.search(r"TABLE\s+\{\{S\}\}\.(\w+)", s)
            out.append((f"{f} {m.group(1) if m else i}", s.replace("{{S}}", fq)))
    out.extend(comment_statements(fq))
    return out


SCHEMA_COMMENT = ("Stryker UC08: end-to-end Stock Transfer Order (STO) visibility. SAP S/4-style bronze extracts, conformed "
                  "silver, STO item/document/lane gold, reconciliation and common metric definitions. 100% synthetic data.")


class WarehouseExecutor:
    def __init__(self, w, warehouse_id: str):
        self.w = w
        self.wh = warehouse_id

    def run(self, sql: str) -> list[list]:
        from databricks.sdk.service.sql import StatementState
        r = self.w.statement_execution.execute_statement(warehouse_id=self.wh, statement=sql, wait_timeout="50s")
        while r.status.state in (StatementState.PENDING, StatementState.RUNNING):
            time.sleep(1.5)
            r = self.w.statement_execution.get_statement(r.statement_id)
        if r.status.state != StatementState.SUCCEEDED:
            raise RuntimeError(f"{r.status.state}: {r.status.error.message if r.status.error else ''}\n{sql[:400]}")
        rows = list(r.result.data_array or []) if r.result else []
        chunk = r.result.next_chunk_index if r.result else None
        while chunk:
            c = self.w.statement_execution.get_statement_result_chunk_n(r.statement_id, chunk)
            rows.extend(c.data_array or [])
            chunk = c.next_chunk_index
        return rows


class SparkExecutor:
    def __init__(self, spark):
        self.spark = spark

    def run(self, sql: str) -> list[list]:
        df = self.spark.sql(sql)
        try:
            return [list(r) for r in df.collect()]
        except Exception:  # DDL/DML return no rows on some runtimes
            return []


def verify(ex, catalog_name: str, schema: str) -> dict:
    fq = f"{catalog_name}.{schema}"
    uncommented = ex.run(
        f"SELECT table_name, column_name FROM {catalog_name}.information_schema.columns "
        f"WHERE table_schema = '{schema}' AND (comment IS NULL OR trim(comment) = '')")
    counts = {}
    for spec in catalog.TABLES:
        counts[spec["name"]] = int(ex.run(f"SELECT count(*) FROM {fq}.{spec['name']}")[0][0])
    recon = ex.run(f"SELECT check_id, status, gold_value, source_value, naive_value FROM {fq}.gold_reconciliation ORDER BY check_order")
    failed = [r for r in recon if r[1] != "PASS"]
    bad_counts = {k: v for k, v in counts.items() if not 1 <= v <= 100}
    problems = []
    if uncommented:
        problems.append(f"uncommented columns: {uncommented[:10]}")
    if bad_counts:
        problems.append(f"row counts outside 1..100: {bad_counts}")
    if failed:
        problems.append(f"reconciliation FAIL: {failed}")
    return {"counts": counts, "recon": recon, "problems": problems}


def run_all(ex, catalog_name: str, schema: str, log=print, include_bronze: bool = True) -> dict:
    t0 = time.time()
    for label, sql in statements(catalog_name, schema, include_bronze=include_bronze):
        t = time.time()
        ex.run(sql)
        log(f"  ok {label} ({time.time() - t:.1f}s)")
    result = verify(ex, catalog_name, schema)
    log(f"build finished in {time.time() - t0:.0f}s")
    if result["problems"]:
        raise RuntimeError("verification failed: " + " | ".join(result["problems"]))
    return result
