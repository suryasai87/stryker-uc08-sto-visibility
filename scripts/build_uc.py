"""Build (or rebuild) the UC medallion locally through the SQL warehouse.

Usage: .venv/bin/python scripts/build_uc.py [--profile fevm-serverless-stable-bico5u] [--warehouse caa78c73ee203340]
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "app")]

from databricks.sdk import WorkspaceClient  # noqa: E402

from pipeline import build  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--profile", default="fevm-serverless-stable-bico5u")
ap.add_argument("--warehouse", default="caa78c73ee203340")
ap.add_argument("--catalog", default="serverless_stable_bico5u_catalog")
ap.add_argument("--schema", default="stryker_uc08_sto_visibility")
a = ap.parse_args()

w = WorkspaceClient(profile=a.profile)
res = build.run_all(build.WarehouseExecutor(w, a.warehouse), a.catalog, a.schema)
print("\nrow counts:")
for k, v in res["counts"].items():
    print(f"  {k:30s} {v:4d}")
print("\nreconciliation:")
for r in res["recon"]:
    print(f"  {r[0]:18s} {r[1]:5s} gold={r[2]} source={r[3]} naive={r[4]}")
