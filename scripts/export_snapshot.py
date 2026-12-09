"""Export every UC table of the use case into app/backend/snapshot/uc_snapshot.json — the labeled synthetic fallback the
app serves when both Lakebase and the warehouse are unreachable. Run after every medallion build."""
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app")]
os.environ.setdefault("DATABRICKS_PROFILE", "fevm-serverless-stable-bico5u")
os.environ.setdefault("DATABRICKS_WAREHOUSE_ID", "caa78c73ee203340")

from backend import warehouse  # noqa: E402
from backend.model import catalog  # noqa: E402

tables, columns = {}, {}
for spec in catalog.TABLES:
    rows, cols = warehouse.query_typed(f"SELECT * FROM {warehouse.table(spec['name'])}")
    tables[spec["name"]] = rows
    columns[spec["name"]] = [{"name": n, "type": t} for n, t in cols]
    print(f"{spec['name']:30s} {len(rows):4d}")
out = ROOT / "app" / "backend" / "snapshot" / "uc_snapshot.json"
out.write_text(json.dumps({"exported_at": datetime.now(timezone.utc).isoformat(), "tables": tables, "columns": columns},
                          default=str, separators=(",", ":")))
print("wrote", out, out.stat().st_size // 1024, "KB")
