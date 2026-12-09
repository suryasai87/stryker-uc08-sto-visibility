"""Identity, redaction, notifications, ER model and data-path units."""
import json

from backend import er_model, identity, notify, redact, views
from backend.model import catalog
from backend import data


def test_permission_matrix():
    u = identity.User(email="x@example.com", roles={"plant_ops"})
    assert u.can("comment") and u.can("update_status") and not u.can("assign") and not u.can("decide") and not u.can("see_values")
    f = identity.User(email="x@example.com", roles={"finance"})
    assert f.can("decide") and not f.can("assign") and f.can("see_values")
    v = identity.User(email="x@example.com", roles=set())
    assert v.effective_roles == {"viewer"} and v.can("read") and not v.can("comment")
    a = identity.User(email="x@example.com", roles={"admin"}, is_admin=True, view_as="viewer")
    assert a.effective_roles == {"viewer"} and not a.can("admin")


def test_redaction_is_recursive_and_role_based():
    payload = {"items": [{"in_transit_value_usd": 10.0, "in_transit_qty": 5, "nested": {"NETPR": 3}}], "value_usd": 1}
    plant = identity.User(email="p@example.com", roles={"plant_ops"})
    out = redact.rows(payload, plant)
    assert out["items"][0]["in_transit_value_usd"] is None and out["items"][0]["in_transit_qty"] == 5
    assert out["items"][0]["nested"]["NETPR"] is None and out["value_usd"] is None
    assert redact.rows(payload, identity.User(email="v@example.com", roles=set())) == payload


def test_adaptive_card_shape():
    card = notify.adaptive_card("Subject", "Body", {"Lane": "US01 → US05", "Empty": None}, "https://x")
    c = card["attachments"][0]
    assert card["type"] == "message" and c["contentType"] == "application/vnd.microsoft.card.adaptive"
    assert c["content"]["type"] == "AdaptiveCard" and c["content"]["actions"][0]["url"] == "https://x"
    facts = c["content"]["body"][2]["facts"]
    assert facts == [{"title": "Lane", "value": "US01 → US05"}]


class FakeCursor:
    def __init__(self):
        self.calls = []

    def execute(self, sql, params=None):
        self.calls.append((sql, params))

    def fetchone(self):
        return {"message_id": 7}


def test_notifications_are_simulated_and_recorded_when_no_adapter():
    cur = FakeCursor()
    out = notify.send(cur, case_id=3, case_ref="EX-0003", trigger="assigned", channel="email", recipient="o@example.com",
                      recipient_role="plant_ops", subject="s", body="b")
    assert out["status"] == "SIMULATED" and out["message_id"] == 7
    sql, params = cur.calls[0]
    assert "notification_outbox" in sql and "SIMULATED" in params
    out = notify.send(cur, case_id=3, case_ref="EX-0003", trigger="detected", channel="teams", recipient="role:plant_ops",
                      recipient_role="plant_ops", subject="s", body="b", facts={"k": "v"})
    assert out["status"] == "SIMULATED" and json.loads(cur.calls[-1][1][7])["attachments"]


def test_data_model_domains_cover_every_table_once_and_relationships_resolve():
    dm = er_model.build()
    ids = [t["table"] for s in dm["schemas"] for t in s["tables"]] + [f"{t['schema']}.{t['name']}" for t in dm["lakebase"]["tables"]]
    placed = [t for d in dm["domains"] for t in d["tables"]]
    assert sorted(placed) == sorted(ids) and len(set(placed)) == len(placed)
    assert len(ids) == len(catalog.TABLES) + len(catalog.LAKEBASE)
    assert {n["id"] for n in dm["architecture"]["nodes"]} >= {"sap", "bronze", "silver", "gold", "lakebase", "app"}
    for e in dm["architecture"]["edges"]:
        assert e["from"] in {n["id"] for n in dm["architecture"]["nodes"]} and e["to"] in {n["id"] for n in dm["architecture"]["nodes"]}


def _cols(table: str) -> set:
    if table.startswith("lb:"):
        from backend import migrations
        ddl = " ".join(migrations.ddl("s"))
        name = table[3:]
        if name in catalog.SERVING_TABLES:
            return {c[0] for c in catalog.BY_NAME[catalog.SERVING_TABLES[name]]["columns"]}
        seg = ddl[ddl.index(f"s.{name} ("):]
        return {w.strip(" (,") for w in seg[: seg.index(")\n") if ")\n" in seg else 4000].split()}
    return {c[0] for c in catalog.BY_NAME[table]["columns"]}


def test_declared_relationships_point_at_real_columns():
    for frm, to, label in catalog.RELATIONSHIPS:
        for end in (frm, to):
            table, cols = er_model._split(end)
            names = cols.strip("()").split(",")
            have = _cols(table)
            for n in names:
                assert n.strip() in have, (end, n, label)


def test_primary_keys_exist():
    for spec in catalog.TABLES:
        cols = {c[0] for c in spec["columns"]}
        assert spec["primary_key"] and set(spec["primary_key"]) <= cols, spec["name"]


def test_gold_snapshot_primary_keys_are_unique():
    t = data.snapshot()["tables"]
    for spec in catalog.SILVER + catalog.GOLD:
        rows = t[spec["name"]]
        keys = [tuple(r[k] for k in spec["primary_key"]) for r in rows]
        assert len(keys) == len(set(keys)), spec["name"]


def test_timeline_marks_reversals_and_states():
    t = data.snapshot()["tables"]
    item = next(i for i in t["gold_sto_item"] if i["sto_item_key"] == "4900012007-00010")
    stages = views.timeline(item, t["silver_delivery_item"], t["silver_goods_movement"], t["silver_billing_item"])
    gr = next(s for s in stages if s["stage"] == "Goods receipt")
    assert any(e["reversal"] for e in gr["events"]) and any(e["reversed"] for e in gr["events"])
    assert next(s for s in stages if s["stage"] == "In transit")["state"] == "current"


def test_overview_sums_only_gold_items():
    items = data.snapshot()["tables"]["gold_sto_item"]
    ov = views.overview(items)
    assert ov["totals"]["in_transit_qty"] == sum(i["in_transit_qty"] for i in items)
    assert sum(b["items"] for b in ov["by_status"]) == len(items)
    assert sum(d["in_transit_qty"] for d in ov["by_division"]) == ov["totals"]["in_transit_qty"]


def test_drill_annotation_flags_excluded_rows():
    t = data.snapshot()["tables"]
    lips = [r for r in t["bronze_sap_lips"] if r["VGBEL"] == "4900012001" and r["VGPOS"] == "000010"]
    out = views._annotate("lips", lips)
    assert [r["_counted"] for r in out].count(False) == 1 and any("batch-split main" in r["_reason"] for r in out)
    vbrp = [r for r in t["bronze_sap_vbrp"] if r["AUBEL"] == "4900022003"]
    out = views._annotate("vbrp", vbrp, {h["VBELN"]: h for h in t["bronze_sap_vbrk"]})
    assert sum(1 for r in out if r["_counted"]) == 1
