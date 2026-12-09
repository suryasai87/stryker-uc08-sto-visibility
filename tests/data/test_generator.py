"""The synthetic SAP extract: deterministic, small, complete (every requirement scenario occurs) and consistent with
both the human expectations and an independent oracle."""
import re

from backend.model import catalog
from pipeline.synth import generate
from tests.data import oracle

TABLES = generate.build()


def test_deterministic():
    again = generate.build()
    assert {k: len(v) for k, v in TABLES.items()} == {k: len(v) for k, v in again.items()}
    assert TABLES == again


def test_every_bronze_and_reference_table_has_1_to_100_rows():
    for spec in catalog.bronze_and_reference():
        rows = TABLES[spec["name"]]
        assert 1 <= len(rows) <= 100, (spec["name"], len(rows))


def test_rows_carry_exactly_the_catalog_columns():
    for spec in catalog.bronze_and_reference():
        cols = [c for c, _, _ in spec["columns"]]
        for r in TABLES[spec["name"]]:
            assert sorted(r) == sorted(cols), spec["name"]


def test_every_column_has_a_comment():
    for spec in catalog.TABLES:
        assert spec["comment"]
        for c in spec["columns"]:
            assert c[-1], (spec["name"], c[0])


def _bwarts():
    return {r["BWART"] for r in TABLES["bronze_sap_matdoc"]}


def test_requirement_scenarios_all_occur():
    o = oracle.compute(TABLES)
    statuses = {v["status"] for v in o.values()}
    # every lifecycle status, including cancelled and administratively closed orders
    assert statuses == {s["status"] for s in generate.LIFECYCLE}
    # intracompany and intercompany transfers
    assert {v["transfer_type"] for v in o.values()} == {"Intracompany", "Intercompany"}
    # partial shipments, partial goods receipts
    assert any(0 < v["shipped"] < v["requested"] for v in o.values())
    assert any(0 < v["received"] < v["shipped"] for v in o.values())
    # multiple deliveries for one item
    per_item = {}
    for r in TABLES["bronze_sap_lips"]:
        per_item.setdefault((r["VGBEL"], r["VGPOS"]), set()).add(r["VBELN"])
    assert max(len(v) for v in per_item.values()) >= 3
    # GI reversals (intra and inter), GR reversals, one-step and without-delivery procedures
    assert {"642", "644", "102", "647", "351", "641", "643", "101"} <= _bwarts()
    # duplication traps: a replayed reversal, batch-split mains, CDC re-landings, a cancelled invoice
    replay = [r for r in TABLES["bronze_sap_matdoc"] if r["_extract_batch"] == generate.REPLAY_BATCH]
    assert any(r["BWART"] == "642" for r in replay)
    assert any(r["UECHA"] not in ("", "000000") for r in TABLES["bronze_sap_lips"])
    keys = [(r["EBELN"], r["EBELP"]) for r in TABLES["bronze_sap_ekpo"]]
    assert len(keys) > len(set(keys))
    assert any(r["FKSTO"] == "X" for r in TABLES["bronze_sap_vbrk"]) and any(r["FKART"] == "IVS" for r in TABLES["bronze_sap_vbrk"])
    # unrelated movements that must be excluded
    assert {"601", "261"} <= _bwarts()
    # several divisions and global plants
    assert {r["SPART"] for r in TABLES["bronze_sap_mara"]} == {"OR", "MS", "NT"}
    assert {r["LAND1"] for r in TABLES["bronze_sap_t001w"]} >= {"US", "IE", "NL", "DE", "JP"}
    # three document currencies
    assert {r["WAERS"] for r in TABLES["bronze_sap_ekko"]} == {"USD", "EUR", "JPY"}


def test_oracle_matches_every_human_expectation():
    o = oracle.compute(TABLES)
    assert set(o) == set(generate.EXPECTED), "every STO item has a human-specified expectation"
    for k, exp in generate.EXPECTED.items():
        got = o[k]
        for field, want in exp.items():
            key = {"open_delivery": None, "unconfirmed": None, "past_due": None, "pending_gr_reversal": None}.get(field, field)
            if key is None:
                continue
            assert got[key] == want, (k, field, want, got[key])


def test_quantity_bridge_holds_for_every_item():
    for k, v in oracle.compute(TABLES).items():
        assert v["balance"], k


def test_each_reversal_cancels_exactly_one_existing_original():
    md = oracle.latest(TABLES["bronze_sap_matdoc"], lambda r: (r["MBLNR"], r["MJAHR"], r["ZEILE"]))
    by_key = {(r["MBLNR"], r["MJAHR"], r["ZEILE"]): r for r in md}
    pair = {m[0]: m[5] for m in generate.MOVEMENT_TYPES}
    seen = set()
    for r in md:
        if r["SMBLN"]:
            orig = by_key[(r["SMBLN"], r["SJAHR"], r["SMBLP"])]
            assert orig["BWART"] == pair[r["BWART"]] and orig["MENGE"] == r["MENGE"]
            assert (r["SMBLN"], r["SMBLP"]) not in seen
            seen.add((r["SMBLN"], r["SMBLP"]))


def test_eket_counters_equal_net_movements():
    o = oracle.compute(TABLES)
    for e in TABLES["bronze_sap_eket"]:
        if e["ETENR"] == "0001":
            k = (e["EBELN"], e["EBELP"])
            assert float(e["WAMNG"]) == o[k]["shipped"] and float(e["WEMNG"]) == o[k]["received"], k


def test_no_hard_coded_people():
    blob = repr(TABLES)
    assert not re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}", blob)


def test_gdatu_is_sap_inverted_date():
    for r in TABLES["bronze_sap_tcurr"]:
        ymd = 99999999 - int(r["GDATU"])
        assert 20260101 <= ymd <= 20261231
