"""HTTP API. Reads return an envelope {source, data, note?, values_restricted?} and never 500 (they go through the
guarded read path in backend.data); writes fail loudly with 400/403/404/409/503."""
from __future__ import annotations

import functools
import threading
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from backend import cases, data, er_model, identity, lakebase, migrations, notify, platform, redact, rules, settings, views, warehouse, ws
from backend.identity import User

router = APIRouter(prefix="/api")
STARTUP: dict = {"state": "starting", "steps": [], "started_at": datetime.now(timezone.utc).isoformat()}


def read_endpoint(fn):
    """Reads never 500: an unexpected error re-runs the handler on the bundled snapshot (labeled synthetic)."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except HTTPException:
            raise
        except Exception as e:  # noqa: BLE001
            token = data.FORCE_SNAPSHOT.set(True)
            try:
                out = fn(*args, **kwargs)
                if isinstance(out, dict):
                    out["source"] = "synthetic"
                    out["note"] = f"recovered from {type(e).__name__}: {str(e)[:120]}"
                return out
            except HTTPException:
                raise
            except Exception as e2:  # noqa: BLE001
                return {"source": "synthetic", "data": None, "note": f"{type(e).__name__} / {type(e2).__name__}: {str(e2)[:120]}"}
            finally:
                data.FORCE_SNAPSHOT.reset(token)
    return wrapper


def user_dep(request: Request) -> User:
    return identity.current_user(request)


def _env(res: data.Result, user: User | None = None, **extra) -> dict:
    out = res.envelope(**extra)
    if user is not None:
        out["data"] = redact.rows(out["data"], user)
        out["values_restricted"] = not user.can("see_values")
    return out


def _combine(*results: data.Result) -> str:
    order = {"lakebase": 0, "catalog": 1, "warehouse": 1, "synthetic": 2}
    return max((r.source for r in results), key=lambda s: order.get(s, 2))


def _pg_read(fn, empty):
    """Lakebase-only reads (workflow state): on failure, an empty labeled result instead of a 500."""
    try:
        return data.Result(fn(), "lakebase")
    except Exception as e:  # noqa: BLE001
        return data.Result(empty, "synthetic", f"Lakebase unavailable ({type(e).__name__}: {str(e)[:120]}): workflow data cannot be shown")


# ---------------------------------------------------------------------------------------------------------------------
# Startup: migrations as the app SP, serving copy, first detection (background so the port binds at once)
# ---------------------------------------------------------------------------------------------------------------------

def startup_tasks() -> None:
    def step(name, fn):
        t = time.time()
        try:
            res = fn()
            STARTUP["steps"].append({"step": name, "ok": True, "seconds": round(time.time() - t, 1), "result": str(res)[:300]})
            return True
        except Exception as e:  # noqa: BLE001
            STARTUP["steps"].append({"step": name, "ok": False, "seconds": round(time.time() - t, 1), "error": f"{type(e).__name__}: {str(e)[:300]}"})
            return False

    ok = False
    for attempt in range(6):  # the app SP's Lakebase role can take a minute to appear after the first deploy
        ok = step("migrations" if attempt == 0 else f"migrations (retry {attempt})", migrations.run)
        if ok:
            break
        lakebase.close()
        time.sleep(15 * (attempt + 1))
    if not ok:
        STARTUP["state"] = "degraded"
        return
    if data.serving_stale() or not data.serving_ready():
        step("serving sync", lambda: data.sync_serving("system:startup"))
    else:
        STARTUP["steps"].append({"step": "serving sync", "ok": True, "seconds": 0, "result": "serving copy is current"})

    def first_detection():
        with lakebase.conn() as c, c.cursor() as cur:
            cur.execute(f"SELECT count(*) AS n FROM {settings.get().pg_schema}.exception_case")
            if cur.fetchone()["n"] > 0:
                return "cases exist: skipped"
        return cases.detect("system:startup")
    step("initial detection", first_detection)
    STARTUP["state"] = "ready" if all(s["ok"] for s in STARTUP["steps"]) else "degraded"


def start_background() -> None:
    threading.Thread(target=startup_tasks, name="uc08-startup", daemon=True).start()


# ---------------------------------------------------------------------------------------------------------------------
# Health / identity / platform
# ---------------------------------------------------------------------------------------------------------------------

@router.get("/health")
def health():
    return {"status": "ok", "startup": STARTUP, "lakebase": lakebase.status(), "app": settings.get().app_name}


@router.get("/me")
@read_endpoint
def me(user: User = Depends(user_dep)):
    return {"source": "lakebase" if user.roles_source == "lakebase" else "synthetic", "data": {**user.to_dict(), "roles_catalog": rules.ROLES}}


@router.get("/platform/resources")
@read_endpoint
def platform_resources():
    try:
        return {"source": "catalog", "data": platform.resources()}
    except Exception as e:  # noqa: BLE001
        return {"source": "catalog", "data": {"host": None, "groups": []}, "note": f"lookup failed: {type(e).__name__}"}


# ---------------------------------------------------------------------------------------------------------------------
# STO reads
# ---------------------------------------------------------------------------------------------------------------------

@router.get("/overview")
@read_endpoint
def overview(user: User = Depends(user_dep)):
    res = data.rows("gold_sto_item")
    open_cases = _pg_read(lambda: cases.list_cases(status="open"), [])
    body = views.overview(res.data)
    body["open_exceptions"] = {"count": len(open_cases.data),
                               "p1": sum(1 for c in open_cases.data if c.get("priority") == "P1"),
                               "by_rule": {k: sum(1 for c in open_cases.data if c["rule_code"] == k) for k in rules.RULES}}
    return _env(data.Result(body, res.source, res.note), user)


@router.get("/stos")
@read_endpoint
def stos(user: User = Depends(user_dep), status: str | None = None, transfer_type: str | None = None, supplying_plant: str | None = None,
         receiving_plant: str | None = None, division: str | None = None, material: str | None = None, q: str | None = None,
         open_only: bool = False):
    items = data.rows("gold_sto_item", order_by="sto_item_key")
    docs = data.rows("gold_sto_document", order_by="sto_number")
    f = dict(status=status, transfer_type=transfer_type, supplying_plant=supplying_plant, receiving_plant=receiving_plant,
             division=division, material=material, q=q, open_only=open_only)
    sel = views.filter_items(items.data, f)
    body = {"items": sel, "documents": views.documents(sel, docs.data), "facets": views.facets(items.data),
            "total_items": len(items.data), "as_of_date": next((i.get("as_of_date") for i in items.data), None)}
    return _env(data.Result(body, _combine(items, docs), items.note or docs.note), user)


@router.get("/stos/{sto_number}")
@read_endpoint
def sto_detail(sto_number: str, user: User = Depends(user_dep)):
    if not sto_number.isdigit() or len(sto_number) > 10:
        raise HTTPException(status_code=400, detail="STO numbers are up to 10 digits")
    parts = {name: data.rows(t, {"sto_number": sto_number}) for name, t in [
        ("items", "gold_sto_item"), ("document", "gold_sto_document"), ("deliveries", "silver_delivery_item"),
        ("movements", "silver_goods_movement"), ("billing", "silver_billing_item"), ("history", "silver_po_history"),
        ("schedules", "silver_sto_schedule")]}
    if not parts["items"].data:
        raise HTTPException(status_code=404, detail=f"STO {sto_number} not found")
    items = sorted(parts["items"].data, key=lambda i: i["sto_item"])
    for it in items:
        it["timeline"] = views.timeline(it, parts["deliveries"].data, parts["movements"].data, parts["billing"].data)
    exc = _pg_read(lambda: cases.list_cases(sto_number=sto_number), [])
    body = {"document": (parts["document"].data or [None])[0], "items": items,
            "deliveries": sorted(parts["deliveries"].data, key=lambda d: (d["delivery"], d["delivery_item"])),
            "movements": sorted(parts["movements"].data, key=lambda m: (m["posting_date"], m["movement_key"])),
            "billing": sorted(parts["billing"].data, key=lambda b: (b["billing_document"], b["billing_item"])),
            "history": sorted(parts["history"].data, key=lambda h: (h["posting_date"], h["history_key"])),
            "schedules": parts["schedules"].data, "exceptions": exc.data}
    src = _combine(*parts.values())
    return _env(data.Result(body, src, "; ".join(r.note for r in parts.values() if r.note) or None), user)


@router.get("/in-transit")
@read_endpoint
def in_transit(user: User = Depends(user_dep), min_age: int = Query(0, ge=0, le=3650), transfer_type: str | None = None):
    res = data.rows("gold_sto_item")
    items = [i for i in res.data if not transfer_type or i.get("transfer_type") == transfer_type]
    body = views.in_transit(items, min_age)
    body["thresholds"] = _pg_read(lambda: _config_dict(), {}).data
    return _env(data.Result(body, res.source, res.note), user)


@router.get("/lanes")
@read_endpoint
def lanes(user: User = Depends(user_dep)):
    ln = data.rows("gold_sto_lane")
    plants = data.rows("silver_plant")
    return _env(data.Result(views.lanes(ln.data, plants.data), _combine(ln, plants), ln.note or plants.note), user)


@router.get("/reconciliation")
@read_endpoint
def reconciliation(user: User = Depends(user_dep)):
    checks = data.rows("gold_reconciliation", order_by="check_order")
    items = data.rows("gold_reconciliation_item", order_by="sto_item_key")
    body = {"checks": checks.data, "items": items.data,
            "passed": sum(1 for c in checks.data if c.get("status") == "PASS"), "total": len(checks.data),
            "items_passed": sum(1 for i in items.data if i.get("status") == "PASS")}
    return _env(data.Result(body, _combine(checks, items), checks.note or items.note), user)


@router.get("/reconciliation/records")
@read_endpoint
def reconciliation_records(check_id: str, sto_item_key: str, user: User = Depends(user_dep)):
    if check_id not in views.CHECK_TABLES:
        raise HTTPException(status_code=400, detail="unknown check")
    try:
        ebeln, ebelp = sto_item_key.split("-")
        assert ebeln.isdigit() and ebelp.isdigit() and len(ebelp) == 5
    except (ValueError, AssertionError):
        raise HTTPException(status_code=400, detail="sto_item_key must look like 4900012001-00010") from None
    rec = views.drill_records(check_id, ebeln, ebelp)
    row = data.rows("gold_reconciliation_item", {"sto_item_key": sto_item_key})
    return _env(data.Result({"check_id": check_id, "sto_item_key": sto_item_key, "item": (row.data or [None])[0], "records": rec.data},
                            _combine(rec, row), rec.note), user)


@router.get("/metrics")
@read_endpoint
def metrics():
    md = data.rows("ref_metric_dictionary", order_by="metric_id")
    ls = data.rows("ref_lifecycle_status", order_by="precedence")
    mt = data.rows("ref_movement_type", order_by="BWART")
    order = {m: i for i, m in enumerate(["requested_qty", "confirmed_qty", "delivery_qty", "open_delivery_qty", "shipped_qty", "received_qty",
                                         "in_transit_qty", "awaiting_shipment_qty", "closed_short_qty", "outstanding_transfer_qty",
                                         "billed_qty", "unbilled_shipped_qty", "ordered_value_usd", "in_transit_value_usd",
                                         "awaiting_value_usd", "in_transit_age_days", "lifecycle_status", "transfer_type"])}
    body = {"metrics": sorted(md.data, key=lambda m: order.get(m["metric_id"], 99)), "statuses": ls.data, "movement_types": mt.data,
            "rules": [{"rule_code": k, **v} for k, v in rules.RULES.items()]}
    return data.Result(body, _combine(md, ls, mt), md.note).envelope()


@router.get("/data-model")
@read_endpoint
def data_model():
    try:
        body = er_model.build()
        src = "warehouse" if body["sources"]["unity_catalog"] == "warehouse" else "synthetic"
        return {"source": src, "data": body, **({"note": "; ".join(body["notes"])} if body["notes"] else {})}
    except Exception as e:  # noqa: BLE001
        return {"source": "synthetic", "data": {"schemas": [], "lakebase": {"tables": []}}, "note": f"data model unavailable: {type(e).__name__}"}


# ---------------------------------------------------------------------------------------------------------------------
# Exceptions workflow
# ---------------------------------------------------------------------------------------------------------------------

@router.get("/exceptions")
@read_endpoint
def exceptions(user: User = Depends(user_dep), status: str | None = None, rule_code: str | None = None):
    res = _pg_read(lambda: cases.list_cases(status=status, rule_code=rule_code), [])
    body = {"cases": res.data, "rules": [{"rule_code": k, **v} for k, v in rules.RULES.items()], "roles": rules.ROLES,
            "statuses": rules.STATUSES, "priorities": rules.PRIORITIES}
    return _env(data.Result(body, res.source, res.note), user)


@router.get("/exceptions/{case_id}")
@read_endpoint
def exception_detail(case_id: int, user: User = Depends(user_dep)):
    try:
        body = cases.case_detail(case_id)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        return _env(data.Result({"case": None, "events": [], "notifications": []}, "synthetic", f"Lakebase unavailable ({type(e).__name__})"), user)
    return _env(data.Result(body, "lakebase"), user)


class DecisionIn(BaseModel):
    decision: str
    reason: str = Field("", max_length=1000)
    expected_version: int | None = None
    priority: str | None = None
    root_cause: str | None = Field(None, max_length=500)
    owner_role: str | None = None


class AssignIn(BaseModel):
    owner_email: str
    reason: str | None = Field(None, max_length=1000)
    expected_version: int | None = None


class StatusIn(BaseModel):
    status: str
    note: str | None = Field(None, max_length=1000)
    expected_version: int | None = None


class CommentIn(BaseModel):
    text: str = Field(..., max_length=2000)


@router.post("/exceptions/detect")
def run_detection(user: User = Depends(user_dep)):
    identity.require(user, "detect")
    return {"source": "lakebase", "data": cases.detect(user.email)}


@router.post("/exceptions/{case_id}/decision")
def decision(case_id: int, body: DecisionIn, user: User = Depends(user_dep)):
    return {"source": "lakebase", "data": data._clean(cases.decide(case_id, user, body.decision, body.reason, body.expected_version,
                                                                  body.priority, body.root_cause, body.owner_role))}


@router.post("/exceptions/{case_id}/assign")
def assign(case_id: int, body: AssignIn, user: User = Depends(user_dep)):
    return {"source": "lakebase", "data": data._clean(cases.assign(case_id, user, body.owner_email, body.reason, body.expected_version))}


@router.post("/exceptions/{case_id}/status")
def status_change(case_id: int, body: StatusIn, user: User = Depends(user_dep)):
    return {"source": "lakebase", "data": data._clean(cases.set_status(case_id, user, body.status, body.note, body.expected_version))}


@router.post("/exceptions/{case_id}/comment")
def add_comment(case_id: int, body: CommentIn, user: User = Depends(user_dep)):
    return {"source": "lakebase", "data": data._clean(cases.comment(case_id, user, body.text))}


@router.post("/notifications/run-reminders")
def run_reminders(user: User = Depends(user_dep)):
    identity.require(user, "run_reminders")
    return {"source": "lakebase", "data": cases.run_follow_ups(user.email)}


@router.get("/notifications")
@read_endpoint
def notifications(user: User = Depends(user_dep)):
    def q():
        with lakebase.conn() as c, c.cursor() as cur:
            cur.execute(f"""SELECT o.*, e.case_ref FROM {settings.get().pg_schema}.notification_outbox o
                            LEFT JOIN {settings.get().pg_schema}.exception_case e ON e.case_id = o.case_id
                            ORDER BY o.created_at DESC, o.message_id DESC LIMIT 200""")
            return [data._clean(r) for r in cur.fetchall()]
    res = _pg_read(q, [])
    return _env(data.Result({"messages": res.data, "adapters": notify.adapters()}, res.source, res.note), user)


# ---------------------------------------------------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------------------------------------------------

def _config_dict() -> dict:
    with lakebase.conn() as c, c.cursor() as cur:
        cur.execute(f"SELECT rule_code, param, value FROM {settings.get().pg_schema}.rule_config")
        return {f"{r['rule_code']}.{r['param']}": float(r["value"]) for r in cur.fetchall()}


@router.get("/admin/roles")
@read_endpoint
def admin_roles(user: User = Depends(user_dep)):
    identity.require(user, "admin")

    def q():
        s = settings.get().pg_schema
        with lakebase.conn() as c, c.cursor() as cur:
            cur.execute(f"SELECT * FROM {s}.app_user_role ORDER BY email, role")
            roles_ = cur.fetchall()
            cur.execute(f"SELECT * FROM {s}.role_audit ORDER BY at DESC, audit_id DESC LIMIT 100")
            audit = cur.fetchall()
        return {"assignments": [data._clean(r) for r in roles_], "audit": [data._clean(a) for a in audit], "roles": rules.ROLES}
    return _pg_read(q, {"assignments": [], "audit": [], "roles": rules.ROLES}).envelope()


class RoleIn(BaseModel):
    email: str
    role: str
    action: str
    reason: str = Field("", max_length=500)


@router.post("/admin/roles")
def admin_role_change(body: RoleIn, user: User = Depends(user_dep)):
    identity.require(user, "admin")
    if user.view_as:
        raise HTTPException(status_code=403, detail="Switch 'View as' back to Admin before changing roles")
    email = body.email.strip().lower()
    if "@" not in email:
        raise HTTPException(status_code=400, detail="email must be an email address")
    if body.role not in rules.ROLES or body.action not in ("grant", "revoke"):
        raise HTTPException(status_code=400, detail="unknown role or action")
    if len(body.reason.strip()) < 3:
        raise HTTPException(status_code=400, detail="A reason is required for every grant or revoke")
    s = settings.get().pg_schema
    try:
        with lakebase.conn() as c:
            with c.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(hashtext('uc08-roles'))")
                if body.action == "grant":
                    cur.execute(f"""INSERT INTO {s}.app_user_role (email, role, granted_by, reason) VALUES (%s, %s, %s, %s)
                                    ON CONFLICT DO NOTHING RETURNING email""", (email, body.role, user.email, body.reason.strip()))
                    if not cur.fetchone():
                        raise HTTPException(status_code=409, detail=f"{email} already has {body.role}")
                else:
                    if body.role == "admin":
                        cur.execute(f"SELECT count(*) AS n FROM {s}.app_user_role WHERE role = 'admin'")
                        if cur.fetchone()["n"] <= 1:
                            cur.execute(f"SELECT 1 FROM {s}.app_user_role WHERE role = 'admin' AND email = %s", (email,))
                            if cur.fetchone():
                                raise HTTPException(status_code=409, detail="Cannot revoke the last admin")
                    cur.execute(f"DELETE FROM {s}.app_user_role WHERE email = %s AND role = %s RETURNING email", (email, body.role))
                    if not cur.fetchone():
                        raise HTTPException(status_code=404, detail=f"{email} does not have {body.role}")
                cur.execute(f"INSERT INTO {s}.role_audit (email, role, action, actor, reason) VALUES (%s, %s, %s, %s, %s)",
                            (email, body.role, body.action, user.email, body.reason.strip()))
            c.commit()
    except lakebase.LakebaseUnavailable as e:
        raise HTTPException(status_code=503, detail=f"Lakebase unavailable: {e}") from e
    return admin_roles(user)


@router.get("/admin/config")
@read_endpoint
def admin_config(user: User = Depends(user_dep)):
    def q():
        s = settings.get().pg_schema
        with lakebase.conn() as c, c.cursor() as cur:
            cur.execute(f"SELECT * FROM {s}.rule_config ORDER BY rule_code, param")
            cfg = cur.fetchall()
            cur.execute(f"SELECT * FROM {s}.config_history ORDER BY at DESC, change_id DESC LIMIT 100")
            hist = cur.fetchall()
        return {"config": [data._clean(r) for r in cfg], "history": [data._clean(h) for h in hist]}
    return _pg_read(q, {"config": [], "history": []}).envelope()


class ConfigIn(BaseModel):
    rule_code: str
    param: str
    value: float
    reason: str = Field("", max_length=500)


@router.put("/admin/config")
def admin_config_update(body: ConfigIn, user: User = Depends(user_dep)):
    identity.require(user, "admin")
    if (body.rule_code, body.param) not in rules.DEFAULT_CONFIG:
        raise HTTPException(status_code=400, detail="unknown rule parameter")
    unit = rules.DEFAULT_CONFIG[(body.rule_code, body.param)][1]
    if body.value < 0 or (unit == "flag" and body.value not in (0, 1)) or body.value > 10_000_000:
        raise HTTPException(status_code=400, detail="value out of range")
    if len(body.reason.strip()) < 3:
        raise HTTPException(status_code=400, detail="A reason is required for every threshold change")
    s = settings.get().pg_schema
    try:
        with lakebase.conn() as c:
            with c.cursor() as cur:
                cur.execute(f"SELECT value FROM {s}.rule_config WHERE rule_code = %s AND param = %s FOR UPDATE", (body.rule_code, body.param))
                old = cur.fetchone()
                cur.execute(f"""UPDATE {s}.rule_config SET value = %s, updated_by = %s, updated_at = now()
                                WHERE rule_code = %s AND param = %s""", (body.value, user.email, body.rule_code, body.param))
                cur.execute(f"""INSERT INTO {s}.config_history (rule_code, param, old_value, new_value, actor, reason)
                                VALUES (%s, %s, %s, %s, %s, %s)""",
                            (body.rule_code, body.param, old["value"] if old else None, body.value, user.email, body.reason.strip()))
            c.commit()
    except lakebase.LakebaseUnavailable as e:
        raise HTTPException(status_code=503, detail=f"Lakebase unavailable: {e}") from e
    return admin_config(user)


@router.post("/admin/refresh")
def admin_refresh(user: User = Depends(user_dep)):
    identity.require(user, "admin")
    s = settings.get()
    if not s.refresh_job_id:
        raise HTTPException(status_code=503, detail="REFRESH_JOB_ID not configured for this deployment")
    try:
        run = ws.client().jobs.run_now(job_id=int(s.refresh_job_id))
        run_id = run.run_id if hasattr(run, "run_id") else run.response.run_id
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Could not start the refresh job: {type(e).__name__}: {str(e)[:200]}") from e
    try:
        with lakebase.conn() as c:
            with c.cursor() as cur:
                cur.execute(f"""INSERT INTO {s.pg_schema}.job_trigger_log (job_id, run_id, actor, last_state, note)
                                VALUES (%s, %s, %s, 'PENDING', 'Rebuild silver, gold and reconciliation')""", (s.refresh_job_id, run_id, user.email))
            c.commit()
    except lakebase.LakebaseUnavailable as e:
        raise HTTPException(status_code=503, detail=f"Job {run_id} started but the trigger could not be logged: {e}") from e
    return {"source": "lakebase", "data": {"run_id": run_id, "job_id": s.refresh_job_id}}


@router.get("/admin/refresh")
@read_endpoint
def admin_refresh_runs(user: User = Depends(user_dep)):
    s = settings.get()

    def q():
        with lakebase.conn() as c:
            with c.cursor() as cur:
                cur.execute(f"SELECT * FROM {s.pg_schema}.job_trigger_log ORDER BY triggered_at DESC LIMIT 10")
                runs = cur.fetchall()
                for r in runs:
                    if r["run_id"] and r["last_state"] not in ("SUCCESS", "FAILED", "CANCELED", "TIMEDOUT", "INTERNAL_ERROR"):
                        try:
                            jr = ws.client().jobs.get_run(r["run_id"])
                            st = jr.state
                            state = (st.result_state.value if st and st.result_state else (st.life_cycle_state.value if st and st.life_cycle_state else None))
                            cur.execute(f"""UPDATE {s.pg_schema}.job_trigger_log SET last_state = %s, last_checked_at = now(), run_page_url = %s
                                            WHERE trigger_id = %s""", (state, jr.run_page_url, r["trigger_id"]))
                            r["last_state"], r["run_page_url"] = state, jr.run_page_url
                            if state == "SUCCESS":  # gold was rebuilt: refresh the Lakebase serving copy in the background
                                warehouse.clear_cache()
                                threading.Thread(target=_safe_sync, args=(f"system:after-run-{r['run_id']}",), daemon=True).start()
                        except Exception:  # noqa: BLE001
                            pass
            c.commit()
        return {"runs": [data._clean(r) for r in runs], "job_id": s.refresh_job_id}
    return _pg_read(q, {"runs": [], "job_id": s.refresh_job_id}).envelope()


def _safe_sync(actor: str) -> None:
    try:
        data.sync_serving(actor)
    except Exception:  # noqa: BLE001 — logged in serving_sync_log as FAILED by sync_serving itself
        pass


@router.post("/admin/serving-sync")
def admin_serving_sync(user: User = Depends(user_dep)):
    identity.require(user, "admin")
    try:
        warehouse.clear_cache()
        return {"source": "lakebase", "data": data.sync_serving(user.email)}
    except (lakebase.LakebaseUnavailable, warehouse.WarehouseUnavailable) as e:
        raise HTTPException(status_code=503, detail=f"Serving sync failed: {str(e)[:240]}") from e


@router.get("/admin/status")
@read_endpoint
def admin_status(user: User = Depends(user_dep)):
    def q():
        with lakebase.conn() as c, c.cursor() as cur:
            cur.execute(f"SELECT * FROM {settings.get().pg_schema}.serving_sync_log ORDER BY sync_id DESC LIMIT 10")
            return [data._clean(r) for r in cur.fetchall()]
    sync = _pg_read(q, [])
    wh_ok, wh_err = True, None
    try:
        warehouse.query("SELECT 1 AS ok", cache=False)
    except Exception as e:  # noqa: BLE001
        wh_ok, wh_err = False, str(e)[:200]
    body = {"startup": STARTUP, "lakebase": lakebase.status(), "warehouse": {"ok": wh_ok, "error": wh_err,
            "warehouse_id": settings.get().warehouse_id}, "serving_syncs": sync.data, "adapters": notify.adapters(),
            "serving_ready": data.serving_ready()}
    return {"source": sync.source, "data": body}
