"""Row counts of every UC table and Postgres table this use case created (acceptance: each 1..100), plus the owner of
the Postgres schema (must be the app service principal). Exit code 1 when any count is outside 1..100."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app")]
os.environ.setdefault("DATABRICKS_PROFILE", "fevm-serverless-stable-bico5u")
os.environ.setdefault("DATABRICKS_WAREHOUSE_ID", "caa78c73ee203340")
os.environ.setdefault("LAKEBASE_ENDPOINT", "projects/stryker-demo/branches/production/endpoints/primary")

from backend import lakebase, settings, warehouse  # noqa: E402
from backend.model import catalog  # noqa: E402

bad = []
print("Unity Catalog", settings.get().fq)
union = " UNION ALL ".join(f"SELECT '{t['name']}' AS t, count(*) AS n FROM {warehouse.table(t['name'])}" for t in catalog.TABLES)
uc = {r["t"]: r["n"] for r in warehouse.query(union, cache=False)}
listed = {r["table_name"] for r in warehouse.query(
    f"SELECT table_name FROM {settings.get().catalog}.information_schema.tables WHERE table_schema = :s", {"s": settings.get().uc_schema}, cache=False)}
for t in catalog.TABLES:
    n = uc[t["name"]]
    flag = "" if 1 <= n <= 100 else "  <-- OUT OF RANGE"
    bad += [t["name"]] if flag else []
    print(f"  {t['name']:30s} {n:4d}{flag}")
extra = listed - {t["name"] for t in catalog.TABLES}
print("  tables in schema not in the catalog:", sorted(extra) or "none")
s = settings.get().pg_schema
with lakebase.conn() as c, c.cursor() as cur:
    cur.execute("SELECT nspname, pg_get_userbyid(nspowner) AS owner FROM pg_namespace WHERE nspname = %s", (s,))
    print(f"\nLakebase schema {s} owner: {cur.fetchone()['owner']}")
    cur.execute("SELECT tablename, tableowner FROM pg_tables WHERE schemaname = %s ORDER BY tablename", (s,))
    for r in cur.fetchall():
        cur.execute(f'SELECT count(*) AS n FROM {s}."{r["tablename"]}"')
        n = cur.fetchone()["n"]
        flag = "" if 1 <= n <= 100 else "  <-- OUT OF RANGE"
        bad += [r["tablename"]] if flag else []
        print(f"  {r['tablename']:30s} {n:4d}  owner {r['tableowner']}{flag}")
print("\nALL WITHIN 1..100" if not bad else f"\nOUT OF RANGE: {bad}")
sys.exit(1 if bad else 0)
