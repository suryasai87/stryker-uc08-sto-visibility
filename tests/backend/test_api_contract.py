"""API contract with every store unavailable: reads never 500 (labeled synthetic), writes fail loudly."""
import pytest

from backend import views, warehouse
from tests.backend.conftest import ADMIN, VIEWER, as_user

READS = ["/api/me", "/api/overview", "/api/stos", "/api/stos?status=Completed", "/api/stos/4900012005", "/api/in-transit",
         "/api/in-transit?min_age=30", "/api/lanes", "/api/reconciliation",
         "/api/reconciliation/records?check_id=GI_NET&sto_item_key=4900012005-00010", "/api/metrics", "/api/data-model",
         "/api/platform/resources", "/api/exceptions", "/api/exceptions/1", "/api/notifications", "/api/admin/config",
         "/api/admin/refresh", "/api/admin/status", "/api/admin/roles"]


@pytest.mark.parametrize("path", READS)
def test_reads_never_500_when_everything_is_down(client, path):
    r = client.get(path, headers=as_user(ADMIN))
    assert r.status_code == 200, (path, r.text[:300])
    body = r.json()
    assert body["source"] in ("synthetic", "catalog"), body.get("source")


def test_snapshot_fallback_carries_real_shapes(client):
    ov = client.get("/api/overview", headers=as_user(VIEWER)).json()
    assert ov["source"] == "synthetic" and ov["data"]["totals"]["item_count"] == 35
    det = client.get("/api/stos/4900012005", headers=as_user(VIEWER)).json()["data"]
    assert det["items"][0]["lifecycle_status"] == "Fully shipped / in transit"
    assert [s["stage"] for s in det["items"][0]["timeline"]] == ["Created", "Confirmed", "Delivery", "Goods issue", "In transit", "Goods receipt", "Closed"]
    rec = client.get("/api/reconciliation", headers=as_user(VIEWER)).json()["data"]
    assert rec["passed"] == rec["total"] == 20
    drill = client.get("/api/reconciliation/records?check_id=GI_NET&sto_item_key=4900012005-00010", headers=as_user(VIEWER)).json()["data"]
    reasons = [r["_reason"] for r in drill["records"]["matdoc"]]
    assert any("duplicate landing" in x for x in reasons) and any("reversal of" in x for x in reasons)


def test_reads_survive_a_raising_warehouse(client, monkeypatch):
    from backend import settings
    settings.reset_for_tests(disable_lakebase=True, disable_warehouse=False, warehouse_id="wh", bootstrap_admins=(ADMIN,), on_apps=True)

    def boom(*_a, **_k):
        raise warehouse.WarehouseUnavailable("simulated outage")
    monkeypatch.setattr(warehouse, "_execute", boom)
    for p in ["/api/overview", "/api/stos", "/api/lanes", "/api/reconciliation", "/api/metrics", "/api/data-model"]:
        r = client.get(p, headers=as_user(VIEWER))
        assert r.status_code == 200 and r.json()["source"] == "synthetic", p
        assert "warehouse unavailable" in r.json().get("note", "").lower() or p == "/api/data-model"


def test_unexpected_bug_in_a_read_degrades_instead_of_500(client, monkeypatch):
    calls = {"n": 0}
    real = views.overview

    def flaky(items):
        calls["n"] += 1
        if calls["n"] == 1:
            raise KeyError("simulated bug")
        return real(items)
    monkeypatch.setattr(views, "overview", flaky)
    r = client.get("/api/overview", headers=as_user(VIEWER))
    assert r.status_code == 200 and r.json()["source"] == "synthetic" and "recovered" in r.json()["note"]


def test_bad_read_parameters_are_400_or_404(client):
    assert client.get("/api/stos/abc", headers=as_user(VIEWER)).status_code == 400
    assert client.get("/api/stos/4999999999", headers=as_user(VIEWER)).status_code == 404
    assert client.get("/api/reconciliation/records?check_id=NOPE&sto_item_key=4900012005-00010", headers=as_user(VIEWER)).status_code == 400
    assert client.get("/api/reconciliation/records?check_id=GI_NET&sto_item_key=x", headers=as_user(VIEWER)).status_code == 400


def test_no_identity_is_401(client):
    assert client.get("/api/me").status_code == 401


def test_writes_need_the_right_role(client):
    body = {"decision": "approve", "reason": "looks right", "expected_version": 1}
    assert client.post("/api/exceptions/1/decision", json=body, headers=as_user(VIEWER)).status_code == 403
    assert client.post("/api/exceptions/1/assign", json={"owner_email": "a@b.co"}, headers=as_user(VIEWER)).status_code == 403
    assert client.post("/api/exceptions/1/comment", json={"text": "x"}, headers=as_user(VIEWER)).status_code == 403
    assert client.post("/api/exceptions/detect", headers=as_user(VIEWER)).status_code == 403
    assert client.post("/api/admin/roles", json={"email": "a@b.co", "role": "viewer", "action": "grant", "reason": "abc"}, headers=as_user(VIEWER)).status_code == 403
    assert client.put("/api/admin/config", json={"rule_code": "SLA", "param": "p1_hours", "value": 24, "reason": "abc"}, headers=as_user(VIEWER)).status_code == 403
    assert client.post("/api/admin/refresh", headers=as_user(VIEWER)).status_code == 403


def test_view_as_never_escalates_and_restricts_admins(client):
    me = client.get("/api/me", headers={**as_user(ADMIN), "X-View-As-Role": "plant_ops"}).json()["data"]
    assert me["is_admin"] and me["effective_roles"] == ["plant_ops"] and not me["permissions"]["admin"]
    me = client.get("/api/me", headers={**as_user(VIEWER), "X-View-As-Role": "admin"}).json()["data"]
    assert me["effective_roles"] == ["viewer"]
    r = client.post("/api/exceptions/1/decision", json={"decision": "approve", "reason": "fine"}, headers={**as_user(ADMIN), "X-View-As-Role": "viewer"})
    assert r.status_code == 403


def test_invalid_write_input_is_400(client):
    h = as_user(ADMIN)
    assert client.post("/api/exceptions/1/decision", json={"decision": "maybe", "reason": "abc"}, headers=h).status_code == 400
    assert client.post("/api/exceptions/1/decision", json={"decision": "approve", "reason": ""}, headers=h).status_code == 400
    assert client.post("/api/exceptions/1/assign", json={"owner_email": "not-an-email"}, headers=h).status_code == 400
    assert client.post("/api/exceptions/1/status", json={"status": "Done"}, headers=h).status_code == 400
    assert client.post("/api/exceptions/1/comment", json={"text": "   "}, headers=h).status_code == 400
    assert client.post("/api/admin/roles", json={"email": "a@b.co", "role": "boss", "action": "grant", "reason": "abc"}, headers=h).status_code == 400
    assert client.post("/api/admin/roles", json={"email": "a@b.co", "role": "viewer", "action": "grant", "reason": ""}, headers=h).status_code == 400
    assert client.put("/api/admin/config", json={"rule_code": "X", "param": "y", "value": 1, "reason": "abc"}, headers=h).status_code == 400
    assert client.put("/api/admin/config", json={"rule_code": "IN_TRANSIT_OVERDUE", "param": "enabled", "value": 5, "reason": "abc"}, headers=h).status_code == 400
    assert client.put("/api/admin/config", json={"rule_code": "SLA", "param": "p1_hours", "value": -1, "reason": "abc"}, headers=h).status_code == 400


def test_writes_fail_loudly_when_lakebase_is_down(client):
    h = as_user(ADMIN)
    assert client.post("/api/exceptions/1/decision", json={"decision": "approve", "reason": "ok fine"}, headers=h).status_code == 503
    assert client.post("/api/exceptions/1/assign", json={"owner_email": "owner@example.com"}, headers=h).status_code == 503
    assert client.post("/api/exceptions/1/status", json={"status": "In progress"}, headers=h).status_code == 503
    assert client.post("/api/exceptions/1/comment", json={"text": "hello"}, headers=h).status_code == 503
    assert client.post("/api/exceptions/detect", headers=h).status_code == 503  # never detects on the snapshot
    assert client.post("/api/notifications/run-reminders", headers=h).status_code == 503
    assert client.post("/api/admin/roles", json={"email": "a@b.co", "role": "viewer", "action": "grant", "reason": "abc"}, headers=h).status_code == 503
    assert client.put("/api/admin/config", json={"rule_code": "SLA", "param": "p1_hours", "value": 24, "reason": "abc"}, headers=h).status_code == 503
    assert client.post("/api/admin/refresh", headers=h).status_code == 503  # no job id configured
    assert client.post("/api/admin/serving-sync", headers=h).status_code == 503


def test_values_are_redacted_for_plant_logistics(client):
    h = {**as_user(ADMIN), "X-View-As-Role": "plant_ops"}
    body = client.get("/api/stos", headers=h).json()
    assert body["values_restricted"] is True
    it = body["data"]["items"][0]
    assert it["in_transit_value_usd"] is None and it["unit_price_doc"] is None and it["in_transit_qty"] is not None
    full = client.get("/api/stos", headers=as_user(VIEWER)).json()
    assert full["values_restricted"] is False and full["data"]["items"][0]["ordered_value_usd"] is not None


def test_spa_fallback_and_unknown_api(client):
    assert client.get("/api/does-not-exist", headers=as_user(VIEWER)).status_code == 404
