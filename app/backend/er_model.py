"""GET /api/data-model: UC + Lakebase tables (live columns, types, comments, row counts), declared domains, primary keys,
logical relationships and the architecture, in the shape the ER explorer adapter reads. Falls back to the model catalog
(+ snapshot column types) when a store is unreachable; never raises."""
from __future__ import annotations

from backend import data, lakebase, settings, warehouse
from backend.model import catalog

LAYER_OF = {"bronze": "bronze", "reference": "reference", "silver": "silver", "gold": "gold"}
LAYER_TITLE = {"bronze": "Bronze · SAP extracts as landed", "reference": "Common definitions (governed reference)",
               "silver": "Silver · conformed, deduplicated, reversal-paired", "gold": "Gold · STO data products + reconciliation"}


def table_id(name: str) -> str:
    if name.startswith("lb:"):
        return f"{settings.get().pg_schema}.{name[3:]}"
    spec = catalog.BY_NAME[name]
    return f"{spec['layer']}.{name}"


def _split(end: str) -> tuple[str, str]:
    """'table.col' | 'table.(a,b)' | 'lb:table.col' → (table, column part)."""
    if ".(" in end:
        table, cols = end.split(".(", 1)
        return table, "(" + cols
    table, col = end.rsplit(".", 1)
    return table, col


def _end(end: str) -> str:
    table, cols = _split(end)
    return f"{table_id(table)}.{cols}"


def relationships() -> list[dict]:
    out = []
    for i, (f, t, label) in enumerate(catalog.RELATIONSHIPS, start=1):
        kind = "lakebase" if f.startswith("lb:") or t.startswith("lb:") else ("medallion" if f.split("_")[0] != t.split("_")[0] else "sap")
        out.append({"id": f"rel-{i:02d}", "from": _end(f), "to": _end(t), "label": label, "kind": kind, "enforced": False})
    return out


def _uc_live() -> tuple[dict, dict]:
    s = settings.get()
    cols = warehouse.query(
        f"SELECT table_name, column_name, full_data_type, comment, ordinal_position FROM {s.catalog}.information_schema.columns "
        f"WHERE table_schema = :s ORDER BY table_name, ordinal_position", {"s": s.uc_schema})
    by_table: dict[str, list] = {}
    for c in cols:
        by_table.setdefault(c["table_name"], []).append({"name": c["column_name"], "type": (c["full_data_type"] or "").upper(), "comment": c["comment"] or ""})
    names = [t["name"] for t in catalog.TABLES if t["name"] in by_table]
    counts = {}
    if names:
        union = " UNION ALL ".join(f"SELECT '{n}' AS t, count(*) AS n FROM {warehouse.table(n)}" for n in names)
        counts = {r["t"]: int(r["n"]) for r in warehouse.query(union)}
    return by_table, counts


def _uc_fallback() -> tuple[dict, dict]:
    snap = data.snapshot()
    by_table, counts = {}, {}
    for spec in catalog.TABLES:
        snap_cols = {c["name"]: c for c in snap.get("columns", {}).get(spec["name"], [])}
        by_table[spec["name"]] = [{"name": c, "type": t or snap_cols.get(c, {}).get("type", "?"), "comment": d} for c, t, d in spec["columns"]]
        counts[spec["name"]] = len(snap.get("tables", {}).get(spec["name"], [])) or None
    return by_table, counts


def _lb_live() -> list[dict]:
    s = settings.get().pg_schema
    with lakebase.conn() as c, c.cursor() as cur:
        cur.execute("""SELECT c.table_name, c.column_name, c.data_type, c.is_nullable,
                              col_description(format('%%I.%%I', c.table_schema, c.table_name)::regclass, c.ordinal_position) AS comment
                       FROM information_schema.columns c WHERE c.table_schema = %s ORDER BY c.table_name, c.ordinal_position""", (s,))
        cols = cur.fetchall()
        cur.execute("""SELECT relname, obj_description(oid) AS comment FROM pg_class
                       WHERE relnamespace = %s::regnamespace AND relkind = 'r'""", (s,))
        tcomments = {r["relname"]: r["comment"] for r in cur.fetchall()}
        tables = sorted({c["table_name"] for c in cols})
        counts = {}
        for t in tables:
            cur.execute(f'SELECT count(*) AS n FROM {s}."{t}"')
            counts[t] = cur.fetchone()["n"]
    out = []
    for t in tables:
        meta = catalog.LAKEBASE.get(t, ("", [], "App administration"))
        out.append({"name": t, "full_name": f"{s}.{t}", "schema": s, "store": "lakebase", "comment": tcomments.get(t) or meta[0],
                    "row_count": counts.get(t), "primary_key": meta[1], "primary_key_source": "declared", "domain": meta[2],
                    "columns": [{"name": c["column_name"], "type": c["data_type"].upper(), "nullable": c["is_nullable"] == "YES",
                                 "comment": c["comment"] or ""} for c in cols if c["table_name"] == t]})
    return out


def _lb_fallback() -> list[dict]:
    s = settings.get().pg_schema
    return [{"name": t, "full_name": f"{s}.{t}", "schema": s, "store": "lakebase", "comment": meta[0], "row_count": None,
             "primary_key": meta[1], "primary_key_source": "declared", "domain": meta[2],
             "columns": [{"name": k, "type": "?", "nullable": None, "comment": ""} for k in meta[1]]}
            for t, meta in catalog.LAKEBASE.items()]


def build() -> dict:
    s = settings.get()
    notes = []
    uc_source = "warehouse"
    try:
        by_table, counts = _uc_live()
        if not by_table:
            raise RuntimeError("no UC tables visible")
    except Exception as e:  # noqa: BLE001
        notes.append(f"Unity Catalog unavailable ({type(e).__name__}); columns from the model catalog")
        by_table, counts = _uc_fallback()
        uc_source = "catalog"
    lb_source = "lakebase"
    try:
        lb_tables = _lb_live()
    except Exception as e:  # noqa: BLE001
        notes.append(f"Lakebase unavailable ({type(e).__name__}); tables from the model catalog")
        lb_tables = _lb_fallback()
        lb_source = "catalog"

    schemas = []
    for layer in ("bronze", "reference", "silver", "gold"):
        tables = []
        for spec in [t for t in catalog.TABLES if t["layer"] == layer]:
            cols = by_table.get(spec["name"])
            if cols is None:
                continue
            tables.append({"name": spec["name"], "table": table_id(spec["name"]), "full_name": f"{s.fq}.{spec['name']}",
                           "schema": layer, "layer": layer, "comment": spec["comment"], "row_count": counts.get(spec["name"]),
                           "primary_key": spec["primary_key"], "primary_key_source": "declared", "domain": spec["domain"],
                           "producer": spec["source"], "columns": cols})
        schemas.append({"name": layer, "layer": layer, "full_name": s.fq, "comment": LAYER_TITLE[layer], "tables": tables})

    domains = {}
    for sc in schemas:
        for t in sc["tables"]:
            domains.setdefault(t["domain"], []).append(t["table"])
    for t in lb_tables:
        domains.setdefault(t["domain"], []).append(f"{t['schema']}.{t['name']}")
    known = {t["table"] for sc in schemas for t in sc["tables"]} | {f"{t['schema']}.{t['name']}" for t in lb_tables}
    rels = [r for r in relationships() if _split(r["from"])[0] in known and _split(r["to"])[0] in known]

    bronze_ids = [t["table"] for t in schemas[0]["tables"]]
    lb_rows = sum(t["row_count"] or 0 for t in lb_tables)
    arch = {
        "title": "STO visibility — SAP to governed STO data products",
        "boundary": "Databricks",
        "nodes": [
            {"id": "sap", "label": "SAP S/4HANA", "vendor": "MM · SD · FI (client 100)", "kind": "external", "zone": "outside", "col": 0, "row": 0,
             "logo": None, "mono": "SAP", "summary": "System of record for STOs, deliveries, material documents and intercompany billing",
             "facts": [{"label": "Objects", "value": "EKKO/EKPO/EKET/EKBE, LIKP/LIPS, MATDOC, VBRK/VBRP, MARA/MAKT/MARC, T001/T001K/T001W, TCURR"},
                       {"label": "Pattern", "value": "CDC extracts land as-is in bronze (weekly + daily deltas, one replay)"},
                       {"label": "Write-back", "value": "No: the app never writes to SAP"}],
             "targets": bronze_ids[:6]},
            {"id": "teams", "label": "Microsoft Teams · Email", "vendor": "Notifications", "kind": "external", "zone": "outside", "col": 0, "row": 1,
             "logo": None, "mono": "MS", "summary": "Adaptive cards and emails for exception owners (simulated until a webhook / SMTP is configured)",
             "facts": [{"label": "Direction", "value": "Outbound only, recorded in the Lakebase outbox"}], "targets": []},
            {"id": "bronze", "label": "Bronze", "kind": "layer", "zone": "inside", "col": 1, "row": 0, "lane": "bronze",
             "products": ["unity-catalog", "delta-lake"], "summary": LAYER_TITLE["bronze"], "tables": len(schemas[0]["tables"]),
             "rows": sum(t["row_count"] or 0 for t in schemas[0]["tables"])},
            {"id": "reference", "label": "Common definitions", "kind": "layer", "zone": "inside", "col": 1, "row": 1, "lane": "reference",
             "products": ["unity-catalog"], "summary": LAYER_TITLE["reference"], "tables": len(schemas[1]["tables"])},
            {"id": "silver", "label": "Silver", "kind": "layer", "zone": "inside", "col": 2, "row": 0, "lane": "silver",
             "products": ["unity-catalog", "delta-lake"], "summary": LAYER_TITLE["silver"], "tables": len(schemas[2]["tables"])},
            {"id": "gold", "label": "Gold", "kind": "layer", "zone": "inside", "col": 3, "row": 0, "lane": "gold",
             "products": ["unity-catalog", "delta-lake"], "summary": LAYER_TITLE["gold"], "tables": len(schemas[3]["tables"])},
            {"id": "job", "label": "Refresh job", "kind": "service", "zone": "inside", "col": 2, "row": 1, "products": ["databricks"],
             "summary": "Serverless job: rebuild silver, gold and reconciliation; fails when any check fails"},
            {"id": "lakebase", "label": f"Lakebase · {s.pg_schema}", "kind": "store", "zone": "inside", "col": 3, "row": 1, "lane": "lakebase",
             "products": ["lakebase"], "summary": "Exceptions workflow, roles, outbox, rule thresholds and the serving copy of gold",
             "tables": len(lb_tables), "rows": lb_rows},
            {"id": "app", "label": "STO Visibility app", "kind": "consumer", "zone": "inside", "col": 4, "row": 0, "products": ["databricks-apps"],
             "summary": "Reads governed gold (Lakebase serving → warehouse → snapshot); writes only its own workflow state"},
        ],
        "edges": [
            {"from": "sap", "to": "bronze", "label": "CDC extracts land as-is", "kind": "read"},
            {"from": "bronze", "to": "silver", "label": "dedup · classify · pair reversals", "kind": "flow"},
            {"from": "reference", "to": "silver", "label": "movement types, statuses", "kind": "flow"},
            {"from": "silver", "to": "gold", "label": "item-grain measures", "kind": "flow"},
            {"from": "job", "to": "gold", "label": "rebuild + reconcile", "kind": "flow"},
            {"from": "gold", "to": "lakebase", "label": "serving copy", "kind": "publish"},
            {"from": "gold", "to": "app", "label": "warehouse fallback", "kind": "publish"},
            {"from": "lakebase", "to": "app", "label": "operational state", "kind": "publish"},
            {"from": "app", "to": "teams", "label": "adaptive cards · email", "kind": "publish"},
        ],
    }
    return {"catalog": s.catalog, "schema": s.uc_schema, "schemas": schemas,
            "lakebase": {"schema": s.pg_schema, "tier": "autoscaling", "tables": lb_tables},
            "domains": [{"id": d, "name": d, "summary": catalog.DOMAIN_SUMMARY.get(d, ""), "tables": ts} for d, ts in domains.items()],
            "relationships": rels, "architecture": arch,
            "sources": {"unity_catalog": uc_source, "lakebase": lb_source}, "notes": notes}
