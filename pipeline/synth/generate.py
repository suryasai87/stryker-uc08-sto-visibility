"""Deterministic synthetic SAP S/4-style extract for Stryker stock transport orders (STOs).

Every row is derived from the SCENARIOS catalogue below (no free randomness: a seeded RNG only picks batch numbers and
entry times), so the same code always produces the same tables. Each scenario exists because the requirement names it:
intracompany and intercompany transfers, partial shipments, multiple deliveries per item, partial goods receipts,
GI and GR reversals, cancelled and administratively closed orders, plus the duplication traps a consolidated view must
survive (CDC re-landings, a replayed extract, batch-split delivery items, cancelled intercompany invoices).

`build()` returns {table_name: [row dict, ...]} for every bronze and reference table; `EXPECTED` holds the
human-specified outcome per STO item that the tests hold gold to.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

AS_OF = date(2026, 12, 8)
SEED = 808
SYSTEM = "S4P-100"

# ---------------------------------------------------------------------------------------------------------------------
# Organisation
# ---------------------------------------------------------------------------------------------------------------------
COMPANIES = [  # BUKRS, BUTXT, ORT01, LAND1, WAERS
    ("US10", "Stryker Corporation", "Kalamazoo", "US", "USD"),
    ("IE10", "Stryker Ireland Limited", "Cork", "IE", "EUR"),
    ("NL10", "Stryker European Operations B.V.", "Amsterdam", "NL", "EUR"),
    ("DE10", "Stryker GmbH", "Duisburg", "DE", "EUR"),
    ("JP10", "Nihon Stryker K.K.", "Tokyo", "JP", "JPY"),
]
PLANTS = [  # WERKS, NAME1, ORT01, LAND1, REGIO, BUKRS, lat, lon, role
    ("US01", "Stryker Orthopaedics Mahwah", "Mahwah", "US", "NJ", "US10", 41.0887, -74.1438, "Manufacturing plant"),
    ("US02", "Stryker Instruments Portage", "Portage", "US", "MI", "US10", 42.2012, -85.5800, "Manufacturing plant"),
    ("US03", "Stryker Neurovascular Fremont", "Fremont", "US", "CA", "US10", 37.5485, -121.9886, "Manufacturing plant"),
    ("US05", "Stryker US Distribution Center", "Flower Mound", "US", "TX", "US10", 33.0146, -97.0970, "Distribution centre"),
    ("IE01", "Stryker Orthopaedics Carrigtwohill", "Carrigtwohill", "IE", "CO", "IE10", 51.9097, -8.2611, "Manufacturing plant"),
    ("IE02", "Stryker Neurovascular Limerick", "Limerick", "IE", "LK", "IE10", 52.6638, -8.6267, "Manufacturing plant"),
    ("NL01", "Stryker European Distribution Center", "Venlo", "NL", "LI", "NL10", 51.3704, 6.1724, "Distribution centre"),
    ("DE01", "Stryker Trauma Schoenkirchen", "Schoenkirchen", "DE", "SH", "DE10", 54.3366, 10.2353, "Manufacturing plant"),
    ("DE05", "Stryker Germany Distribution Center", "Duisburg", "DE", "NW", "DE10", 51.4344, 6.7623, "Distribution centre"),
    ("JP01", "Nihon Stryker Distribution Center", "Kawasaki", "JP", "14", "JP10", 35.5308, 139.7030, "Distribution centre"),
]
PLANT_CC = {p[0]: p[5] for p in PLANTS}
CC_CURR = {c[0]: c[4] for c in COMPANIES}
PLANT_CUSTOMER = {p[0]: f"0000{900100 + i + 1}" for i, p in enumerate(PLANTS)}
PLANT_VENDOR = {p[0]: f"0000{800100 + i + 1}" for i, p in enumerate(PLANTS)}

DIVISIONS = [("OR", "Orthopaedics"), ("MS", "MedSurg"), ("NT", "Neurotechnology")]

# MATNR, MAKTX, SPART, MTART, MATKL, MEINS, USD standard price, gross weight kg, product hierarchy
MATERIALS = [
    ("5510-F-404", "Triathlon CR Femoral Component #4 Left", "OR", "FERT", "IMPL-KNEE", "EA", 1450, Decimal("0.420"), "OR-JR-KNEE"),
    ("5520-B-500", "Triathlon Tibial Baseplate #5", "OR", "FERT", "IMPL-KNEE", "EA", 980, Decimal("0.310"), "OR-JR-KNEE"),
    ("6721-0135", "Accolade II Hip Stem 132 deg #5", "OR", "FERT", "IMPL-HIP", "EA", 1620, Decimal("0.380"), "OR-JR-HIP"),
    ("502-11-54E", "Trident II Acetabular Shell 54 mm E", "OR", "FERT", "IMPL-HIP", "EA", 1180, Decimal("0.260"), "OR-JR-HIP"),
    ("4460-11-340", "Gamma4 Trochanteric Nail 11 x 340 mm", "OR", "FERT", "IMPL-TRAUMA", "EA", 890, Decimal("0.290"), "OR-TE-NAIL"),
    ("M003SEV40015", "Surpass Evolve Flow Diverter 4.0 x 15 mm", "NT", "FERT", "NV-FLOW", "EA", 11500, Decimal("0.150"), "NT-NV-FLOW"),
    ("TRVNXT0428", "Trevo NXT ProVue Retriever 4 x 28 mm", "NT", "FERT", "NV-STROKE", "EA", 7900, Decimal("0.140"), "NT-NV-STROKE"),
    ("M0035443V0", "Target 360 Detachable Coil 4 mm x 10 cm", "NT", "FERT", "NV-COIL", "EA", 850, Decimal("0.060"), "NT-NV-COIL"),
    ("AXS71-132", "AXS Vecta 71 Aspiration Catheter 132 cm", "NT", "FERT", "NV-STROKE", "EA", 1350, Decimal("0.110"), "NT-NV-STROKE"),
    ("4405-000-000", "System 8 Cordless Driver", "MS", "FERT", "INST-POWER", "EA", 5200, Decimal("1.900"), "MS-IN-POWER"),
    ("1688-210-105", "1688 AIM 4K Camera Head", "MS", "FERT", "ENDO-VIS", "EA", 23000, Decimal("0.950"), "MS-EN-VIS"),
    ("0702-001-000", "Neptune 3 Rover Waste Management", "MS", "FERT", "INST-WASTE", "EA", 18500, Decimal("48.000"), "MS-IN-WASTE"),
    ("0277-100-100", "SurgiCount Safety-Sponge 4x4 (box)", "MS", "HAWA", "MED-SAFETY", "BX", 120, Decimal("0.800"), "MS-MD-SAFETY"),
    ("5400-050-000", "CORE 2 Console", "MS", "FERT", "INST-POWER", "EA", 9800, Decimal("6.500"), "MS-IN-POWER"),
]
MAT = {m[0]: m for m in MATERIALS}

# TCURR average rates (KURST M): FCURR, TCURR, valid-from, UKURS, FFACT, TFACT
FX = [
    ("EUR", "USD", date(2026, 9, 1), Decimal("1.07600"), 1, 1),
    ("EUR", "USD", date(2026, 10, 1), Decimal("1.07800"), 1, 1),
    ("EUR", "USD", date(2026, 11, 1), Decimal("1.08200"), 1, 1),
    ("EUR", "USD", date(2026, 12, 1), Decimal("1.08500"), 1, 1),
    ("JPY", "USD", date(2026, 9, 1), Decimal("0.66200"), 100, 1),
    ("JPY", "USD", date(2026, 10, 1), Decimal("0.66500"), 100, 1),
    ("JPY", "USD", date(2026, 11, 1), Decimal("0.66900"), 100, 1),
    ("JPY", "USD", date(2026, 12, 1), Decimal("0.67000"), 100, 1),
]

MOVEMENT_TYPES = [  # BWART, name, class, sign, is_reversal, reverses, procedure, scope
    ("641", "TF to stock in transit (STO goods issue)", "GI", 1, False, None, "two-step", "Intracompany"),
    ("642", "TF to stock in transit - reversal", "GI", -1, True, "641", "two-step", "Intracompany"),
    ("643", "TF to cross-company (intercompany STO goods issue)", "GI", 1, False, None, "two-step", "Intercompany"),
    ("644", "TF to cross-company - reversal", "GI", -1, True, "643", "two-step", "Intercompany"),
    ("351", "GI for stock transport order without delivery", "GI", 1, False, None, "without delivery", "Intracompany"),
    ("352", "GI for stock transport order - reversal", "GI", -1, True, "351", "without delivery", "Intracompany"),
    ("647", "TF to stock in transit, one-step (GI + GR)", "GI", 1, False, None, "one-step", "Intracompany"),
    ("648", "TF one-step - reversal", "GI", -1, True, "647", "one-step", "Intracompany"),
    ("101", "GR goods receipt for purchase order / STO", "GR", 1, False, None, "two-step", "Both"),
    ("102", "GR goods receipt - reversal", "GR", -1, True, "101", "two-step", "Both"),
    ("601", "GI for customer delivery (not an STO movement)", None, 0, False, None, "n/a", "n/a"),
    ("261", "GI for production order (not an STO movement)", None, 0, False, None, "n/a", "n/a"),
]
MT = {m[0]: m for m in MOVEMENT_TYPES}

# ---------------------------------------------------------------------------------------------------------------------
# Scenario DSL
# ---------------------------------------------------------------------------------------------------------------------


@dataclass
class Item:
    ebelp: str
    matnr: str
    menge: int
    netpr: Decimal
    eindt: date
    mng02: int | None = None           # ATP-committed qty; default = menge
    loekz: str = ""
    elikz: str = ""
    changed: date | None = None        # date the final version was changed (CDC re-landing)
    prior: dict | None = None          # field overrides of an earlier landed version
    extra_schedule: tuple | None = None  # (eindt, menge, mng02) second schedule line
    peinh: int = 1                     # price unit: NETPR is per PEINH units


@dataclass
class Sto:
    ebeln: str
    bsart: str
    reswk: str
    werks: str
    created: date
    items: list
    waers: str | None = None
    header_loekz: str = ""
    header_changed: date | None = None  # date the header deletion landed (prior version lands at creation)
    ernam: str = "SCM-MRP-BATCH"


@dataclass
class DItem:
    posnr: str
    ebelp: str
    lfimg: int
    charg: str = ""
    split: list | None = None  # [(sub posnr, qty, charg)] batch split


@dataclass
class Delivery:
    vbeln: str
    ebeln: str
    created: date
    planned_gi: date
    actual_gi: date | None
    traty: str
    items: list


@dataclass
class Line:
    bwart: str
    ebelp: str | None
    qty: int
    plant: str
    vbeln: str | None = None
    vbelp: str | None = None
    charg: str = ""
    reverses: tuple | None = None  # (mblnr, zeile)
    xauto: str = ""
    matnr: str | None = None


@dataclass
class MatDoc:
    mblnr: str
    budat: date
    ebeln: str | None
    lines: list
    usnam: str = "WM-RF-USER"


@dataclass
class Bill:
    vbeln: str
    fkart: str
    fkdat: date
    lines: list  # (posnr, vgbel delivery, vgpos delivery item, ebeln, ebelp, qty)
    fksto: str = ""
    sfakn: str = ""


@dataclass
class Scenario:
    sto: Sto
    deliveries: list = field(default_factory=list)
    docs: list = field(default_factory=list)
    bills: list = field(default_factory=list)
    story: str = ""
    expected: dict = field(default_factory=dict)  # ebelp -> expected dict


D = date
P = Decimal


def eur(usd: int, markup: float = 1.0) -> Decimal:
    return P(str(round(usd * markup / 1.08)))


def jpy(usd: int, markup: float = 1.0) -> Decimal:
    return P(str(int(round(usd * markup * 150, -3))))


SCENARIOS: list[Scenario] = [
    # ---------------------------------------------------------------- intracompany (UB) -------------------------
    Scenario(
        Sto("4900012001", "UB", "US01", "US05", D(2026, 10, 6), [
            Item("00010", "5510-F-404", 120, P(1450), D(2026, 10, 20), elikz="X"),
            Item("00020", "5520-B-500", 80, P(980), D(2026, 10, 20), elikz="X"),
        ]),
        deliveries=[Delivery("0080012001", "4900012001", D(2026, 10, 14), D(2026, 10, 15), D(2026, 10, 15), "0001", [
            DItem("000010", "00010", 120, split=[("900001", 70, "MAH2610A"), ("900002", 50, "MAH2610B")]),
            DItem("000020", "00020", 80, "MAH2609C"),
        ])],
        docs=[
            MatDoc("4900100001", D(2026, 10, 15), "4900012001", [
                Line("641", "00010", 70, "US01", "0080012001", "900001", "MAH2610A"),
                Line("641", "00010", 50, "US01", "0080012001", "900002", "MAH2610B"),
                Line("641", "00020", 80, "US01", "0080012001", "000020", "MAH2609C"),
            ]),
            MatDoc("5000100001", D(2026, 10, 19), "4900012001", [
                Line("101", "00010", 70, "US05", "0080012001", "900001", "MAH2610A"),
                Line("101", "00010", 50, "US05", "0080012001", "900002", "MAH2610B"),
                Line("101", "00020", 80, "US05", "0080012001", "000020", "MAH2609C"),
            ]),
        ],
        story="Intracompany, one delivery with two items; item 10 batch-split into two lots (the main item must not be counted twice).",
        expected={"00010": {"status": "Completed", "shipped": 120, "received": 120, "in_transit": 0, "awaiting": 0},
                  "00020": {"status": "Completed", "shipped": 80, "received": 80, "in_transit": 0, "awaiting": 0}},
    ),
    Scenario(
        Sto("4900012002", "UB", "US02", "US05", D(2026, 11, 2), [Item("00010", "4405-000-000", 40, P(5200), D(2026, 11, 16))]),
        deliveries=[
            Delivery("0080012002", "4900012002", D(2026, 11, 9), D(2026, 11, 10), D(2026, 11, 10), "0001", [DItem("000010", "00010", 25, "POR2611A")]),
            Delivery("0080012003", "4900012002", D(2026, 12, 4), D(2026, 12, 9), None, "0001", [DItem("000010", "00010", 15, "POR2612A")]),
        ],
        docs=[
            MatDoc("4900100002", D(2026, 11, 10), "4900012002", [Line("641", "00010", 25, "US02", "0080012002", "000010", "POR2611A")]),
            MatDoc("5000100002", D(2026, 11, 14), "4900012002", [Line("101", "00010", 25, "US05", "0080012002", "000010", "POR2611A")]),
        ],
        story="Partial shipment: first delivery shipped and received, second delivery created but not yet goods-issued.",
        expected={"00010": {"status": "Partially received", "shipped": 25, "received": 25, "in_transit": 0, "awaiting": 15, "open_delivery": 15}},
    ),
    Scenario(
        Sto("4900012003", "UB", "US03", "US05", D(2026, 10, 27), [Item("00010", "M003SEV40015", 60, P(11500), D(2026, 11, 15))]),
        deliveries=[
            Delivery("0080012004", "4900012003", D(2026, 11, 4), D(2026, 11, 5), D(2026, 11, 5), "0006", [DItem("000010", "00010", 30, "FRE2611A")]),
            Delivery("0080012005", "4900012003", D(2026, 12, 2), D(2026, 12, 3), D(2026, 12, 3), "0006", [DItem("000010", "00010", 30, "FRE2612A")]),
        ],
        docs=[
            MatDoc("4900100003", D(2026, 11, 5), "4900012003", [Line("641", "00010", 30, "US03", "0080012004", "000010", "FRE2611A")]),
            MatDoc("5000100003", D(2026, 11, 9), "4900012003", [Line("101", "00010", 30, "US05", "0080012004", "000010", "FRE2611A")]),
            MatDoc("4900100004", D(2026, 12, 3), "4900012003", [Line("641", "00010", 30, "US03", "0080012005", "000010", "FRE2612A")]),
        ],
        story="Multiple deliveries for one item: first received, second still in transit.",
        expected={"00010": {"status": "Partially received", "shipped": 60, "received": 30, "in_transit": 30, "awaiting": 0, "age": 5}},
    ),
    Scenario(
        Sto("4900012004", "UB", "US01", "US05", D(2026, 11, 3), [
            Item("00010", "6721-0135", 100, P(1620), D(2026, 11, 17)),
            Item("00020", "502-11-54E", 60, P(1180), D(2026, 11, 17), elikz="X"),
        ]),
        deliveries=[Delivery("0080012006", "4900012004", D(2026, 11, 11), D(2026, 11, 12), D(2026, 11, 12), "0001", [
            DItem("000010", "00010", 50, "MAH2611D"), DItem("000020", "00020", 60, "MAH2611E")])],
        docs=[
            MatDoc("4900100005", D(2026, 11, 12), "4900012004", [
                Line("641", "00010", 50, "US01", "0080012006", "000010", "MAH2611D"),
                Line("641", "00020", 60, "US01", "0080012006", "000020", "MAH2611E")]),
            MatDoc("5000100004", D(2026, 11, 18), "4900012004", [
                Line("101", "00010", 30, "US05", "0080012006", "000010", "MAH2611D"),
                Line("101", "00020", 60, "US05", "0080012006", "000020", "MAH2611E")]),
        ],
        story="Partial goods receipt of a delivery item (30 of 50 counted in); the other item completed.",
        expected={"00010": {"status": "Partially received", "shipped": 50, "received": 30, "in_transit": 20, "awaiting": 50, "age": 26},
                  "00020": {"status": "Completed", "shipped": 60, "received": 60, "in_transit": 0, "awaiting": 0}},
    ),
    Scenario(
        Sto("4900012005", "UB", "US02", "US05", D(2026, 10, 8), [Item("00010", "1688-210-105", 12, P(23000), D(2026, 10, 24))]),
        deliveries=[Delivery("0080012007", "4900012005", D(2026, 10, 19), D(2026, 10, 20), D(2026, 10, 22), "0001", [DItem("000010", "00010", 12, "POR2610K")])],
        docs=[
            MatDoc("4900100006", D(2026, 10, 20), "4900012005", [Line("641", "00010", 12, "US02", "0080012007", "000010", "POR2610J")]),
            MatDoc("4900100007", D(2026, 10, 21), "4900012005", [Line("642", "00010", 12, "US02", "0080012007", "000010", "POR2610J", reverses=("4900100006", "0001"))]),
            MatDoc("4900100008", D(2026, 10, 22), "4900012005", [Line("641", "00010", 12, "US02", "0080012007", "000010", "POR2610K")]),
        ],
        story="Goods issue reversed (wrong batch) and re-posted; never received: 47 days in transit. The reversal line also lands twice in bronze.",
        expected={"00010": {"status": "Fully shipped / in transit", "shipped": 12, "received": 0, "in_transit": 12, "awaiting": 0, "age": 47}},
    ),
    Scenario(
        Sto("4900012006", "UB", "DE01", "DE05", D(2026, 10, 13), [Item("00010", "4460-11-340", 200, eur(890), D(2026, 10, 27), elikz="X")]),
        deliveries=[Delivery("0080012008", "4900012006", D(2026, 10, 21), D(2026, 10, 22), D(2026, 10, 22), "0001", [DItem("000010", "00010", 200, "KIE2610A")])],
        docs=[
            MatDoc("4900100009", D(2026, 10, 22), "4900012006", [Line("641", "00010", 200, "DE01", "0080012008", "000010", "KIE2610A")]),
            MatDoc("5000100005", D(2026, 10, 24), "4900012006", [Line("101", "00010", 180, "DE05", "0080012008", "000010", "KIE2610A")]),
            MatDoc("5000100006", D(2026, 10, 25), "4900012006", [Line("102", "00010", 180, "DE05", "0080012008", "000010", "KIE2610A", reverses=("5000100005", "0001"))]),
            MatDoc("5000100007", D(2026, 10, 25), "4900012006", [Line("101", "00010", 200, "DE05", "0080012008", "000010", "KIE2610A")]),
        ],
        story="GR posted with the wrong quantity, reversed (102) and re-posted with the right one.",
        expected={"00010": {"status": "Completed", "shipped": 200, "received": 200, "in_transit": 0, "awaiting": 0}},
    ),
    Scenario(
        Sto("4900012007", "UB", "DE01", "DE05", D(2026, 11, 10), [Item("00010", "4460-11-340", 150, eur(890), D(2026, 11, 20))]),
        deliveries=[Delivery("0080012009", "4900012007", D(2026, 11, 16), D(2026, 11, 17), D(2026, 11, 17), "0001", [DItem("000010", "00010", 150, "KIE2611B")])],
        docs=[
            MatDoc("4900100010", D(2026, 11, 17), "4900012007", [Line("641", "00010", 150, "DE01", "0080012009", "000010", "KIE2611B")]),
            MatDoc("5000100008", D(2026, 11, 19), "4900012007", [Line("101", "00010", 150, "DE05", "0080012009", "000010", "KIE2611B")]),
            MatDoc("5000100009", D(2026, 11, 24), "4900012007", [Line("102", "00010", 150, "DE05", "0080012009", "000010", "KIE2611B", reverses=("5000100008", "0001"))]),
        ],
        story="GR reversed (posted to the wrong storage location) and not re-posted: the stock is back in transit, reversal pending.",
        expected={"00010": {"status": "Fully shipped / in transit", "shipped": 150, "received": 0, "in_transit": 150, "awaiting": 0, "age": 21, "pending_gr_reversal": 150}},
    ),
    Scenario(
        Sto("4900012008", "UB", "US03", "US05", D(2026, 11, 20), [
            Item("00010", "TRVNXT0428", 40, P(7900), D(2026, 12, 4), mng02=0, loekz="L", changed=D(2026, 11, 24), prior={"LOEKZ": ""}),
            Item("00020", "M0035443V0", 300, P(850), D(2026, 12, 12)),
        ]),
        story="Item 10 cancelled after creation (deletion flag lands as a newer CDC version); item 20 confirmed, not yet delivered.",
        expected={"00010": {"status": "Cancelled", "requested": 0, "shipped": 0, "awaiting": 0},
                  "00020": {"status": "Confirmed", "shipped": 0, "awaiting": 300}},
    ),
    Scenario(
        Sto("4900012009", "UB", "US01", "US05", D(2026, 12, 7), [Item("00010", "5520-B-500", 50, P(980), D(2026, 12, 21), mng02=0)]),
        story="Created yesterday, availability check not yet run (no confirmed quantity).",
        expected={"00010": {"status": "Created", "confirmed": 0, "awaiting": 50}},
    ),
    Scenario(
        Sto("4900012010", "UB", "US02", "US05", D(2026, 9, 15), [
            Item("00010", "0277-100-100", 500, P(1200), D(2026, 9, 29), elikz="X", changed=D(2026, 10, 20), prior={"ELIKZ": ""}, peinh=10)]),
        deliveries=[
            Delivery("0080012010", "4900012010", D(2026, 9, 24), D(2026, 9, 25), D(2026, 9, 25), "0001", [DItem("000010", "00010", 300, "POR2609S")]),
            Delivery("0080012011", "4900012010", D(2026, 10, 8), D(2026, 10, 9), D(2026, 10, 9), "0001", [DItem("000010", "00010", 150, "POR2610S")]),
        ],
        docs=[
            MatDoc("4900100011", D(2026, 9, 25), "4900012010", [Line("641", "00010", 300, "US02", "0080012010", "000010", "POR2609S")]),
            MatDoc("5000100010", D(2026, 9, 28), "4900012010", [Line("101", "00010", 300, "US05", "0080012010", "000010", "POR2609S")]),
            MatDoc("4900100012", D(2026, 10, 9), "4900012010", [Line("641", "00010", 150, "US02", "0080012011", "000010", "POR2610S")]),
            MatDoc("5000100011", D(2026, 10, 12), "4900012010", [Line("101", "00010", 150, "US05", "0080012011", "000010", "POR2610S")]),
        ],
        story="Administratively closed: 450 of 500 shipped and received, planner set delivery-completed for the last 50.",
        expected={"00010": {"status": "Administratively closed", "shipped": 450, "received": 450, "in_transit": 0, "awaiting": 0, "closed_short": 50}},
    ),
    Scenario(
        Sto("4900012011", "UB", "US02", "US05", D(2026, 11, 16), [Item("00010", "5400-050-000", 20, P(9800), D(2026, 11, 27))]),
        docs=[
            MatDoc("4900100013", D(2026, 11, 20), "4900012011", [Line("351", "00010", 20, "US02", charg="POR2611C")]),
            MatDoc("5000100012", D(2026, 11, 25), "4900012011", [Line("101", "00010", 12, "US05", charg="POR2611C")]),
        ],
        story="STO without delivery (movement type 351) with a partial goods receipt.",
        expected={"00010": {"status": "Partially received", "shipped": 20, "received": 12, "in_transit": 8, "awaiting": 0, "age": 18}},
    ),
    Scenario(
        Sto("4900012012", "UB", "DE01", "DE05", D(2026, 11, 25), [Item("00010", "4460-11-340", 60, eur(890), D(2026, 11, 30), elikz="X")]),
        deliveries=[Delivery("0080012012", "4900012012", D(2026, 11, 27), D(2026, 11, 28), D(2026, 11, 28), "0001", [DItem("000010", "00010", 60, "KIE2611C")])],
        docs=[MatDoc("4900100014", D(2026, 11, 28), "4900012012", [
            Line("647", "00010", 60, "DE01", "0080012012", "000010", "KIE2611C"),
            Line("101", "00010", 60, "DE05", "0080012012", "000010", "KIE2611C", xauto="X"),
        ])],
        story="One-step transfer (647): goods issue and the system-generated receipt in one material document; never in transit.",
        expected={"00010": {"status": "Completed", "shipped": 60, "received": 60, "in_transit": 0, "awaiting": 0}},
    ),
    Scenario(
        Sto("4900012013", "UB", "US03", "US05", D(2026, 11, 28), [Item("00010", "AXS71-132", 150, P(1350), D(2026, 12, 10))]),
        deliveries=[Delivery("0080012013", "4900012013", D(2026, 12, 5), D(2026, 12, 9), None, "0006", [DItem("000010", "00010", 150, "FRE2612B")])],
        story="Delivery created and being picked, goods issue not yet posted.",
        expected={"00010": {"status": "Delivery created", "shipped": 0, "awaiting": 150, "open_delivery": 150}},
    ),
    # ---------------------------------------------------------------- intercompany (NB with supplying plant) ----
    Scenario(
        Sto("4900022001", "NB", "IE01", "NL01", D(2026, 10, 1), [
            Item("00010", "5510-F-404", 200, eur(1450, 1.1), D(2026, 10, 15), elikz="X"),
            Item("00020", "6721-0135", 150, eur(1620, 1.1), D(2026, 10, 15), elikz="X"),
            Item("00030", "502-11-54E", 100, eur(1180, 1.1), D(2026, 10, 15), elikz="X"),
        ]),
        deliveries=[Delivery("0080022001", "4900022001", D(2026, 10, 9), D(2026, 10, 10), D(2026, 10, 10), "0001", [
            DItem("000010", "00010", 200, split=[("900001", 120, "CAR2610A"), ("900002", 80, "CAR2610B")]),
            DItem("000020", "00020", 150, "CAR2610C"), DItem("000030", "00030", 100, "CAR2610D")])],
        docs=[
            MatDoc("4900200001", D(2026, 10, 10), "4900022001", [
                Line("643", "00010", 120, "IE01", "0080022001", "900001", "CAR2610A"),
                Line("643", "00010", 80, "IE01", "0080022001", "900002", "CAR2610B"),
                Line("643", "00020", 150, "IE01", "0080022001", "000020", "CAR2610C"),
                Line("643", "00030", 100, "IE01", "0080022001", "000030", "CAR2610D")]),
            MatDoc("5000200001", D(2026, 10, 16), "4900022001", [
                Line("101", "00010", 120, "NL01", "0080022001", "900001", "CAR2610A"),
                Line("101", "00010", 80, "NL01", "0080022001", "900002", "CAR2610B"),
                Line("101", "00020", 150, "NL01", "0080022001", "000020", "CAR2610C"),
                Line("101", "00030", 100, "NL01", "0080022001", "000030", "CAR2610D")]),
        ],
        bills=[Bill("0090022001", "IV", D(2026, 10, 10), [
            ("000010", "0080022001", "000010", "4900022001", "00010", 200),
            ("000020", "0080022001", "000020", "4900022001", "00020", 150),
            ("000030", "0080022001", "000030", "4900022001", "00030", 100)])],
        story="Intercompany Ireland → Netherlands EDC, three items on one delivery with a batch split, received and billed.",
        expected={"00010": {"status": "Completed", "shipped": 200, "received": 200, "billed": 200, "delivery": 200},
                  "00020": {"status": "Completed", "shipped": 150, "received": 150, "billed": 150},
                  "00030": {"status": "Completed", "shipped": 100, "received": 100, "billed": 100}},
    ),
    Scenario(
        Sto("4900022002", "NB", "IE02", "NL01", D(2026, 10, 20), [
            Item("00010", "M003SEV40015", 90, eur(11500, 1.1), D(2026, 11, 3)),
            Item("00020", "AXS71-132", 200, eur(1350, 1.1), D(2026, 11, 20)),
        ]),
        deliveries=[
            Delivery("0080022002", "4900022002", D(2026, 10, 27), D(2026, 10, 28), D(2026, 10, 28), "0006", [DItem("000010", "00010", 30, "LIM2610A")]),
            Delivery("0080022003", "4900022002", D(2026, 11, 11), D(2026, 11, 12), D(2026, 11, 12), "0006", [DItem("000010", "00010", 30, "LIM2611A")]),
            Delivery("0080022004", "4900022002", D(2026, 11, 30), D(2026, 12, 1), D(2026, 12, 1), "0006", [
                DItem("000010", "00010", 30, "LIM2611B"), DItem("000020", "00020", 200, "LIM2611C")]),
        ],
        docs=[
            MatDoc("4900200002", D(2026, 10, 28), "4900022002", [Line("643", "00010", 30, "IE02", "0080022002", "000010", "LIM2610A")]),
            MatDoc("5000200002", D(2026, 11, 3), "4900022002", [Line("101", "00010", 30, "NL01", "0080022002", "000010", "LIM2610A")]),
            MatDoc("4900200003", D(2026, 11, 12), "4900022002", [Line("643", "00010", 30, "IE02", "0080022003", "000010", "LIM2611A")]),
            MatDoc("5000200003", D(2026, 11, 18), "4900022002", [Line("101", "00010", 30, "NL01", "0080022003", "000010", "LIM2611A")]),
            MatDoc("4900200004", D(2026, 12, 1), "4900022002", [
                Line("643", "00010", 30, "IE02", "0080022004", "000010", "LIM2611B"),
                Line("643", "00020", 200, "IE02", "0080022004", "000020", "LIM2611C")]),
        ],
        bills=[
            Bill("0090022002", "IV", D(2026, 10, 28), [("000010", "0080022002", "000010", "4900022002", "00010", 30)]),
            Bill("0090022003", "IV", D(2026, 11, 12), [("000010", "0080022003", "000010", "4900022002", "00010", 30)]),
            Bill("0090022004", "IV", D(2026, 12, 1), [("000010", "0080022004", "000010", "4900022002", "00010", 30),
                                                      ("000020", "0080022004", "000020", "4900022002", "00020", 200)]),
        ],
        story="Three deliveries for item 10 (two received, one in transit); the third delivery also carries item 20.",
        expected={"00010": {"status": "Partially received", "shipped": 90, "received": 60, "in_transit": 30, "age": 7, "billed": 90},
                  "00020": {"status": "Fully shipped / in transit", "shipped": 200, "received": 0, "in_transit": 200, "age": 7, "billed": 200}},
    ),
    Scenario(
        Sto("4900022003", "NB", "DE01", "NL01", D(2026, 10, 15), [Item("00010", "4460-11-340", 400, eur(890, 1.08), D(2026, 11, 2))]),
        deliveries=[Delivery("0080022005", "4900022003", D(2026, 10, 23), D(2026, 10, 24), D(2026, 10, 25), "0001", [DItem("000010", "00010", 250, "KIE2610D")])],
        docs=[
            MatDoc("4900200005", D(2026, 10, 24), "4900022003", [Line("643", "00010", 250, "DE01", "0080022005", "000010", "KIE2610D")]),
            MatDoc("4900200006", D(2026, 10, 24), "4900022003", [Line("644", "00010", 250, "DE01", "0080022005", "000010", "KIE2610D", reverses=("4900200005", "0001"))]),
            MatDoc("4900200007", D(2026, 10, 25), "4900022003", [Line("643", "00010", 250, "DE01", "0080022005", "000010", "KIE2610D")]),
            MatDoc("5000200004", D(2026, 10, 30), "4900022003", [Line("101", "00010", 200, "NL01", "0080022005", "000010", "KIE2610D")]),
        ],
        bills=[
            Bill("0090022005", "IV", D(2026, 10, 24), [("000010", "0080022005", "000010", "4900022003", "00010", 250)], fksto="X"),
            Bill("0090022006", "IVS", D(2026, 10, 26), [("000010", "0080022005", "000010", "4900022003", "00010", 250)], sfakn="0090022005"),
            Bill("0090022007", "IV", D(2026, 10, 26), [("000010", "0080022005", "000010", "4900022003", "00010", 250)]),
        ],
        story="Intercompany GI reversed (wrong posting date) and re-posted; partial GR; invoice cancelled and re-issued; 150 still awaiting shipment past the requested date.",
        expected={"00010": {"status": "Partially received", "shipped": 250, "received": 200, "in_transit": 50, "awaiting": 150, "age": 44, "billed": 250}},
    ),
    Scenario(
        Sto("4900022004", "NB", "US01", "JP01", D(2026, 10, 5), [
            Item("00010", "5510-F-404", 80, P(1560), D(2026, 11, 13)),
            Item("00020", "5520-B-500", 80, P(1050), D(2026, 11, 13)),
        ], waers="USD"),
        deliveries=[Delivery("0080022008", "4900022004", D(2026, 10, 15), D(2026, 10, 16), D(2026, 10, 16), "0004", [
            DItem("000010", "00010", 80, "MAH2610F"), DItem("000020", "00020", 80, "MAH2610G")])],
        docs=[MatDoc("4900200008", D(2026, 10, 16), "4900022004", [
            Line("643", "00010", 80, "US01", "0080022008", "000010", "MAH2610F"),
            Line("643", "00020", 80, "US01", "0080022008", "000020", "MAH2610G")])],
        bills=[Bill("0090022008", "IV", D(2026, 10, 16), [("000010", "0080022008", "000010", "4900022004", "00010", 80),
                                                          ("000020", "0080022008", "000020", "4900022004", "00020", 80)])],
        story="US → Japan by sea, 53 days in transit with no goods receipt (overdue).",
        expected={"00010": {"status": "Fully shipped / in transit", "shipped": 80, "in_transit": 80, "age": 53},
                  "00020": {"status": "Fully shipped / in transit", "shipped": 80, "in_transit": 80, "age": 53}},
    ),
    Scenario(
        Sto("4900022005", "NB", "US03", "JP01", D(2026, 11, 10), [
            Item("00010", "TRVNXT0428", 25, jpy(7900, 1.05), D(2026, 11, 28)),
            Item("00020", "M0035443V0", 400, jpy(850, 1.05), D(2026, 11, 28)),
        ]),
        deliveries=[Delivery("0080022009", "4900022005", D(2026, 11, 25), D(2026, 11, 26), D(2026, 11, 26), "0006", [DItem("000010", "00010", 25, "FRE2611C")])],
        docs=[MatDoc("4900200009", D(2026, 11, 26), "4900022005", [Line("643", "00010", 25, "US03", "0080022009", "000010", "FRE2611C")])],
        story="JPY intercompany: item 10 shipped by air but not billed yet; item 20 confirmed and past its requested date with no delivery.",
        expected={"00010": {"status": "Fully shipped / in transit", "shipped": 25, "in_transit": 25, "age": 12, "billed": 0, "unbilled": 25},
                  "00020": {"status": "Confirmed", "shipped": 0, "awaiting": 400, "past_due": 10}},
    ),
    Scenario(
        Sto("4900022006", "NB", "IE01", "US05", D(2026, 9, 22), [
            Item("00010", "502-11-54E", 300, P(1240), D(2026, 10, 20), elikz="X", changed=D(2026, 10, 28), prior={"ELIKZ": ""})], waers="USD"),
        deliveries=[Delivery("0080022010", "4900022006", D(2026, 9, 30), D(2026, 10, 1), D(2026, 10, 1), "0004", [DItem("000010", "00010", 300, "CAR2609E")])],
        docs=[
            MatDoc("4900200010", D(2026, 10, 1), "4900022006", [Line("643", "00010", 300, "IE01", "0080022010", "000010", "CAR2609E")]),
            MatDoc("5000200005", D(2026, 10, 20), "4900022006", [Line("101", "00010", 260, "US05", "0080022010", "000010", "CAR2609E")]),
        ],
        bills=[Bill("0090022009", "IV", D(2026, 10, 1), [("000010", "0080022010", "000010", "4900022006", "00010", 300)])],
        story="Administratively closed while 40 units are still in transit on the books (68 days).",
        expected={"00010": {"status": "Administratively closed", "shipped": 300, "received": 260, "in_transit": 40, "awaiting": 0, "age": 68, "closed_short": 0}},
    ),
    Scenario(
        Sto("4900022007", "NB", "IE02", "US05", D(2026, 11, 3), [
            Item("00010", "AXS71-132", 120, P(1420), D(2026, 11, 24), mng02=0, loekz="L", changed=D(2026, 11, 12), prior={"LOEKZ": ""}),
            Item("00020", "M003SEV40015", 30, P(12400), D(2026, 11, 24), mng02=0, loekz="L", changed=D(2026, 11, 12), prior={"LOEKZ": ""}),
        ], waers="USD", header_loekz="L", header_changed=D(2026, 11, 12)),
        story="Whole intercompany STO cancelled before any delivery.",
        expected={"00010": {"status": "Cancelled", "requested": 0}, "00020": {"status": "Cancelled", "requested": 0}},
    ),
    Scenario(
        Sto("4900022008", "NB", "DE01", "NL01", D(2026, 11, 5), [Item("00010", "4460-11-340", 300, eur(890, 1.08), D(2026, 11, 19), elikz="X")]),
        deliveries=[Delivery("0080022011", "4900022008", D(2026, 11, 11), D(2026, 11, 12), D(2026, 11, 12), "0001", [DItem("000010", "00010", 300, "KIE2611E")])],
        docs=[
            MatDoc("4900200011", D(2026, 11, 12), "4900022008", [Line("643", "00010", 300, "DE01", "0080022011", "000010", "KIE2611E")]),
            MatDoc("5000200006", D(2026, 11, 18), "4900022008", [Line("101", "00010", 280, "NL01", "0080022011", "000010", "KIE2611E")]),
            MatDoc("5000200007", D(2026, 11, 19), "4900022008", [Line("102", "00010", 280, "NL01", "0080022011", "000010", "KIE2611E", reverses=("5000200006", "0001"))]),
            MatDoc("5000200008", D(2026, 11, 19), "4900022008", [Line("101", "00010", 300, "NL01", "0080022011", "000010", "KIE2611E")]),
        ],
        bills=[Bill("0090022010", "IV", D(2026, 11, 12), [("000010", "0080022011", "000010", "4900022008", "00010", 300)])],
        story="Intercompany GR reversal and re-post; completed and billed.",
        expected={"00010": {"status": "Completed", "shipped": 300, "received": 300, "billed": 300}},
    ),
    Scenario(
        Sto("4900022009", "NB", "NL01", "DE05", D(2026, 11, 24), [
            Item("00010", "4405-000-000", 30, eur(5200, 1.03), D(2026, 12, 15), mng02=20, extra_schedule=(D(2026, 12, 29), 10, 0)),
            Item("00020", "0702-001-000", 6, eur(18500, 1.03), D(2026, 12, 8)),
        ]),
        deliveries=[Delivery("0080022012", "4900022009", D(2026, 12, 3), D(2026, 12, 4), D(2026, 12, 4), "0001", [DItem("000020", "00020", 6, "VEN2612A")])],
        docs=[MatDoc("4900200012", D(2026, 12, 4), "4900022009", [Line("643", "00020", 6, "NL01", "0080022012", "000020", "VEN2612A")])],
        bills=[Bill("0090022011", "IV", D(2026, 12, 4), [("000020", "0080022012", "000020", "4900022009", "00020", 6)])],
        story="Netherlands EDC → German DC: item 10 only partly confirmed by ATP (20 of 30, two schedule lines); item 20 in transit.",
        expected={"00010": {"status": "Confirmed", "confirmed": 20, "awaiting": 30, "unconfirmed": 10},
                  "00020": {"status": "Fully shipped / in transit", "shipped": 6, "in_transit": 6, "age": 4, "billed": 6}},
    ),
    Scenario(
        Sto("4900022010", "NB", "US02", "NL01", D(2026, 10, 12), [Item("00010", "1688-210-105", 20, eur(23000, 1.08), D(2026, 10, 30), elikz="X")]),
        deliveries=[Delivery("0080022013", "4900022010", D(2026, 10, 19), D(2026, 10, 20), D(2026, 10, 20), "0006", [DItem("000010", "00010", 20, "POR2610M")])],
        docs=[
            MatDoc("4900200013", D(2026, 10, 20), "4900022010", [Line("643", "00010", 20, "US02", "0080022013", "000010", "POR2610M")]),
            MatDoc("5000200009", D(2026, 10, 27), "4900022010", [Line("101", "00010", 20, "NL01", "0080022013", "000010", "POR2610M")]),
        ],
        bills=[Bill("0090022012", "IV", D(2026, 10, 20), [("000010", "0080022013", "000010", "4900022010", "00010", 20)])],
        story="MedSurg camera heads US → Netherlands by air, completed.",
        expected={"00010": {"status": "Completed", "shipped": 20, "received": 20, "billed": 20}},
    ),
    Scenario(
        Sto("4900022011", "NB", "US02", "JP01", D(2026, 10, 26), [Item("00010", "5400-050-000", 10, jpy(9800, 1.05), D(2026, 11, 25), elikz="X")]),
        deliveries=[Delivery("0080022014", "4900022011", D(2026, 11, 3), D(2026, 11, 4), D(2026, 11, 4), "0004", [DItem("000010", "00010", 10, "POR2611F")])],
        docs=[
            MatDoc("4900200014", D(2026, 11, 4), "4900022011", [Line("643", "00010", 10, "US02", "0080022014", "000010", "POR2611F")]),
            MatDoc("5000200010", D(2026, 11, 24), "4900022011", [Line("101", "00010", 10, "JP01", "0080022014", "000010", "POR2611F")]),
        ],
        bills=[Bill("0090022013", "IV", D(2026, 11, 4), [("000010", "0080022014", "000010", "4900022011", "00010", 10)])],
        story="MedSurg consoles US → Japan (JPY), received after 20 days by sea, completed.",
        expected={"00010": {"status": "Completed", "shipped": 10, "received": 10, "billed": 10}},
    ),
]

SCENARIOS.append(Scenario(
    Sto("4900022012", "NB", "IE01", "NL01", D(2026, 11, 23), [Item("00010", "502-11-54E", 160, eur(1180, 1.1), D(2026, 12, 10))]),
    deliveries=[Delivery("0080022015", "4900022012", D(2026, 12, 1), D(2026, 12, 2), D(2026, 12, 2), "0001", [DItem("000010", "00010", 100, "CAR2612A")])],
    docs=[MatDoc("4900200015", D(2026, 12, 2), "4900022012", [Line("643", "00010", 100, "IE01", "0080022015", "000010", "CAR2612A")])],
    bills=[Bill("0090022014", "IV", D(2026, 12, 2), [("000010", "0080022015", "000010", "4900022012", "00010", 100)])],
    story="Partial shipment: 100 of 160 shells dispatched by road and in transit, 60 still awaiting shipment.",
    expected={"00010": {"status": "Partially shipped", "shipped": 100, "received": 0, "in_transit": 100, "awaiting": 60, "age": 6, "billed": 100}},
))

# Lines that land twice (CDC connector replay) — silver must collapse them. (MBLNR, ZEILE)
MATDOC_REPLAY = [("4900100007", "0001"), ("5000100003", "0001"), ("4900200004", "0002")]
LIPS_REPLAY = [("0080022004", "000020")]
EKBE_REPLAY = [("5000100003", "0001")]
VBRP_REPLAY = [("0090022004", "000020")]

# Movements unrelated to any STO (must be excluded): (MBLNR, budat, bwart, matnr, plant, qty)
NOISE_MOVEMENTS = [
    ("4900300001", D(2026, 11, 18), "601", "4405-000-000", "US05", 5),
    ("4900300002", D(2026, 11, 21), "261", "5510-F-404", "IE01", 12),
]

# ---------------------------------------------------------------------------------------------------------------------
# Extract batches
# ---------------------------------------------------------------------------------------------------------------------
WEEK1_MONDAY = date(2025, 12, 29)
FULL_BATCH = "S4P-FULL-20260901"
REPLAY_BATCH = "S4P-REPLAY-20261208"
LAST_DAY_BATCH = "S4P-D20261207"


def week_of(d: date) -> int:
    return (d - WEEK1_MONDAY).days // 7 + 1


def batch_for(d: date) -> tuple[str, datetime]:
    """Extract batch that lands a change made on `d`, and when that batch was ingested."""
    if d <= date(2026, 9, 1):
        return FULL_BATCH, datetime(2026, 9, 1, 3, 0)
    if d >= date(2026, 12, 7):
        return LAST_DAY_BATCH, datetime(2026, 12, 8, 2, 15)
    wk = week_of(d)
    monday_after = WEEK1_MONDAY + timedelta(days=7 * wk)
    return f"S4P-WK2026-{wk:02d}", datetime.combine(monday_after, datetime.min.time()) + timedelta(hours=2, minutes=15)


def extract_control() -> list[dict]:
    rows = [{"batch_id": FULL_BATCH, "extract_type": "FULL", "source_system": SYSTEM,
             "window_from": datetime(2000, 1, 1), "window_to": datetime(2026, 9, 1), "ingested_at": datetime(2026, 9, 1, 3, 0),
             "note": "Initial load of master data and open documents"}]
    for wk in range(week_of(date(2026, 9, 2)), week_of(date(2026, 12, 6)) + 1):
        start = WEEK1_MONDAY + timedelta(days=7 * (wk - 1))
        end = start + timedelta(days=7)
        rows.append({"batch_id": f"S4P-WK2026-{wk:02d}", "extract_type": "DELTA", "source_system": SYSTEM,
                     "window_from": datetime.combine(max(start, date(2026, 9, 1)), datetime.min.time()),
                     "window_to": datetime.combine(min(end, date(2026, 12, 7)), datetime.min.time()),
                     "ingested_at": datetime.combine(end, datetime.min.time()) + timedelta(hours=2, minutes=15),
                     "note": "Weekly CDC delta (changed documents land again as new versions)"})
    rows.append({"batch_id": LAST_DAY_BATCH, "extract_type": "DELTA", "source_system": SYSTEM,
                 "window_from": datetime(2026, 12, 7), "window_to": datetime(2026, 12, 8), "ingested_at": datetime(2026, 12, 8, 2, 15),
                 "note": "Daily CDC delta"})
    rows.append({"batch_id": REPLAY_BATCH, "extract_type": "DELTA", "source_system": SYSTEM,
                 "window_from": datetime(2026, 10, 1), "window_to": datetime(2026, 12, 8), "ingested_at": datetime(2026, 12, 8, 5, 40),
                 "note": "Connector offset reset replayed part of the MATDOC/EKBE/LIPS/VBRP change log: some rows land twice"})
    return rows


# ---------------------------------------------------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------------------------------------------------


def _doc_currency(s: Sto) -> str:
    if s.waers:
        return s.waers
    # UB uses the company currency; NB is ordered by the receiving company in its transfer-price currency
    return CC_CURR[PLANT_CC[s.werks]]


def _ordering_cc(s: Sto) -> str:
    return PLANT_CC[s.werks]


def _meta(d: date) -> dict:
    b, ts = batch_for(d)
    return {"_extract_batch": b, "_ingest_ts": ts}


def _replay_meta() -> dict:
    return {"_extract_batch": REPLAY_BATCH, "_ingest_ts": datetime(2026, 12, 8, 5, 40)}


def build() -> dict[str, list[dict]]:
    rnd = random.Random(SEED)
    out: dict[str, list[dict]] = {}
    full = {"_extract_batch": FULL_BATCH, "_ingest_ts": datetime(2026, 9, 1, 3, 0)}

    out["bronze_sap_t001"] = [{"BUKRS": c[0], "BUTXT": c[1], "ORT01": c[2], "LAND1": c[3], "WAERS": c[4], "SPRAS": "E", **full} for c in COMPANIES]
    out["bronze_sap_t001k"] = [{"BWKEY": p[0], "BUKRS": p[5], **full} for p in PLANTS]
    out["bronze_sap_t001w"] = [{"WERKS": p[0], "NAME1": p[1], "ORT01": p[2], "LAND1": p[3], "REGIO": p[4], "BWKEY": p[0],
                                "KUNNR": PLANT_CUSTOMER[p[0]], "LIFNR": PLANT_VENDOR[p[0]], "VKORG": PLANT_CC[p[0]], **full} for p in PLANTS]
    out["bronze_sap_tspat"] = [{"SPRAS": "E", "SPART": d[0], "VTEXT": d[1], **full} for d in DIVISIONS]
    out["bronze_sap_mara"] = [{"MATNR": m[0], "MTART": m[3], "MATKL": m[4], "MEINS": m[5], "SPART": m[2], "PRDHA": m[8],
                               "BRGEW": m[7], "GEWEI": "KG", "ERSDA": date(2019, 3, 1) + timedelta(days=97 * i), **full}
                              for i, m in enumerate(MATERIALS)]
    out["bronze_sap_makt"] = [{"MATNR": m[0], "SPRAS": "E", "MAKTX": m[1], **full} for m in MATERIALS]

    marc: dict[tuple, dict] = {}
    ekko, ekpo, eket, likp, lips, matdoc, ekbe, vbrk, vbrp = ([] for _ in range(9))
    sap_issued: dict[tuple, Decimal] = {}
    sap_received: dict[tuple, Decimal] = {}

    for sc in SCENARIOS:
        s = sc.sto
        cur = _doc_currency(s)
        occ = _ordering_cc(s)
        inter = PLANT_CC[s.reswk] != PLANT_CC[s.werks]
        hdr_change = s.header_changed or s.created
        hdr = {"EBELN": s.ebeln, "BUKRS": occ, "BSTYP": "F", "BSART": s.bsart, "LOEKZ": s.header_loekz,
               "AEDAT": hdr_change, "ERNAM": s.ernam, "LIFNR": PLANT_VENDOR[s.reswk] if inter else "",
               "RESWK": s.reswk, "EKORG": occ, "EKGRP": {"OR": "P10", "MS": "P20", "NT": "P30"}[MAT[s.items[0].matnr][2]],
               "WAERS": cur, "BEDAT": s.created}
        if s.header_changed:
            ekko.append({**hdr, "LOEKZ": "", "AEDAT": s.created, **_meta(s.created)})
        ekko.append({**hdr, **_meta(hdr_change)})
        for it in s.items:
            m = MAT[it.matnr]
            for plant, beskz, sobsl in ((s.reswk, "E" if PLANTS[[p[0] for p in PLANTS].index(s.reswk)][8].startswith("Manu") else "F", ""), (s.werks, "F", "40")):
                marc.setdefault((it.matnr, plant), {"MATNR": it.matnr, "WERKS": plant, "BESKZ": beskz, "SOBSL": sobsl,
                                                    "DISPO": {"OR": "D10", "MS": "D20", "NT": "D30"}[m[2]],
                                                    "PRCTR": f"PC-{m[2]}-{plant}", **full})
            row = {"EBELN": s.ebeln, "EBELP": it.ebelp, "BUKRS": occ, "LOEKZ": it.loekz, "MATNR": it.matnr, "TXZ01": m[1],
                   "WERKS": s.werks, "LGORT": "1000", "MATKL": m[4], "MENGE": P(it.menge), "MEINS": m[5],
                   "NETPR": it.netpr, "PEINH": it.peinh, "NETWR": (it.netpr * it.menge / it.peinh).quantize(P("0.01")),
                   "PSTYP": "0" if inter else "7", "ELIKZ": it.elikz, "UNTTO": P("0.0"),
                   "AEDAT": it.changed or s.created}
            if it.prior:
                prior = {**row, **it.prior, "AEDAT": s.created}
                ekpo.append({**prior, **_meta(s.created)})
            ekpo.append({**row, **_meta(it.changed or s.created)})
            lines = [(it.eindt, it.menge - (it.extra_schedule[1] if it.extra_schedule else 0),
                      it.menge if it.mng02 is None else it.mng02)]
            if it.extra_schedule:
                lines.append(it.extra_schedule)
            for n, (eindt, qty, mng02) in enumerate(lines, start=1):
                eket.append({"EBELN": s.ebeln, "EBELP": it.ebelp, "ETENR": f"{n:04d}", "EINDT": eindt, "SLFDT": eindt,
                             "MENGE": P(qty), "MNG02": P(mng02), "WAMNG": P(0), "WEMNG": P(0), "_line": n,
                             **_meta(it.changed or s.created)})

        for dl in sc.deliveries:
            items_total = sum(di.lfimg for di in dl.items)
            weight = sum(MAT[next(i for i in s.items if i.ebelp == di.ebelp).matnr][7] * di.lfimg for di in dl.items)
            done = dl.actual_gi is not None
            likp.append({"VBELN": dl.vbeln, "LFART": "NLCC" if inter else "NL", "VSTEL": s.reswk, "VKORG": PLANT_CC[s.reswk],
                         "KUNNR": PLANT_CUSTOMER[s.werks], "ERDAT": dl.created,
                         "LFDAT": dl.planned_gi + timedelta(days={"0001": 3, "0004": 35, "0006": 4}[dl.traty]),
                         "WADAT": dl.planned_gi, "WADAT_IST": dl.actual_gi, "WBSTK": "C" if done else "A", "TRATY": dl.traty,
                         "BOLNR": (f"BOL{dl.vbeln[-6:]}" if dl.traty != "0006" else f"AWB{rnd.randint(10_000_000, 99_999_999)}") if done else "",
                         "BTGEW": weight.quantize(P("0.001")), "GEWEI": "KG", **_meta(dl.actual_gi or dl.created)})
            assert items_total > 0
            for di in dl.items:
                it = next(i for i in s.items if i.ebelp == di.ebelp)
                m = MAT[it.matnr]
                base = {"VBELN": dl.vbeln, "PSTYV": "NLC" if inter else "NLN", "MATNR": it.matnr, "ARKTX": m[1], "WERKS": s.reswk,
                        "LGORT": "1000", "MEINS": m[5], "VGBEL": s.ebeln, "VGPOS": "0" + di.ebelp, "VGTYP": "V"}
                meta = _meta(dl.created)
                if di.split:
                    lips.append({**base, "POSNR": di.posnr, "CHARG": "", "LFIMG": P(di.lfimg), "UECHA": "000000", "KCMENG": P(di.lfimg), **meta})
                    for sub, qty, charg in di.split:
                        lips.append({**base, "POSNR": sub, "CHARG": charg, "LFIMG": P(qty), "UECHA": di.posnr, "KCMENG": P(0), **meta})
                else:
                    lips.append({**base, "POSNR": di.posnr, "CHARG": di.charg, "LFIMG": P(di.lfimg), "UECHA": "000000", "KCMENG": P(0), **meta})

        for md in sc.docs:
            for z, ln in enumerate(md.lines, start=1):
                it = next(i for i in s.items if i.ebelp == ln.ebelp)
                m = MAT[it.matnr]
                mt = MT[ln.bwart]
                cc = PLANT_CC[ln.plant]
                std_usd = m[6]
                local_price = {"USD": P(std_usd), "EUR": eur(std_usd), "JPY": jpy(std_usd)}[CC_CURR[cc]]
                gi = mt[2] == "GI"
                shkzg = ("H" if gi else "S") if not mt[4] else ("S" if gi else "H")
                rec = {"MBLNR": md.mblnr, "MJAHR": str(md.budat.year), "ZEILE": f"{z:04d}", "BWART": ln.bwart, "XAUTO": ln.xauto,
                       "MATNR": it.matnr, "WERKS": ln.plant, "LGORT": "1000", "CHARG": ln.charg, "SHKZG": shkzg, "MENGE": P(ln.qty),
                       "MEINS": m[5], "DMBTR": (local_price * ln.qty).quantize(P("0.01")), "WAERS": CC_CURR[cc], "BUKRS": cc,
                       "EBELN": s.ebeln, "EBELP": ln.ebelp, "VBELN_IM": ln.vbeln or "", "VBELP_IM": ln.vbelp or "",
                       "SMBLN": ln.reverses[0] if ln.reverses else "", "SJAHR": str(md.budat.year) if ln.reverses else "",
                       "SMBLP": ln.reverses[1] if ln.reverses else "", "UMWRK": s.werks if gi else "",
                       "BUDAT": md.budat, "CPUDT": md.budat, "USNAM": md.usnam, **_meta(md.budat)}
                matdoc.append(rec)
                key = (s.ebeln, ln.ebelp)
                signed = P(ln.qty) * mt[3]
                if gi:
                    sap_issued[key] = sap_issued.get(key, P(0)) + signed
                else:
                    sap_received[key] = sap_received.get(key, P(0)) + signed
                ekbe.append({"EBELN": s.ebeln, "EBELP": ln.ebelp, "ZEKKN": "00", "VGABE": "6" if gi else "1", "GJAHR": rec["MJAHR"],
                             "BELNR": md.mblnr, "BUZEI": rec["ZEILE"], "BEWTP": "U" if gi else "E", "BWART": ln.bwart,
                             "BUDAT": md.budat, "MENGE": P(ln.qty), "SHKZG": "H" if mt[4] else "S", "DMBTR": rec["DMBTR"],
                             "WAERS": rec["WAERS"], "MATNR": it.matnr, "WERKS": ln.plant, "VBELN_ST": ln.vbeln or "",
                             "VBELP_ST": ln.vbelp or "", **_meta(md.budat)})

        for bl in sc.bills:
            bcur = cur
            net_total = P(0)
            for posnr, vgbel, vgpos, ebeln, ebelp, qty in bl.lines:
                it = next(i for i in s.items if i.ebelp == ebelp)
                net = (it.netpr * qty / it.peinh).quantize(P("0.01"))
                net_total += net
                vbrp.append({"VBELN": bl.vbeln, "POSNR": posnr, "FKIMG": P(qty), "VRKME": MAT[it.matnr][5], "NETWR": net,
                             "MATNR": it.matnr, "WERKS": s.reswk, "VGBEL": vgbel, "VGPOS": vgpos, "AUBEL": ebeln, "AUPOS": "0" + ebelp,
                             **_meta(bl.fkdat)})
            vbrk.append({"VBELN": bl.vbeln, "FKART": bl.fkart, "VBTYP": "6" if bl.fkart == "IVS" else "5", "WAERK": bcur,
                         "VKORG": PLANT_CC[s.reswk], "FKDAT": bl.fkdat, "BUKRS": PLANT_CC[s.reswk], "KUNAG": PLANT_CUSTOMER[s.werks],
                         "NETWR": net_total, "KURRF": _fx_on(bcur, bl.fkdat), "FKSTO": bl.fksto, "SFAKN": bl.sfakn,
                         **_meta(bl.fkdat if not bl.fksto else bl.fkdat + timedelta(days=2))})

    # SAP's own cumulative counters on the schedule lines (first line carries them, as SAP does for one-line items)
    for e in eket:
        if e["_line"] == 1:
            k = (e["EBELN"], e["EBELP"])
            e["WAMNG"] = sap_issued.get(k, P(0))
            e["WEMNG"] = sap_received.get(k, P(0))
        del e["_line"]

    # unrelated movements (must be excluded by silver)
    for mblnr, budat, bwart, matnr, plant, qty in NOISE_MOVEMENTS:
        cc = PLANT_CC[plant]
        matdoc.append({"MBLNR": mblnr, "MJAHR": str(budat.year), "ZEILE": "0001", "BWART": bwart, "XAUTO": "", "MATNR": matnr,
                       "WERKS": plant, "LGORT": "1000", "CHARG": "", "SHKZG": "H", "MENGE": P(qty), "MEINS": MAT[matnr][5],
                       "DMBTR": P(MAT[matnr][6] * qty), "WAERS": CC_CURR[cc], "BUKRS": cc, "EBELN": "", "EBELP": "",
                       "VBELN_IM": "", "VBELP_IM": "", "SMBLN": "", "SJAHR": "", "SMBLP": "", "UMWRK": "", "BUDAT": budat,
                       "CPUDT": budat, "USNAM": "WM-RF-USER", **_meta(budat)})

    # replayed rows (exact SAP content, newer landing metadata)
    def replay(rows, keyf, keys):
        for k in keys:
            src = next(r for r in rows if keyf(r) == k)
            rows.append({**src, **_replay_meta()})
    replay(matdoc, lambda r: (r["MBLNR"], r["ZEILE"]), MATDOC_REPLAY)
    replay(lips, lambda r: (r["VBELN"], r["POSNR"]), LIPS_REPLAY)
    replay(ekbe, lambda r: (r["BELNR"], r["BUZEI"]), EKBE_REPLAY)
    replay(vbrp, lambda r: (r["VBELN"], r["POSNR"]), VBRP_REPLAY)

    out["bronze_sap_marc"] = list(marc.values())
    out["bronze_sap_ekko"] = ekko
    out["bronze_sap_ekpo"] = ekpo
    out["bronze_sap_eket"] = eket
    out["bronze_sap_ekbe"] = ekbe
    out["bronze_sap_likp"] = likp
    out["bronze_sap_lips"] = lips
    out["bronze_sap_matdoc"] = matdoc
    out["bronze_sap_vbrk"] = vbrk
    out["bronze_sap_vbrp"] = vbrp
    out["bronze_sap_tcurr"] = [{"KURST": "M", "FCURR": f, "TCURR": t, "GDATU": str(99999999 - int(d.strftime("%Y%m%d"))),
                                "UKURS": u, "FFACT": ff, "TFACT": tf, **full} for f, t, d, u, ff, tf in FX]

    out["ref_movement_type"] = [{"BWART": m[0], "movement_name": m[1], "movement_class": m[2], "quantity_sign": m[3],
                                 "is_reversal": m[4], "reverses_bwart": m[5], "procedure": m[6], "transfer_scope": m[7]} for m in MOVEMENT_TYPES]
    out["ref_plant_geo"] = [{"WERKS": p[0], "latitude": p[6], "longitude": p[7], "plant_role": p[8]} for p in PLANTS]
    out["ref_extract_control"] = extract_control()
    out["ref_lifecycle_status"] = LIFECYCLE
    out["ref_metric_dictionary"] = METRICS
    return out


def _fx_on(cur: str, d: date) -> Decimal:
    if cur == "USD":
        return P("1.00000")
    rates = [(vf, u / ff * tf) for f, t, vf, u, ff, tf in FX if f == cur and vf <= d]
    return max(rates)[1].quantize(P("0.00001"))


# ---------------------------------------------------------------------------------------------------------------------
# Common definitions (reference content)
# ---------------------------------------------------------------------------------------------------------------------
LIFECYCLE = [
    {"status": "Cancelled", "precedence": 1, "stage_no": 9, "rule": "Item (or header) deletion indicator = L and nothing dispatched",
     "meaning": "The transfer requirement was withdrawn before shipment", "is_open": False},
    {"status": "Completed", "precedence": 2, "stage_no": 7, "rule": "received_qty >= requested_qty > 0",
     "meaning": "Everything requested has been received at the receiving plant", "is_open": False},
    {"status": "Administratively closed", "precedence": 3, "stage_no": 8, "rule": "Delivery-completed indicator (ELIKZ = X) set while received_qty < requested_qty",
     "meaning": "No further shipments expected; any remainder will not ship (stock still in transit is reported)", "is_open": False},
    {"status": "Partially received", "precedence": 4, "stage_no": 6, "rule": "received_qty > 0",
     "meaning": "Part of the requested quantity has arrived", "is_open": True},
    {"status": "Fully shipped / in transit", "precedence": 5, "stage_no": 5, "rule": "shipped_qty >= requested_qty and received_qty = 0",
     "meaning": "Everything has been dispatched, nothing received yet", "is_open": True},
    {"status": "Partially shipped", "precedence": 6, "stage_no": 4, "rule": "shipped_qty > 0",
     "meaning": "Part of the requested quantity has been dispatched", "is_open": True},
    {"status": "Delivery created", "precedence": 7, "stage_no": 3, "rule": "delivery_qty > 0 and shipped_qty = 0",
     "meaning": "An outbound delivery exists, goods issue not yet posted", "is_open": True},
    {"status": "Confirmed", "precedence": 8, "stage_no": 2, "rule": "confirmed_qty > 0",
     "meaning": "Availability check has committed (part of) the quantity", "is_open": True},
    {"status": "Created", "precedence": 9, "stage_no": 1, "rule": "otherwise",
     "meaning": "STO created, not yet confirmed", "is_open": True},
]


def _m(mid, name, cat, definition, src, formula, unit, stage, check, grain="STO item"):
    return {"metric_id": mid, "business_measure": name, "category": cat, "definition": definition, "sap_source": src,
            "formula": formula, "grain": grain, "unit": unit, "lifecycle_stage": stage, "recon_check": check,
            "reuse_note": "Defined on SAP standard objects only; division, plant and company code are dimensions, never filters.",
            "version": "1.0"}


METRICS = [
    _m("requested_qty", "Requested quantity", "Quantity", "Inventory requested by the receiving plant on active (not cancelled) STO items.",
       "EKPO.MENGE, EKPO.LOEKZ, EKKO.LOEKZ (latest CDC version)", "MENGE when LOEKZ <> 'L' else 0", "Base unit", "Creation", "REQ_QTY"),
    _m("confirmed_qty", "Confirmed quantity", "Quantity", "Quantity the availability check committed for the STO.",
       "EKET.MNG02", "Σ MNG02 over schedule lines", "Base unit", "Confirmation", "CONF_QTY"),
    _m("delivery_qty", "In delivery", "Quantity", "Quantity on outbound deliveries created for the STO item.",
       "LIPS.LFIMG, LIPS.UECHA, LIPS.VGBEL/VGPOS", "Σ LFIMG over goods-movement-relevant items (batch-split main items excluded)", "Base unit", "Delivery processing", "DLV_QTY"),
    _m("shipped_qty", "Dispatched quantity", "Quantity", "Inventory that has physically left the supplying plant (goods issue), net of reversals.",
       "MATDOC.BWART 641/643/351/647 (+) and 642/644/352/648 (−), deduplicated by MBLNR/MJAHR/ZEILE", "Σ MENGE × sign over GI movements", "Base unit", "Goods issue", "GI_NET"),
    _m("received_qty", "Received quantity", "Quantity", "Inventory posted into stock at the receiving plant, net of GR reversals.",
       "MATDOC.BWART 101 (+) / 102 (−) with EBELN, deduplicated", "Σ MENGE × sign over GR movements", "Base unit", "Goods receipt", "GR_NET"),
    _m("in_transit_qty", "In transit", "Quantity", "Dispatched but not yet received: stock in transit between the plants.",
       "MATDOC GI and GR movements", "max(shipped − received, 0)", "Base unit", "In transit", "IN_TRANSIT"),
    _m("awaiting_shipment_qty", "Awaiting shipment", "Quantity", "Requested quantity still to be dispatched on open items.",
       "EKPO.MENGE/ELIKZ/LOEKZ, MATDOC GI", "max(requested − shipped, 0); 0 when cancelled or delivery completed", "Base unit", "Before goods issue", "AWAITING"),
    _m("open_delivery_qty", "Delivered not issued", "Quantity", "On a delivery but goods issue not yet posted.",
       "LIPS.LFIMG, MATDOC GI", "max(delivery − shipped, 0)", "Base unit", "Delivery processing", "DLV_QTY"),
    _m("closed_short_qty", "Closed short", "Quantity", "Requested quantity that will not ship because the item was administratively closed.",
       "EKPO.ELIKZ", "max(requested − shipped, 0) when ELIKZ = X", "Base unit", "Closure", "BALANCE"),
    _m("outstanding_transfer_qty", "Outstanding transfer requirement", "Quantity", "What the receiving plant is still waiting for: awaiting shipment plus in transit.",
       "Derived", "awaiting_shipment + in_transit", "Base unit", "Any open stage", "BALANCE"),
    _m("billed_qty", "Intercompany billed quantity", "Quantity", "Quantity invoiced between the legal entities (intercompany only).",
       "VBRP.FKIMG, VBRK.FKART/FKSTO", "Σ FKIMG on IV documents not cancelled; IVS cancellations excluded", "Base unit", "Billing", "BILLED_QTY"),
    _m("unbilled_shipped_qty", "Dispatched not billed", "Quantity", "Intercompany quantity that left the supplying entity without an effective invoice.",
       "MATDOC GI, VBRP", "max(shipped − billed, 0) for intercompany", "Base unit", "Billing", "BILLED_QTY"),
    _m("in_transit_value_usd", "In-transit value (USD)", "Value", "Value of the stock in transit, converted to USD at the as-of rate.",
       "EKPO.NETPR/PEINH, EKKO.WAERS, TCURR (M)", "in_transit × NETPR / PEINH × rate(doc currency → USD, as-of)", "USD", "In transit", "VALUE_USD"),
    _m("awaiting_value_usd", "Awaiting-shipment value (USD)", "Value", "Value still to be dispatched.",
       "EKPO.NETPR/PEINH, TCURR", "awaiting × NETPR / PEINH × rate", "USD", "Before goods issue", "VALUE_USD"),
    _m("ordered_value_usd", "Requested value (USD)", "Value", "Value of the requested quantity.",
       "EKPO.NETPR/PEINH, TCURR", "requested × NETPR / PEINH × rate", "USD", "Creation", "VALUE_USD"),
    _m("in_transit_age_days", "In-transit age", "Ageing", "Days since the oldest goods issue that has not been received (FIFO), at the as-of date.",
       "MATDOC.BUDAT of GI lines, ref_extract_control", "as_of − posting date of the first GI whose cumulative quantity exceeds received", "Days", "In transit", "IN_TRANSIT"),
    _m("lifecycle_status", "Lifecycle status", "Status", "Where the STO item is in its lifecycle; one deterministic rule set (ref_lifecycle_status).",
       "Derived from the measures above + EKPO.LOEKZ/ELIKZ", "First matching rule in precedence order", "Status", "All", "BALANCE"),
    _m("transfer_type", "Transfer type", "Status", "Intracompany when supplying and receiving plants belong to the same company code, else intercompany.",
       "EKKO.RESWK, EKPO.WERKS, T001W.BWKEY → T001K.BUKRS", "company_code(supplying) = company_code(receiving)", "Category", "All", "TYPE_CONSISTENCY"),
]


EXPECTED = {(sc.sto.ebeln, ebelp): exp for sc in SCENARIOS for ebelp, exp in sc.expected.items()}
STORIES = {sc.sto.ebeln: sc.story for sc in SCENARIOS}

if __name__ == "__main__":
    tables = build()
    for name, rows in tables.items():
        print(f"{name:28s} {len(rows):4d}")
