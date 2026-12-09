"""Live checks against the workspace and the DEPLOYED app (run: .venv/bin/python -m pytest tests/live -m live -q).

* UC gold equals the independent oracle for every STO item; every reconciliation check PASS; every column commented.
* Every /api endpoint the UI calls returns 200 with real (non-synthetic) data, using the OAuth bearer.
* End-to-end workflow on the deployed app with its Lakebase effect verified: decision (400 / 403 / 409 / 200) →
  history row, assignment → outbox row, override, comment, threshold change → config_history, role grant/revoke →
  role_audit with the last-admin guard, refresh job triggered from the app → job_trigger_log + a SUCCESS run.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("DATABRICKS_PROFILE", "fevm-serverless-stable-bico5u")
os.environ.setdefault("DATABRICKS_WAREHOUSE_ID", "caa78c73ee203340")
os.environ.setdefault("LAKEBASE_ENDPOINT", "projects/stryker-demo/branches/production/endpoints/primary")
os.environ["UC08_SKIP_STARTUP"] = "1"

from backend import lakebase, settings, warehouse  # noqa: E402
from backend.model import catalog  # noqa: E402
from pipeline.synth import generate  # noqa: E402
from tests.data import oracle  # noqa: E402

pytestmark = pytest.mark.live
APP = "stryker-uc08-sto-visibility"
TEST_EMAIL = "uc08.live-test.planner@example.com"


def _cli(*args):
    return json.loads(subprocess.run(["databricks", *args, "-o", "json"], capture_output=True, text=True, check=True).stdout)


@pytest.fixture(scope="module")
def app():
    a = _cli("apps", "get", APP, "--profile", "fevm-serverless-stable-bico5u")
    tok = _cli("auth", "token", "--profile", "fevm-serverless-stable-bico5u-oauth")["access_token"]
    c = httpx.Client(base_url=a["url"], headers={"Authorization": f"Bearer {tok}"}, timeout=90)
    yield c
    c.close()


def pg(sql, params=()):
    s = settings.get().pg_schema
    with lakebase.conn() as c, c.cursor() as cur:
        cur.execute(sql.replace("{s}", s), params)
        return cur.fetchall() if cur.description else []


# ---------------------------------------------------------------------------------------------------------------------
def test_gold_equals_the_independent_oracle():
    o = oracle.compute(generate.build())
    rows = warehouse.query(f"SELECT * FROM {warehouse.table('gold_sto_item')}", cache=False)
    assert len(rows) == len(o)
    names = {"status": "lifecycle_status", "requested": "requested_qty", "confirmed": "confirmed_qty", "delivery": "delivery_qty",
             "shipped": "shipped_qty", "received": "received_qty", "in_transit": "in_transit_qty", "awaiting": "awaiting_shipment_qty",
             "closed_short": "closed_short_qty", "age": "in_transit_age_days", "billed": "billed_qty", "unbilled": "unbilled_shipped_qty",
             "transfer_type": "transfer_type", "balance": "balance_ok"}
    for r in rows:
        want = o[(r["sto_number"], r["sto_item"])]
        for k, col in names.items():
            assert r[col] == want[k], (r["sto_item_key"], k, r[col], want[k])


def test_reconciliation_all_pass_and_every_column_commented():
    rec = warehouse.query(f"SELECT check_id, status FROM {warehouse.table('gold_reconciliation')}", cache=False)
    assert len(rec) == 20 and all(r["status"] == "PASS" for r in rec), rec
    items = warehouse.query(f"SELECT status FROM {warehouse.table('gold_reconciliation_item')}", cache=False)
    assert all(r["status"] == "PASS" for r in items)
    s = settings.get()
    unc = warehouse.query(f"SELECT table_name, column_name FROM {s.catalog}.information_schema.columns WHERE table_schema = :s "
                          f"AND (comment IS NULL OR trim(comment) = '')", {"s": s.uc_schema}, cache=False)
    assert unc == []
    tables = warehouse.query(f"SELECT table_name, comment FROM {s.catalog}.information_schema.tables WHERE table_schema = :s", {"s": s.uc_schema}, cache=False)
    assert all(t["comment"] for t in tables) and len(tables) == len(catalog.TABLES)


def test_declared_relationships_resolve_against_live_columns(app):
    dm = app.get("/api/data-model").json()
    assert dm["source"] == "warehouse" and dm["data"]["sources"] == {"unity_catalog": "warehouse", "lakebase": "lakebase"}
    cols = {t["table"]: {c["name"] for c in t["columns"]} for sc in dm["data"]["schemas"] for t in sc["tables"]}
    cols.update({f"{t['schema']}.{t['name']}": {c["name"] for c in t["columns"]} for t in dm["data"]["lakebase"]["tables"]})
    rels = dm["data"]["relationships"]
    assert len(rels) == len(catalog.RELATIONSHIPS)
    for r in rels:
        for end in (r["from"], r["to"]):
            table, _, c = end.partition(".(") if ".(" in end else (end.rsplit(".", 1)[0], ".", end.rsplit(".", 1)[1])
            for col in c.strip("()").split(","):
                assert col.strip() in cols[table], (end, col)


UI_READS = ["/", "/api/me", "/api/overview", "/api/stos", "/api/stos/4900012005", "/api/in-transit", "/api/lanes", "/api/reconciliation",
            "/api/reconciliation/records?check_id=GI_NET&sto_item_key=4900012005-00010", "/api/metrics", "/api/data-model",
            "/api/platform/resources", "/api/exceptions", "/api/exceptions/1", "/api/notifications", "/api/admin/roles",
            "/api/admin/config", "/api/admin/refresh", "/api/admin/status"]


@pytest.mark.parametrize("path", UI_READS)
def test_every_ui_endpoint_is_200_with_real_data(app, path):
    r = app.get(path)
    assert r.status_code == 200, (path, r.text[:300])
    if path == "/":
        assert "<div id=\"root\">" in r.text
        return
    assert r.json()["source"] in ("lakebase", "warehouse", "catalog"), (path, r.json().get("source"), r.json().get("note"))


def _case(app, ref):
    cases = app.get("/api/exceptions?status=").json()["data"]["cases"]
    return next(c for c in cases if c["case_ref"] == ref)


def test_end_to_end_decision_assignment_and_history(app):
    c = _case(app, "EX-0003")  # AWAITING_SHIPMENT_OVERDUE on 4900012004/00010
    if c["decision"] != "Pending":
        pytest.skip("EX-0003 already decided in an earlier run (history kept)")
    cid, v = c["case_id"], c["version"]
    assert app.post(f"/api/exceptions/{cid}/decision", json={"decision": "approve", "reason": "", "expected_version": v}).status_code == 400
    assert app.post(f"/api/exceptions/{cid}/decision", json={"decision": "approve", "reason": "x" * 5, "expected_version": v},
                    headers={"X-View-As-Role": "viewer"}).status_code == 403
    assert app.post(f"/api/exceptions/{cid}/decision", json={"decision": "approve", "reason": "stale", "expected_version": v - 1}).status_code == 409
    r = app.post(f"/api/exceptions/{cid}/decision", json={"decision": "approve", "reason": "Follow-up delivery is missing: agree with the recommendation", "expected_version": v})
    assert r.status_code == 200 and r.json()["data"]["decision"] == "Approved"
    row = pg("SELECT decision, decided_by, decision_reason, version FROM {s}.exception_case WHERE case_id = %s", (cid,))[0]
    assert row["decision"] == "Approved" and row["decision_reason"].startswith("Follow-up delivery") and row["version"] == v + 1
    ev = pg("SELECT event_type, from_value, to_value, reason FROM {s}.exception_event WHERE case_id = %s AND event_type = 'decision'", (cid,))
    assert ev and ev[-1]["from_value"] == "Pending" and ev[-1]["to_value"] == "Approved"
    r = app.post(f"/api/exceptions/{cid}/assign", json={"owner_email": TEST_EMAIL, "expected_version": v + 1})
    assert r.status_code == 200 and r.json()["data"]["status"] == "In progress"
    out = pg("SELECT channel, recipient, status, trigger FROM {s}.notification_outbox WHERE case_id = %s AND trigger = 'assigned'", (cid,))
    assert out and out[-1]["recipient"] == TEST_EMAIL and out[-1]["status"] == "SIMULATED" and out[-1]["channel"] == "email"
    assert app.post(f"/api/exceptions/{cid}/comment", json={"text": "Supplying plant US01 confirms the follow-up delivery for next week"}).status_code == 200
    kinds = [e["event_type"] for e in app.get(f"/api/exceptions/{cid}").json()["data"]["events"]]
    assert kinds[:1] == ["detected"] and {"decision", "assigned", "status", "comment"} <= set(kinds)


def test_override_with_reason_changes_effective_priority_and_due_date(app):
    c = _case(app, "EX-0006")  # UNCONFIRMED_NEAR_DUE on 4900012009/00010, recommended P3
    if c["decision"] != "Pending":
        pytest.skip("EX-0006 already decided in an earlier run")
    r = app.post(f"/api/exceptions/{c['case_id']}/decision", json={"decision": "override", "priority": "P2", "owner_role": "sto_coordinator",
                 "reason": "Receiving DC needs the stock for a surgical-kit build: raise to P2", "expected_version": c["version"]})
    assert r.status_code == 200
    d = r.json()["data"]
    assert d["decision"] == "Overridden" and d["priority"] == "P2" and d["recommended_priority"] == "P3" and d["due_at"] < c["due_at"]
    ev = pg("SELECT event_type FROM {s}.exception_event WHERE case_id = %s", (c["case_id"],))
    assert {"decision", "priority"} <= {e["event_type"] for e in ev}


def test_threshold_change_is_audited(app):
    cfg = {(x["rule_code"], x["param"]): x["value"] for x in app.get("/api/admin/config").json()["data"]["config"]}
    old = cfg[("IC_BILLING_MISSING", "grace_days")]
    new = 3 if old != 3 else 2
    assert app.put("/api/admin/config", json={"rule_code": "IC_BILLING_MISSING", "param": "grace_days", "value": new, "reason": ""}).status_code == 400
    r = app.put("/api/admin/config", json={"rule_code": "IC_BILLING_MISSING", "param": "grace_days", "value": new,
                                           "reason": "Finance closes intercompany billing within 3 working days"})
    assert r.status_code == 200
    hist = pg("SELECT old_value, new_value, reason FROM {s}.config_history WHERE rule_code = 'IC_BILLING_MISSING' ORDER BY change_id DESC LIMIT 1")
    assert float(hist[0]["new_value"]) == new and float(hist[0]["old_value"]) == float(old)


def test_role_grant_revoke_audit_and_last_admin_guard(app):
    me = app.get("/api/me").json()["data"]
    assert me["is_admin"]
    r = app.post("/api/admin/roles", json={"email": TEST_EMAIL, "role": "plant_ops", "action": "grant", "reason": "Live test persona"})
    assert r.status_code in (200, 409)
    assert any(a["email"] == TEST_EMAIL and a["role"] == "plant_ops" for a in app.get("/api/admin/roles").json()["data"]["assignments"])
    assert app.post("/api/admin/roles", json={"email": TEST_EMAIL, "role": "plant_ops", "action": "revoke", "reason": "Live test done"}).status_code == 200
    audit = pg("SELECT action FROM {s}.role_audit WHERE email = %s ORDER BY audit_id", (TEST_EMAIL,))
    assert [a["action"] for a in audit][-2:] == ["grant", "revoke"]
    admins = [a for a in app.get("/api/admin/roles").json()["data"]["assignments"] if a["role"] == "admin"]
    if len(admins) == 1:
        r = app.post("/api/admin/roles", json={"email": admins[0]["email"], "role": "admin", "action": "revoke", "reason": "try last admin"})
        assert r.status_code == 409 and "last admin" in r.json()["detail"]


def test_refresh_job_triggered_from_the_app_succeeds(app):
    r = app.post("/api/admin/refresh")
    assert r.status_code == 200, r.text
    run_id = r.json()["data"]["run_id"]
    from databricks.sdk import WorkspaceClient
    w = WorkspaceClient(profile="fevm-serverless-stable-bico5u")
    deadline = time.time() + 900
    state = None
    while time.time() < deadline:
        st = w.jobs.get_run(run_id).state
        if st.life_cycle_state and st.life_cycle_state.value in ("TERMINATED", "INTERNAL_ERROR", "SKIPPED"):
            state = st.result_state.value if st.result_state else st.life_cycle_state.value
            break
        time.sleep(15)
    assert state == "SUCCESS", state
    runs = app.get("/api/admin/refresh").json()["data"]["runs"]
    assert any(x["run_id"] == run_id and x["last_state"] == "SUCCESS" for x in runs)
    assert pg("SELECT count(*) AS n FROM {s}.job_trigger_log WHERE run_id = %s", (run_id,))[0]["n"] == 1


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-m", "live", "-q"]))
