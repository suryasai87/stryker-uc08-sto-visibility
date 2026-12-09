"""Read models for the screens, built from gold/silver rows that came through the guarded read path.
Aggregations here only SUM gold item measures (the item grain is already deduplicated), never re-derive them."""
from __future__ import annotations

from collections import defaultdict

from backend import data, warehouse

QTY = ["requested_qty", "confirmed_qty", "delivery_qty", "shipped_qty", "received_qty", "in_transit_qty",
       "awaiting_shipment_qty", "outstanding_transfer_qty", "closed_short_qty", "billed_qty", "unbilled_shipped_qty"]
VAL = ["ordered_value_usd", "shipped_value_usd", "received_value_usd", "in_transit_value_usd", "awaiting_value_usd", "outstanding_value_usd"]
STATUS_ORDER = ["Created", "Confirmed", "Delivery created", "Partially shipped", "Fully shipped / in transit", "Partially received",
                "Completed", "Administratively closed", "Cancelled"]
BUCKETS = ["0-7 days", "8-14 days", "15-30 days", ">30 days"]


def _n(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _sum(items: list[dict], keys: list[str]) -> dict:
    out = {}
    for k in keys:
        vals = [i.get(k) for i in items]
        out[k] = None if vals and all(v is None for v in vals) and k in VAL else round(sum(_n(v) for v in vals), 2)
    return out


def filter_items(items: list[dict], f: dict) -> list[dict]:
    def ok(i):
        if f.get("status") and i.get("lifecycle_status") != f["status"]:
            return False
        if f.get("transfer_type") and i.get("transfer_type") != f["transfer_type"]:
            return False
        if f.get("supplying_plant") and i.get("supplying_plant") != f["supplying_plant"]:
            return False
        if f.get("receiving_plant") and i.get("receiving_plant") != f["receiving_plant"]:
            return False
        if f.get("division") and i.get("division") != f["division"]:
            return False
        if f.get("material") and i.get("material") != f["material"]:
            return False
        if f.get("open_only") and not i.get("is_open"):
            return False
        q = (f.get("q") or "").strip().lower()
        if q and not any(q in str(i.get(k) or "").lower() for k in ("sto_number", "material", "material_description", "lane", "delivery_list", "material_document_list")):
            return False
        return True
    return [i for i in items if ok(i)]


def overview(items: list[dict]) -> dict:
    by_div = defaultdict(list)
    by_type = defaultdict(list)
    by_status = defaultdict(list)
    by_lane = defaultdict(list)
    for i in items:
        by_div[i.get("division") or "Unassigned"].append(i)
        by_type[i.get("transfer_type")].append(i)
        by_status[i.get("lifecycle_status")].append(i)
        by_lane[i.get("lane")].append(i)
    ageing = {b: {"bucket": b, "items": 0, "in_transit_qty": 0.0, "in_transit_value_usd": 0.0} for b in BUCKETS}
    for i in items:
        b = i.get("ageing_bucket")
        if b in ageing:
            ageing[b]["items"] += 1
            ageing[b]["in_transit_qty"] += _n(i.get("in_transit_qty"))
            ageing[b]["in_transit_value_usd"] += _n(i.get("in_transit_value_usd"))
    stos = {i["sto_number"] for i in items}
    open_stos = {i["sto_number"] for i in items if i.get("is_open")}
    lanes = [{"lane": k, "items": len(v), **_sum(v, ["in_transit_qty", "awaiting_shipment_qty", "in_transit_value_usd", "awaiting_value_usd", "outstanding_value_usd"]),
              "supplying_plant": v[0].get("supplying_plant"), "receiving_plant": v[0].get("receiving_plant"), "transfer_type": v[0].get("transfer_type")}
             for k, v in by_lane.items()]
    lanes.sort(key=lambda r: -_n(r.get("outstanding_value_usd")))
    as_of = next((i.get("as_of_date") for i in items if i.get("as_of_date")), None)
    return {
        "as_of_date": as_of,
        "totals": {"sto_count": len(stos), "open_sto_count": len(open_stos), "item_count": len(items),
                   "open_item_count": sum(1 for i in items if i.get("is_open")), **_sum(items, QTY + VAL)},
        "by_division": [{"division": k, "items": len(v), **_sum(v, QTY + VAL)} for k, v in sorted(by_div.items())],
        "by_transfer_type": [{"transfer_type": k, "items": len(v), **_sum(v, QTY + VAL)} for k, v in sorted(by_type.items())],
        "by_status": [{"status": s, "items": len(by_status.get(s, [])), **_sum(by_status.get(s, []), ["requested_qty", "ordered_value_usd"])}
                      for s in STATUS_ORDER],
        "ageing": list(ageing.values()),
        "top_lanes": lanes[:8],
    }


def documents(items: list[dict], docs: list[dict]) -> list[dict]:
    keys = {i["sto_number"] for i in items}
    return [d for d in docs if d["sto_number"] in keys]


def facets(items: list[dict]) -> dict:
    def uniq(k):
        return sorted({i.get(k) for i in items if i.get(k)})
    return {"status": [s for s in STATUS_ORDER if s in uniq("lifecycle_status")], "transfer_type": uniq("transfer_type"),
            "supplying_plant": uniq("supplying_plant"), "receiving_plant": uniq("receiving_plant"), "division": uniq("division"),
            "material": uniq("material")}


def timeline(item: dict, deliveries: list[dict], movements: list[dict], billing: list[dict]) -> list[dict]:
    """Lifecycle stages for one STO item: create → confirm → delivery → goods issue → in transit → goods receipt → close."""
    status = item.get("lifecycle_status")
    dl = [d for d in deliveries if d["sto_item_key"] == item["sto_item_key"]]
    mv = sorted([m for m in movements if m["sto_item_key"] == item["sto_item_key"]], key=lambda m: (m["posting_date"], m["movement_key"]))
    gi = [m for m in mv if m["movement_class"] == "GI"]
    gr = [m for m in mv if m["movement_class"] == "GR"]
    req = _n(item.get("requested_qty"))

    def ev(m):
        return {"date": m["posting_date"], "label": f"{m['movement_type']} {m['movement_name']}", "qty": _n(m["signed_qty"]),
                "ref": m["movement_key"], "reversal": bool(m.get("is_reversal")), "reversed": bool(m.get("is_reversed"))}
    stages = [
        {"stage": "Created", "state": "done", "date": item.get("created_on"), "detail": f"Requested {req:g} {item.get('uom')}", "events": []},
        {"stage": "Confirmed", "state": "done" if _n(item.get("confirmed_qty")) > 0 else "pending", "date": None,
         "detail": f"Confirmed {_n(item.get('confirmed_qty')):g} of {req:g}", "events": []},
        {"stage": "Delivery", "state": "done" if dl else "pending", "date": min((d["created_on"] for d in dl), default=None),
         "detail": f"{len({d['delivery'] for d in dl})} delivery(ies), {_n(item.get('delivery_qty')):g} counted",
         "events": [{"date": d["created_on"], "label": f"Delivery {d['delivery']}/{d['delivery_item']}"
                     + (" (batch-split main, not counted)" if d.get("is_batch_split_main") else ""),
                     "qty": _n(d["counted_delivery_qty"]), "ref": d["delivery"], "reversal": False, "reversed": False} for d in dl]},
        {"stage": "Goods issue", "state": "done" if _n(item.get("shipped_qty")) >= req > 0 else ("partial" if _n(item.get("shipped_qty")) > 0 else "pending"),
         "date": item.get("first_gi_date"), "detail": f"Dispatched {_n(item.get('shipped_qty')):g} (net of reversals)", "events": [ev(m) for m in gi]},
        {"stage": "In transit", "state": "current" if _n(item.get("in_transit_qty")) > 0 else ("done" if _n(item.get("shipped_qty")) > 0 else "pending"),
         "date": item.get("in_transit_since"),
         "detail": f"{_n(item.get('in_transit_qty')):g} in transit" + (f" for {item.get('in_transit_age_days')} days" if _n(item.get("in_transit_qty")) > 0 else ""),
         "events": []},
        {"stage": "Goods receipt", "state": "done" if _n(item.get("received_qty")) >= req > 0 else ("partial" if _n(item.get("received_qty")) > 0 else "pending"),
         "date": item.get("last_gr_date"), "detail": f"Received {_n(item.get('received_qty')):g} (net of reversals)", "events": [ev(m) for m in gr]},
        {"stage": "Closed", "state": "done" if status in ("Completed", "Administratively closed", "Cancelled") else "pending",
         "date": item.get("last_gr_date") if status == "Completed" else None,
         "detail": status if status in ("Completed", "Administratively closed", "Cancelled") else "Open",
         "events": [{"date": b["billing_date"], "label": f"{b['billing_type']} {b['billing_document']}"
                     + (" (cancelled)" if b.get("is_cancelled") else "") + (" (cancellation)" if b.get("is_cancellation") else ""),
                     "qty": _n(b["billed_qty"]), "ref": b["billing_document"], "reversal": bool(b.get("is_cancellation")),
                     "reversed": bool(b.get("is_cancelled"))} for b in billing if b["sto_item_key"] == item["sto_item_key"]]},
    ]
    if status == "Cancelled":
        for s in stages[1:-1]:
            s["state"] = "skipped"
    return stages


def in_transit(items: list[dict], min_age: int = 0) -> dict:
    rows = [i for i in items if _n(i.get("in_transit_qty")) > 0 and int(_n(i.get("in_transit_age_days"))) >= min_age]
    rows.sort(key=lambda i: -int(_n(i.get("in_transit_age_days"))))
    buckets = {b: {"bucket": b, "items": 0, "qty": 0.0, "value_usd": 0.0, "intracompany": 0, "intercompany": 0} for b in BUCKETS}
    for i in rows:
        b = buckets.get(i.get("ageing_bucket"))
        if b:
            b["items"] += 1
            b["qty"] += _n(i.get("in_transit_qty"))
            b["value_usd"] += _n(i.get("in_transit_value_usd"))
            b["intracompany" if i.get("transfer_type") == "Intracompany" else "intercompany"] += 1
    return {"items": rows, "buckets": list(buckets.values()), "totals": _sum(rows, ["in_transit_qty", "in_transit_value_usd"])}


def lanes(lane_rows: list[dict], plants: list[dict]) -> dict:
    sup = sorted({r["supplying_plant"] for r in lane_rows})
    rec = sorted({r["receiving_plant"] for r in lane_rows})
    matrix = [{"supplying_plant": s, "cells": {r["receiving_plant"]: r for r in lane_rows if r["supplying_plant"] == s}} for s in sup]
    return {"lanes": sorted(lane_rows, key=lambda r: -_n(r.get("in_transit_value_usd"))), "plants": plants,
            "supplying": sup, "receiving": rec, "matrix": matrix}


# ---------------------------------------------------------------------------------------------------------------------
# Reconciliation drill-down to the SAP records of one STO item
# ---------------------------------------------------------------------------------------------------------------------
CHECK_TABLES = {
    "REQ_QTY": ["ekpo"], "ITEM_COUNT": ["ekpo"], "CONF_QTY": ["eket"], "DLV_QTY": ["lips"], "GI_NET": ["matdoc"], "GI_EKBE": ["ekbe", "matdoc"],
    "GI_EKET": ["eket", "matdoc"], "GR_NET": ["matdoc"], "GR_EKBE": ["ekbe", "matdoc"], "GR_EKET": ["eket", "matdoc"], "IN_TRANSIT": ["matdoc"],
    "AWAITING": ["ekpo", "matdoc"], "BALANCE": ["ekpo", "matdoc"], "REV_MATCH": ["matdoc"], "DUP_MOVEMENTS": ["matdoc"],
    "BILLED_QTY": ["vbrp"], "TYPE_CONSISTENCY": ["ekpo"], "VALUE_USD": ["ekpo"], "DOC_ROLLUP": ["matdoc"], "LANE_ROLLUP": ["matdoc"],
}
BRONZE = {
    "ekpo": ("bronze_sap_ekpo", "EBELN", "EBELP", ["EBELN", "EBELP", "LOEKZ", "ELIKZ", "MATNR", "WERKS", "MENGE", "MEINS", "NETPR", "PEINH", "AEDAT"]),
    "eket": ("bronze_sap_eket", "EBELN", "EBELP", ["EBELN", "EBELP", "ETENR", "EINDT", "MENGE", "MNG02", "WAMNG", "WEMNG"]),
    "ekbe": ("bronze_sap_ekbe", "EBELN", "EBELP", ["BELNR", "BUZEI", "GJAHR", "VGABE", "BEWTP", "BWART", "BUDAT", "MENGE", "SHKZG", "VBELN_ST"]),
    "matdoc": ("bronze_sap_matdoc", "EBELN", "EBELP", ["MBLNR", "MJAHR", "ZEILE", "BWART", "XAUTO", "WERKS", "CHARG", "MENGE", "SHKZG",
                                                        "VBELN_IM", "VBELP_IM", "SMBLN", "SMBLP", "BUDAT"]),
    "lips": ("bronze_sap_lips", "VGBEL", "VGPOS", ["VBELN", "POSNR", "PSTYV", "MATNR", "CHARG", "LFIMG", "UECHA", "KCMENG", "VGBEL", "VGPOS"]),
    "vbrp": ("bronze_sap_vbrp", "AUBEL", "AUPOS", ["VBELN", "POSNR", "FKIMG", "VGBEL", "VGPOS", "AUBEL", "AUPOS"]),
}


def _annotate(kind: str, rows: list[dict], vbrk: dict[str, dict] | None = None) -> list[dict]:
    """Mark each landed SAP row as counted or excluded, with the reason (duplicate landing, batch-split main, cancelled...)."""
    seen = {}
    keyf = {"ekpo": ("EBELN", "EBELP"), "eket": ("EBELN", "EBELP", "ETENR"), "ekbe": ("BELNR", "GJAHR", "BUZEI", "VGABE"),
            "matdoc": ("MBLNR", "MJAHR", "ZEILE"), "lips": ("VBELN", "POSNR"), "vbrp": ("VBELN", "POSNR")}[kind]
    rows = sorted(rows, key=lambda r: str(r.get("_ingest_ts")), reverse=True)
    mains = {(r["VBELN"], r.get("UECHA")) for r in rows if kind == "lips" and r.get("UECHA") not in (None, "", "000000")}
    out = []
    for r in rows:
        k = tuple(r.get(c) for c in keyf)
        counted, why = True, "counted"
        if k in seen:
            counted, why = False, ("older CDC version (a newer version was kept)" if kind == "ekpo" else "duplicate landing (replayed extract), collapsed")
        elif kind == "lips" and (r["VBELN"], r["POSNR"]) in mains:
            counted, why = False, "batch-split main item: quantity carried by its sub-items"
        elif kind == "vbrp" and vbrk:
            h = vbrk.get(r["VBELN"], {})
            if h.get("FKSTO") == "X":
                counted, why = False, "invoice cancelled (FKSTO = X)"
            elif h.get("FKART") == "IVS":
                counted, why = False, "cancellation document (IVS)"
        elif kind == "matdoc" and r.get("SMBLN"):
            why = f"reversal of {r['SMBLN']}/{r.get('SMBLP')} (subtracts)"
        seen.setdefault(k, True)
        out.append({**r, "_counted": counted, "_reason": why})
    out.sort(key=lambda r: tuple(str(r.get(c)) for c in keyf) + (str(r.get("_ingest_ts")),))
    return out


def drill_records(check_id: str, ebeln: str, ebelp: str) -> data.Result:
    kinds = CHECK_TABLES.get(check_id, ["matdoc"])

    def from_wh():
        out = {}
        vbrk = None
        for kind in kinds:
            table, c1, c2, cols = BRONZE[kind]
            item_val = ebelp if kind not in ("lips", "vbrp") else "0" + ebelp
            sel = ", ".join(f"`{c}`" for c in cols + ["_extract_batch", "_ingest_ts"])
            rows = warehouse.query(f"SELECT {sel} FROM {warehouse.table(table)} WHERE `{c1}` = :a AND `{c2}` = :b", {"a": ebeln, "b": item_val})
            if kind == "vbrp":
                docs = sorted({r["VBELN"] for r in rows})
                vbrk = {}
                if docs:
                    ph = ", ".join(f":d{i}" for i in range(len(docs)))
                    for h in warehouse.query(f"SELECT VBELN, FKART, FKSTO, SFAKN FROM {warehouse.table('bronze_sap_vbrk')} WHERE VBELN IN ({ph})",
                                             {f"d{i}": d for i, d in enumerate(docs)}):
                        vbrk[h["VBELN"]] = h
            out[kind] = _annotate(kind, rows, vbrk)
        return out

    def from_snap(tables):
        out = {}
        for kind in kinds:
            table, c1, c2, cols = BRONZE[kind]
            item_val = ebelp if kind not in ("lips", "vbrp") else "0" + ebelp
            rows = [{k: r.get(k) for k in cols + ["_extract_batch", "_ingest_ts"]} for r in tables.get(table, [])
                    if r.get(c1) == ebeln and r.get(c2) == item_val]
            vbrk = {h["VBELN"]: h for h in tables.get("bronze_sap_vbrk", [])} if kind == "vbrp" else None
            out[kind] = _annotate(kind, rows, vbrk)
        return out
    return data.sql_rows(from_wh, from_snap)
