"""Serverless job entry: rebuild the UC08 medallion with spark.sql and verify it.

--mode medallion (default): reference + silver + gold + reconciliation from the landed bronze.
--mode full: also re-land bronze from the deterministic generator (demo reset).
Raises (so the run is FAILED) when any reconciliation check fails, any table falls outside 1..100 rows or a column has
no UC comment. Never calls sys.exit on success (a SystemExit(0) is reported as FAILED by Databricks).
"""
import argparse
import sys

ap = argparse.ArgumentParser()
ap.add_argument("--root", required=True)
ap.add_argument("--catalog", required=True)
ap.add_argument("--schema", required=True)
ap.add_argument("--mode", choices=["medallion", "full"], default="medallion")
a, _ = ap.parse_known_args()
sys.path[:0] = [a.root, f"{a.root}/app"]

from pyspark.sql import SparkSession  # noqa: E402

from pipeline import build  # noqa: E402

spark = SparkSession.builder.getOrCreate()
result = build.run_all(build.SparkExecutor(spark), a.catalog, a.schema, include_bronze=a.mode == "full")
print("reconciliation:")
for r in result["recon"]:
    print("  ", r)
print("row counts:", result["counts"])
