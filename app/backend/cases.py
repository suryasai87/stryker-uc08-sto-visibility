"""Exception workflow on Lakebase: detection upsert, human decisions on the rule recommendation, owner assignment,
status, comments, reminders and escalations. Every change writes an `exception_event` row in the same transaction.

Writes fail loudly: 400 bad input, 403 role, 404 unknown case, 409 stale version / invalid transition, 503 Lakebase or
gold unavailable (detection never runs on the synthetic snapshot).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from fastapi import HTTPException

from backend import data, lakebase, notify, rules, settings
from backend.identity import User, require

CASE_COLS = """case_id, case_ref, rule_code, sto_item_key, sto_number, sto_item, supplying_plant, receiving_plant, lane, division,
    transfer_type, material, material_description, metric_label, metric_value, value_usd, facts, condition_since, detected_at,
    last_evaluated_at, recommended_priority, recommended_root_cause, recommended_action, recommended_owner_role, decision,
    decision_reason, decided_by, decided_at, priority, root_cause, owner_role, owner_email, status, resolution, due_at,
    escalation_level, last_reminder_at, last_activity_at, data_source, version"""


def _s() -> str:
    return settings.get().pg_schema


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _unavailable(e: Exception) -> HTTPException:
    return HTTPException(status_code=503, detail=f"Lakebase unavailable: {str(e)[:200]}")


def load_config(cur) -> dict:
    cur.execute(f"SELECT rule_code, param, value FROM {_s()}.rule_config")
    return {(r["rule_code"], r["param"]): float(r["value"]) for r in cur.fetchall()}


def _event(cur, case_id: int, event_type: str, actor: str, frm=None, to=None, reason=None, details=None) -> None:
    cur.execute(f"""INSERT INTO {_s()}.exception_event (case_id, event_type, actor, from_value, to_value, reason, details)
                    VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)""",
                (case_id, event_type, actor, None if frm is None else str(frm), None if to is None else str(to), reason,
                 json.dumps(details or {}, default=str)))


def _get(cur, case_id: int, lock: bool = False) -> dict:
    cur.execute(f"SELECT {CASE_COLS} FROM {_s()}.exception_case WHERE case_id = %s" + (" FOR UPDATE" if lock else ""), (case_id,))
    row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Exception case {case_id} not found")
    return row


def _check_version(case: dict, expected_version: int | None) -> None:
    if expected_version is not None and int(expected_version) != int(case["version"]):
        raise HTTPException(status_code=409, detail=f"Case {case['case_ref']} changed since you loaded it (version {case['version']}, "
                                                    f"you had {expected_version}); reload and try again")


def _bump(cur, case_id: int, sets: dict) -> None:
    cols = ", ".join(f"{k} = %s" for k in sets)
    cur.execute(f"UPDATE {_s()}.exception_case SET {cols}, version = version + 1, last_activity_at = now() WHERE case_id = %s",
                (*sets.values(), case_id))


# ---------------------------------------------------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------------------------------------------------

def detect(actor: str) -> dict:
    res = data.rows("gold_sto_item")
    if res.source == "synthetic":
        raise HTTPException(status_code=503, detail="Gold data unavailable (Lakebase serving and warehouse both down): detection "
                                                    "does not run on the bundled snapshot")
    items = res.data
    by_key = {i["sto_item_key"]: i for i in items}
    created, refreshed, cleared = [], [], []
    try:
        with lakebase.conn() as c:
            with c.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(hashtext('uc08-detect'))")
                config = load_config(cur)
                hits = rules.detect(items, config)
                hit_keys = {(h.rule_code, h.sto_item_key) for h in hits}
                cur.execute(f"SELECT {CASE_COLS} FROM {_s()}.exception_case WHERE status IN ('Open', 'In progress')")
                open_cases = {(r["rule_code"], r["sto_item_key"]): r for r in cur.fetchall()}
                # one case per condition occurrence: a person already resolved / rejected this one → do not re-raise it
                cur.execute(f"""SELECT rule_code, sto_item_key, condition_since FROM {_s()}.exception_case
                                WHERE status IN ('Resolved', 'Dismissed')""")
                handled = {(r["rule_code"], r["sto_item_key"], r["condition_since"]) for r in cur.fetchall()}
                now = _now()
                for h in hits:
                    it = by_key[h.sto_item_key]
                    existing = open_cases.get((h.rule_code, h.sto_item_key))
                    if existing:
                        if float(existing["metric_value"] or 0) != float(h.metric_value):
                            cur.execute(f"""UPDATE {_s()}.exception_case SET metric_value = %s, value_usd = %s, facts = %s::jsonb,
                                            last_evaluated_at = now(), version = version + 1 WHERE case_id = %s""",
                                        (h.metric_value, h.value_usd, json.dumps(h.facts, default=str), existing["case_id"]))
                            _event(cur, existing["case_id"], "re-evaluated", actor, existing["metric_value"], h.metric_value,
                                   "Rule re-run on the latest gold data")
                            refreshed.append(existing["case_ref"])
                        else:
                            cur.execute(f"UPDATE {_s()}.exception_case SET last_evaluated_at = now() WHERE case_id = %s", (existing["case_id"],))
                        continue
                    if (h.rule_code, h.sto_item_key, h.condition_since) in handled:
                        continue
                    due = rules.due_at(config, h.priority, now)
                    cur.execute(f"""INSERT INTO {_s()}.exception_case (rule_code, sto_item_key, sto_number, sto_item, supplying_plant,
                                    receiving_plant, lane, division, transfer_type, material, material_description, metric_label,
                                    metric_value, value_usd, facts, condition_since, recommended_priority, recommended_root_cause,
                                    recommended_action, recommended_owner_role, priority, root_cause, owner_role, due_at, data_source)
                                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                                    RETURNING case_id""",
                                (h.rule_code, h.sto_item_key, h.sto_number, h.sto_item, it.get("supplying_plant"), it.get("receiving_plant"),
                                 it.get("lane"), it.get("division"), it.get("transfer_type"), it.get("material"), it.get("material_description"),
                                 h.metric_label, h.metric_value, h.value_usd, json.dumps(h.facts, default=str), h.condition_since,
                                 h.priority, h.root_cause, h.action, h.owner_role, h.priority, h.root_cause, h.owner_role, due, res.source))
                    case_id = cur.fetchone()["case_id"]
                    ref = f"EX-{case_id:04d}"
                    cur.execute(f"UPDATE {_s()}.exception_case SET case_ref = %s WHERE case_id = %s", (ref, case_id))
                    _event(cur, case_id, "detected", actor, None, "Open", rules.RULES[h.rule_code]["summary"],
                           {"metric": h.metric_label, "value": h.metric_value, "recommended_priority": h.priority, "source": res.source})
                    notify.send(cur, case_id=case_id, case_ref=ref, trigger="detected", channel="teams",
                                recipient=f"role:{h.owner_role}", recipient_role=h.owner_role,
                                subject=f"[{h.priority}] {rules.RULES[h.rule_code]['name']}: STO {h.sto_number}/{h.sto_item}",
                                body=f"{h.root_cause}. Recommended action: {h.action}.",
                                facts={"Lane": it.get("lane"), "Material": it.get("material"), h.metric_label: h.metric_value,
                                       "Exposure USD": round(h.value_usd or 0)})
                    created.append(ref)
                for key, case in open_cases.items():
                    if key not in hit_keys and key[1] in by_key:
                        _bump(cur, case["case_id"], {"status": "Resolved", "resolution": "Condition cleared in the latest SAP data"})
                        _event(cur, case["case_id"], "auto-resolved", actor, case["status"], "Resolved", "Rule no longer fires on gold")
                        cleared.append(case["case_ref"])
            c.commit()
    except lakebase.LakebaseUnavailable as e:
        raise _unavailable(e) from e
    follow = run_follow_ups(actor)
    return {"created": created, "refreshed": refreshed, "auto_resolved": cleared, "source": res.source, "follow_ups": follow,
            "rules_evaluated": len(rules.RULES), "items_evaluated": len(items)}


# ---------------------------------------------------------------------------------------------------------------------
# Human actions
# ---------------------------------------------------------------------------------------------------------------------

def _reason(reason: str | None, what: str) -> str:
    r = (reason or "").strip()
    if len(r) < 3:
        raise HTTPException(status_code=400, detail=f"A reason (at least 3 characters) is required to {what}")
    return r


def decide(case_id: int, user: User, decision: str, reason: str | None, expected_version: int | None,
           priority: str | None = None, root_cause: str | None = None, owner_role: str | None = None) -> dict:
    require(user, "decide")
    decision = (decision or "").lower()
    if decision not in ("approve", "override", "reject"):
        raise HTTPException(status_code=400, detail="decision must be approve, override or reject")
    reason = _reason(reason, f"{decision} the recommendation")
    try:
        with lakebase.conn() as c:
            with c.cursor() as cur:
                case = _get(cur, case_id, lock=True)
                _check_version(case, expected_version)
                if case["status"] not in rules.OPEN_STATUSES:
                    raise HTTPException(status_code=409, detail=f"Case {case['case_ref']} is {case['status']}; reopen it first")
                if "finance" in user.effective_roles and not user.can("assign") and case["rule_code"] != "IC_BILLING_MISSING":
                    raise HTTPException(status_code=403, detail="Intercompany finance decides only on intercompany billing exceptions")
                config = load_config(cur)
                sets: dict = {"decided_by": user.email, "decided_at": _now(), "decision_reason": reason}
                if decision == "approve":
                    sets.update(decision="Approved", priority=case["recommended_priority"], root_cause=case["recommended_root_cause"],
                                owner_role=case["recommended_owner_role"])
                elif decision == "override":
                    if not any([priority, root_cause, owner_role]):
                        raise HTTPException(status_code=400, detail="An override must change the priority, the root cause or the owner role")
                    if priority and priority not in rules.PRIORITIES:
                        raise HTTPException(status_code=400, detail=f"priority must be one of {rules.PRIORITIES}")
                    if owner_role and owner_role not in rules.ROLES:
                        raise HTTPException(status_code=400, detail="unknown owner role")
                    sets.update(decision="Overridden", priority=priority or case["priority"],
                                root_cause=(root_cause or case["root_cause"]).strip(), owner_role=owner_role or case["owner_role"])
                    if sets["priority"] != case["priority"]:
                        sets["due_at"] = rules.due_at(config, sets["priority"], case["detected_at"])
                else:
                    sets.update(decision="Rejected", status="Dismissed", resolution=f"Recommendation rejected: {reason}")
                _bump(cur, case_id, sets)
                _event(cur, case_id, "decision", user.email, case["decision"], sets["decision"], reason,
                       {k: v for k, v in sets.items() if k in ("priority", "root_cause", "owner_role", "status")} |
                       {"recommended_priority": case["recommended_priority"], "recommended_root_cause": case["recommended_root_cause"]})
                if decision == "override" and sets["priority"] != case["priority"]:
                    _event(cur, case_id, "priority", user.email, case["priority"], sets["priority"], reason)
                out = _get(cur, case_id)
            c.commit()
        return out
    except lakebase.LakebaseUnavailable as e:
        raise _unavailable(e) from e


def assign(case_id: int, user: User, owner_email: str, reason: str | None, expected_version: int | None) -> dict:
    require(user, "assign")
    owner = (owner_email or "").strip().lower()
    if "@" not in owner or len(owner) > 200:
        raise HTTPException(status_code=400, detail="owner_email must be an email address")
    try:
        with lakebase.conn() as c:
            with c.cursor() as cur:
                case = _get(cur, case_id, lock=True)
                _check_version(case, expected_version)
                if case["status"] not in rules.OPEN_STATUSES:
                    raise HTTPException(status_code=409, detail=f"Case {case['case_ref']} is {case['status']}")
                sets = {"owner_email": owner}
                if case["status"] == "Open":
                    sets["status"] = "In progress"
                _bump(cur, case_id, sets)
                _event(cur, case_id, "assigned", user.email, case["owner_email"], owner, (reason or "").strip() or None)
                if sets.get("status"):
                    _event(cur, case_id, "status", user.email, case["status"], sets["status"], "Owner assigned")
                notify.send(cur, case_id=case_id, case_ref=case["case_ref"], trigger="assigned", channel="email", recipient=owner,
                            recipient_role=case["owner_role"],
                            subject=f"{case['case_ref']} assigned to you: {rules.RULES[case['rule_code']]['name']} (STO {case['sto_number']}/{case['sto_item']})",
                            body=f"{user.email} assigned you {case['case_ref']} ({case['priority']}). Root cause: {case['root_cause']}. "
                                 f"Due {case['due_at']:%Y-%m-%d %H:%M} UTC.",
                            facts={"Lane": case["lane"], "Material": case["material"]})
                out = _get(cur, case_id)
            c.commit()
        return out
    except lakebase.LakebaseUnavailable as e:
        raise _unavailable(e) from e


TRANSITIONS = {
    "Open": {"In progress", "Resolved"},
    "In progress": {"Resolved", "Open"},
    "Resolved": {"Open"},
    "Dismissed": {"Open"},
}


def set_status(case_id: int, user: User, status: str, note: str | None, expected_version: int | None) -> dict:
    require(user, "update_status")
    if status not in rules.STATUSES:
        raise HTTPException(status_code=400, detail=f"status must be one of {rules.STATUSES}")
    try:
        with lakebase.conn() as c:
            with c.cursor() as cur:
                case = _get(cur, case_id, lock=True)
                _check_version(case, expected_version)
                if status not in TRANSITIONS.get(case["status"], set()):
                    raise HTTPException(status_code=409, detail=f"Cannot move {case['case_ref']} from {case['status']} to {status}")
                if case["status"] in ("Resolved", "Dismissed") and not user.can("assign"):
                    raise HTTPException(status_code=403, detail="Only an STO coordinator or admin can reopen a case")
                sets: dict = {"status": status}
                if status == "Resolved":
                    sets["resolution"] = _reason(note, "resolve the case")
                if status == "Open" and case["status"] in ("Resolved", "Dismissed"):
                    sets["resolution"] = None
                    if case["decision"] == "Rejected":
                        sets["decision"] = "Pending"
                _bump(cur, case_id, sets)
                _event(cur, case_id, "status", user.email, case["status"], status, (note or "").strip() or None)
                out = _get(cur, case_id)
            c.commit()
        return out
    except lakebase.LakebaseUnavailable as e:
        raise _unavailable(e) from e


def comment(case_id: int, user: User, text: str) -> dict:
    require(user, "comment")
    t = (text or "").strip()
    if not 1 <= len(t) <= 2000:
        raise HTTPException(status_code=400, detail="A comment needs 1 to 2000 characters")
    try:
        with lakebase.conn() as c:
            with c.cursor() as cur:
                _get(cur, case_id, lock=True)
                cur.execute(f"UPDATE {_s()}.exception_case SET last_activity_at = now(), version = version + 1 WHERE case_id = %s", (case_id,))
                _event(cur, case_id, "comment", user.email, None, None, t)
                out = _get(cur, case_id)
            c.commit()
        return out
    except lakebase.LakebaseUnavailable as e:
        raise _unavailable(e) from e


def run_follow_ups(actor: str, now: datetime | None = None) -> dict:
    """Reminders and escalations computed by rules.follow_up_actions (SLA due date, condition age, owner inactivity)."""
    now = now or _now()
    reminded, escalated = [], []
    try:
        with lakebase.conn() as c:
            with c.cursor() as cur:
                config = load_config(cur)
                cur.execute(f"SELECT {CASE_COLS} FROM {_s()}.exception_case WHERE status IN ('Open', 'In progress') FOR UPDATE")
                for case in cur.fetchall():
                    for action in rules.follow_up_actions(case, config, now):
                        if action == "escalate":
                            level = int(case["escalation_level"]) + 1
                            why = ("SLA due date passed" if case["due_at"] and now > case["due_at"]
                                   else f"condition persisted more than {int(rules.cfg(config, 'ESCALATION', 'persist_days'))} days")
                            cur.execute(f"UPDATE {_s()}.exception_case SET escalation_level = %s, version = version + 1 WHERE case_id = %s",
                                        (level, case["case_id"]))
                            _event(cur, case["case_id"], "escalated", actor, case["escalation_level"], level, why)
                            notify.send(cur, case_id=case["case_id"], case_ref=case["case_ref"], trigger="escalation", channel="teams",
                                        recipient="role:sto_coordinator", recipient_role="sto_coordinator",
                                        subject=f"Escalation L{level}: {case['case_ref']} [{case['priority']}] {rules.RULES[case['rule_code']]['name']}",
                                        body=f"{case['case_ref']} on STO {case['sto_number']}/{case['sto_item']} escalated: {why}. Owner: "
                                             f"{case['owner_email'] or 'unassigned'}.",
                                        facts={"Lane": case["lane"], "Due": f"{case['due_at']:%Y-%m-%d %H:%M} UTC"})
                            escalated.append(case["case_ref"])
                        elif action == "remind":
                            cur.execute(f"UPDATE {_s()}.exception_case SET last_reminder_at = now(), version = version + 1 WHERE case_id = %s",
                                        (case["case_id"],))
                            _event(cur, case["case_id"], "reminder", actor, None, case["owner_email"], "No activity within the reminder window")
                            notify.send(cur, case_id=case["case_id"], case_ref=case["case_ref"], trigger="reminder", channel="email",
                                        recipient=case["owner_email"], recipient_role=case["owner_role"],
                                        subject=f"Reminder: {case['case_ref']} is waiting for you",
                                        body=f"{case['case_ref']} ({case['priority']}) has had no activity. Due {case['due_at']:%Y-%m-%d %H:%M} UTC.")
                            reminded.append(case["case_ref"])
            c.commit()
    except lakebase.LakebaseUnavailable as e:
        raise _unavailable(e) from e
    return {"reminded": reminded, "escalated": escalated}


# ---------------------------------------------------------------------------------------------------------------------
# Reads (Lakebase only: the workflow has no warehouse copy; on failure the API returns an empty labeled list)
# ---------------------------------------------------------------------------------------------------------------------

def list_cases(status: str | None = None, rule_code: str | None = None, sto_number: str | None = None) -> list[dict]:
    where, params = [], []
    if status == "open":
        where.append("status IN ('Open', 'In progress')")
    elif status:
        where.append("status = %s")
        params.append(status)
    if rule_code:
        where.append("rule_code = %s")
        params.append(rule_code)
    if sto_number:
        where.append("sto_number = %s")
        params.append(sto_number)
    sql = f"SELECT {CASE_COLS} FROM {_s()}.exception_case" + (" WHERE " + " AND ".join(where) if where else "") + \
          " ORDER BY CASE status WHEN 'Open' THEN 0 WHEN 'In progress' THEN 1 ELSE 2 END, priority, value_usd DESC NULLS LAST, case_id"
    with lakebase.conn() as c, c.cursor() as cur:
        cur.execute(sql, params)
        return [data._clean(r) for r in cur.fetchall()]


def case_detail(case_id: int) -> dict:
    with lakebase.conn() as c, c.cursor() as cur:
        case = _get(cur, case_id)
        cur.execute(f"SELECT * FROM {_s()}.exception_event WHERE case_id = %s ORDER BY at, event_id", (case_id,))
        events = cur.fetchall()
        cur.execute(f"SELECT * FROM {_s()}.notification_outbox WHERE case_id = %s ORDER BY created_at, message_id", (case_id,))
        msgs = cur.fetchall()
    return {"case": data._clean(case), "events": [data._clean(e) for e in events], "notifications": [data._clean(m) for m in msgs]}
