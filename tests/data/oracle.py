"""Independent Python re-implementation of the STO item measures, straight from the generated bronze rows.

Deliberately written without looking at the SQL: it is the third opinion next to the human expectations
(generate.EXPECTED) and the UC gold tables (checked live in tests/live)."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal


def latest(rows: list[dict], key) -> list[dict]:
    best: dict = {}
    for r in rows:
        k = key(r)
        if k not in best or r["_ingest_ts"] > best[k]["_ingest_ts"]:
            best[k] = r
    return list(best.values())


def compute(t: dict[str, list[dict]]) -> dict[tuple[str, str], dict]:
    mt = {m["BWART"]: m for m in t["ref_movement_type"]}
    ekko = {r["EBELN"]: r for r in latest(t["bronze_sap_ekko"], lambda r: r["EBELN"])}
    ekpo = latest(t["bronze_sap_ekpo"], lambda r: (r["EBELN"], r["EBELP"]))
    eket = latest(t["bronze_sap_eket"], lambda r: (r["EBELN"], r["EBELP"], r["ETENR"]))
    lips = latest(t["bronze_sap_lips"], lambda r: (r["VBELN"], r["POSNR"]))
    md = latest(t["bronze_sap_matdoc"], lambda r: (r["MBLNR"], r["MJAHR"], r["ZEILE"]))
    vbrk = {r["VBELN"]: r for r in latest(t["bronze_sap_vbrk"], lambda r: r["VBELN"])}
    vbrp = latest(t["bronze_sap_vbrp"], lambda r: (r["VBELN"], r["POSNR"]))
    plant_cc = {}
    t001k = {r["BWKEY"]: r["BUKRS"] for r in t["bronze_sap_t001k"]}
    for p in t["bronze_sap_t001w"]:
        plant_cc[p["WERKS"]] = t001k[p["BWKEY"]]
    as_of = max(r["window_to"] for r in t["ref_extract_control"]).date()

    conf = defaultdict(Decimal)
    for e in eket:
        conf[(e["EBELN"], e["EBELP"])] += e["MNG02"]

    mains = {(r["VBELN"], r["UECHA"]) for r in lips if r["UECHA"] not in ("", "000000")}
    dlv = defaultdict(Decimal)
    for r in lips:
        if (r["VBELN"], r["POSNR"]) in mains:
            continue
        dlv[(r["VGBEL"], f"{int(r['VGPOS']):05d}")] += r["LFIMG"]

    reversed_keys = {(r["SMBLN"], r["SJAHR"], r["SMBLP"]) for r in md if mt[r["BWART"]]["is_reversal"]}
    gi = defaultdict(Decimal)
    gr = defaultdict(Decimal)
    gi_lines = defaultdict(list)
    for r in md:
        m = mt[r["BWART"]]
        if not r["EBELN"] or m["movement_class"] is None:
            continue
        k = (r["EBELN"], r["EBELP"])
        signed = r["MENGE"] * m["quantity_sign"]
        if m["movement_class"] == "GI":
            gi[k] += signed
            if not m["is_reversal"] and (r["MBLNR"], r["MJAHR"], r["ZEILE"]) not in reversed_keys:
                gi_lines[k].append((r["BUDAT"], f"{r['MBLNR']}/{r['MJAHR']}/{r['ZEILE']}", r["MENGE"]))
        else:
            gr[k] += signed

    billed = defaultdict(Decimal)
    for r in vbrp:
        h = vbrk[r["VBELN"]]
        if h["FKART"] == "IV" and h["FKSTO"] != "X":
            billed[(r["AUBEL"], f"{int(r['AUPOS']):05d}")] += r["FKIMG"]

    out = {}
    for p in ekpo:
        k = (p["EBELN"], p["EBELP"])
        h = ekko[p["EBELN"]]
        deleted = p["LOEKZ"] == "L" or h["LOEKZ"] == "L"
        closed = p["ELIKZ"] == "X"
        requested = Decimal(0) if deleted else p["MENGE"]
        shipped, received = gi[k], gr[k]
        in_transit = max(shipped - received, Decimal(0))
        awaiting = Decimal(0) if deleted or closed else max(requested - shipped, Decimal(0))
        closed_short = max(requested - shipped, Decimal(0)) if closed and not deleted else Decimal(0)
        inter = plant_cc[h["RESWK"]] != plant_cc[p["WERKS"]]
        if deleted and shipped == 0:
            status = "Cancelled"
        elif requested > 0 and received >= requested:
            status = "Completed"
        elif closed:
            status = "Administratively closed"
        elif received > 0:
            status = "Partially received"
        elif shipped > 0 and shipped >= requested:
            status = "Fully shipped / in transit"
        elif shipped > 0:
            status = "Partially shipped"
        elif dlv[k] > 0:
            status = "Delivery created"
        elif conf[k] > 0:
            status = "Confirmed"
        else:
            status = "Created"
        age = 0
        if in_transit > 0:
            cum = Decimal(0)
            for budat, _key, qty in sorted(gi_lines[k]):
                cum += qty
                if cum > received:
                    age = (as_of - budat).days
                    break
        out[k] = {
            "status": status, "requested": float(requested), "confirmed": float(conf[k]), "delivery": float(dlv[k]),
            "shipped": float(shipped), "received": float(received), "in_transit": float(in_transit), "awaiting": float(awaiting),
            "closed_short": float(closed_short), "age": age, "billed": float(billed[k]),
            "unbilled": float(max(shipped - billed[k], Decimal(0))) if inter else 0.0,
            "transfer_type": "Intercompany" if inter else "Intracompany",
            "balance": requested == received + in_transit + awaiting + closed_short,
        }
    return out


AS_OF = date(2026, 12, 8)
