"""Deterministic exception rules on gold STO items (pure functions, no I/O).

A rule *recommends* (priority, probable root cause, action, owner role); a person approves, overrides or rejects the
recommendation in the Exceptions workflow, and every change is recorded in `exception_event`.
Thresholds come from `rule_config` (editable by admins); DEFAULT_CONFIG is the seed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

DEFAULT_CONFIG: dict[tuple[str, str], tuple[float, str, str]] = {
    ("IN_TRANSIT_OVERDUE", "enabled"): (1, "flag", "Rule switched on (1) or off (0)"),
    ("IN_TRANSIT_OVERDUE", "intra_days"): (10, "days", "Intracompany stock in transit longer than this raises an exception"),
    ("IN_TRANSIT_OVERDUE", "inter_days"): (30, "days", "Intercompany stock in transit longer than this raises an exception"),
    ("REVERSAL_PENDING", "enabled"): (1, "flag", "Rule switched on (1) or off (0)"),
    ("REVERSAL_PENDING", "min_days"): (2, "days", "A goods-receipt reversal not re-posted after this many days"),
    ("AWAITING_SHIPMENT_OVERDUE", "enabled"): (1, "flag", "Rule switched on (1) or off (0)"),
    ("AWAITING_SHIPMENT_OVERDUE", "grace_days"): (5, "days", "Awaiting-shipment quantity this many days past the requested delivery date"),
    ("CLOSED_WITH_STOCK_IN_TRANSIT", "enabled"): (1, "flag", "Rule switched on (1) or off (0)"),
    ("IC_BILLING_MISSING", "enabled"): (1, "flag", "Rule switched on (1) or off (0)"),
    ("IC_BILLING_MISSING", "grace_days"): (2, "days", "Intercompany goods issue without an effective invoice after this many days"),
    ("UNCONFIRMED_NEAR_DUE", "enabled"): (1, "flag", "Rule switched on (1) or off (0)"),
    ("UNCONFIRMED_NEAR_DUE", "horizon_days"): (14, "days", "Unconfirmed quantity whose requested date is within this many days"),
    ("PRIORITY", "p1_value_usd"): (100000, "USD", "Exposure at or above this value is recommended P1"),
    ("PRIORITY", "p1_age_factor"): (2, "x threshold", "Age beyond this multiple of the threshold is recommended P1"),
    ("SLA", "p1_hours"): (48, "hours", "Time to resolve a P1 case"),
    ("SLA", "p2_hours"): (120, "hours", "Time to resolve a P2 case"),
    ("SLA", "p3_hours"): (240, "hours", "Time to resolve a P3 case"),
    ("ESCALATION", "persist_days"): (30, "days", "Escalate at once when the business condition has persisted longer than this"),
    ("ESCALATION", "reminder_hours"): (24, "hours", "Remind the owner after this long without activity"),
}

RULES = {
    "IN_TRANSIT_OVERDUE": {"name": "In transit too long (GR missing)", "owner_role": "plant_ops",
                           "summary": "Dispatched stock not received within the lane standard: the receiving plant has not posted the goods receipt."},
    "REVERSAL_PENDING": {"name": "GR reversal not re-posted", "owner_role": "plant_ops",
                         "summary": "A goods receipt was reversed (102) and never re-posted, so stock is back in transit on the books."},
    "AWAITING_SHIPMENT_OVERDUE": {"name": "Awaiting shipment past requested date", "owner_role": "sto_coordinator",
                                  "summary": "Requested quantity not yet dispatched although the requested delivery date has passed."},
    "CLOSED_WITH_STOCK_IN_TRANSIT": {"name": "Closed with stock still in transit", "owner_role": "sto_coordinator",
                                     "summary": "Delivery-completed was set while dispatched stock is still unreceived: in-transit stock will never be cleared by a GR."},
    "IC_BILLING_MISSING": {"name": "Intercompany billing missing", "owner_role": "finance",
                           "summary": "Cross-company goods issue posted but no effective intercompany invoice (IV) exists."},
    "UNCONFIRMED_NEAR_DUE": {"name": "Not confirmed close to requested date", "owner_role": "sto_coordinator",
                             "summary": "Availability check has not committed the quantity and the requested date is close."},
}

ROLES = {
    "admin": "Admin",
    "sto_coordinator": "STO coordinator (supply chain)",
    "plant_ops": "Plant logistics (shipping / receiving)",
    "finance": "Intercompany finance",
    "viewer": "Business viewer",
}

PRIORITIES = ("P1", "P2", "P3")
STATUSES = ("Open", "In progress", "Resolved", "Dismissed")
OPEN_STATUSES = ("Open", "In progress")
DECISIONS = ("Pending", "Approved", "Overridden", "Rejected")


@dataclass
class Detection:
    rule_code: str
    sto_item_key: str
    sto_number: str
    sto_item: str
    metric_label: str
    metric_value: float
    value_usd: float
    condition_since: date | None
    priority: str
    root_cause: str
    action: str
    owner_role: str
    facts: dict = field(default_factory=dict)


def cfg(config: dict, rule: str, param: str) -> float:
    v = config.get((rule, param))
    if v is None:
        v = DEFAULT_CONFIG[(rule, param)][0]
    return float(v[0] if isinstance(v, tuple) else v)


def _d(v) -> date | None:
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])


def _f(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _priority(config: dict, value_usd: float, age_ratio: float, floor: str = "P3") -> str:
    if value_usd >= cfg(config, "PRIORITY", "p1_value_usd") or age_ratio >= cfg(config, "PRIORITY", "p1_age_factor"):
        return "P1"
    if age_ratio >= 1 or value_usd >= cfg(config, "PRIORITY", "p1_value_usd") / 4:
        return "P2" if floor != "P1" else "P1"
    return floor


def _facts(it: dict, *keys) -> dict:
    return {k: it.get(k) for k in keys}


def detect(items: list[dict], config: dict | None = None) -> list[Detection]:
    """All rule hits on the gold items (one per rule × STO item)."""
    config = config or {}
    out: list[Detection] = []
    on = lambda rule: cfg(config, rule, "enabled") >= 1  # noqa: E731
    for it in items:
        key, ebeln, ebelp = it["sto_item_key"], it["sto_number"], it["sto_item"]
        as_of = _d(it.get("as_of_date")) or date.today()
        in_transit = _f(it.get("in_transit_qty"))
        age = int(_f(it.get("in_transit_age_days")))
        inter = it.get("transfer_type") == "Intercompany"
        pending_rev = _f(it.get("pending_gr_reversal_qty"))
        closed = bool(it.get("is_delivery_completed"))
        it_value = _f(it.get("in_transit_value_usd"))
        base = dict(sto_item_key=key, sto_number=ebeln, sto_item=ebelp)

        # 1. in transit too long (suppressed when a pending reversal or a closure already explains it)
        if on("IN_TRANSIT_OVERDUE") and in_transit > 0 and pending_rev == 0 and not closed:
            limit = cfg(config, "IN_TRANSIT_OVERDUE", "inter_days" if inter else "intra_days")
            if age > limit:
                ratio = age / limit if limit else 99
                received = _f(it.get("received_qty"))
                if received > 0:
                    cause = "Partial goods receipt: quantity short or damaged in transit, count discrepancy at the receiving plant"
                    action = "Receiving plant to count the remaining quantity against the delivery and post the GR or a claim"
                elif ratio >= cfg(config, "PRIORITY", "p1_age_factor"):
                    cause = "Shipment possibly lost, or arrived without the goods receipt being posted"
                    action = "Confirm proof of delivery with the carrier; receiving plant to post the GR or open a loss claim"
                else:
                    cause = "Transit delay beyond the lane standard"
                    action = "Confirm the ETA with the carrier and notify the receiving plant"
                since = _d(it.get("in_transit_since"))
                out.append(Detection(rule_code="IN_TRANSIT_OVERDUE", **base, metric_label="days in transit", metric_value=age,
                                     value_usd=it_value, condition_since=(since + timedelta(days=int(limit))) if since else None,
                                     priority=_priority(config, it_value, ratio, "P2"), root_cause=cause, action=action,
                                     owner_role=RULES["IN_TRANSIT_OVERDUE"]["owner_role"],
                                     facts={**_facts(it, "in_transit_qty", "in_transit_since", "in_transit_age_days", "received_qty",
                                                     "shipped_qty", "transfer_type", "lane", "delivery_list"), "threshold_days": limit}))

        # 2. GR reversal not re-posted
        if on("REVERSAL_PENDING") and pending_rev > 0:
            rev = _d(it.get("last_reversal_date"))
            days = (as_of - rev).days if rev else 0
            if days >= cfg(config, "REVERSAL_PENDING", "min_days"):
                value = pending_rev * _f(it.get("unit_price_doc")) * _f(it.get("fx_rate_to_usd"))
                out.append(Detection(rule_code="REVERSAL_PENDING", **base, metric_label="qty reversed, not re-posted",
                                     metric_value=pending_rev, value_usd=round(value, 2), condition_since=rev,
                                     priority=_priority(config, value, days / max(cfg(config, "REVERSAL_PENDING", "min_days"), 1) / 3, "P2"),
                                     root_cause="Goods receipt reversed (wrong storage location / quantity) and not re-posted",
                                     action="Receiving plant to re-post the goods receipt (101) to the correct storage location",
                                     owner_role=RULES["REVERSAL_PENDING"]["owner_role"],
                                     facts={**_facts(it, "pending_gr_reversal_qty", "last_reversal_date", "material_document_list", "lane"),
                                            "days_since_reversal": days}))

        # 3. awaiting shipment past requested date
        awaiting = _f(it.get("awaiting_shipment_qty"))
        past = int(_f(it.get("days_past_requested_date")))
        grace = cfg(config, "AWAITING_SHIPMENT_OVERDUE", "grace_days")
        if on("AWAITING_SHIPMENT_OVERDUE") and awaiting > 0 and past > grace:
            value = _f(it.get("awaiting_value_usd"))
            open_dlv = _f(it.get("open_delivery_qty"))
            if open_dlv > 0:
                cause, action = ("Delivery created but goods issue not posted at the supplying plant",
                                 "Supplying plant to pick, pack and post goods issue for the open delivery")
            elif _f(it.get("shipped_qty")) > 0:
                cause, action = ("Remaining quantity not yet scheduled for a delivery after a partial shipment",
                                 "Create the follow-up delivery or set delivery-completed if no longer required")
            elif _f(it.get("confirmed_qty")) > 0:
                cause, action = ("Confirmed but no outbound delivery created (delivery due list not processed)",
                                 "Run the delivery due list (VL10B) for the supplying plant or re-plan the date")
            else:
                cause, action = ("Not confirmed by the availability check", "Review supply at the supplying plant and re-run ATP")
            out.append(Detection(rule_code="AWAITING_SHIPMENT_OVERDUE", **base, metric_label="days past requested date",
                                 metric_value=past, value_usd=value,
                                 condition_since=(_d(it.get("requested_delivery_date")) + timedelta(days=int(grace))) if it.get("requested_delivery_date") else None,
                                 priority=_priority(config, value, past / (3 * grace) if grace else 99, "P3"),
                                 root_cause=cause, action=action, owner_role=RULES["AWAITING_SHIPMENT_OVERDUE"]["owner_role"],
                                 facts={**_facts(it, "awaiting_shipment_qty", "requested_delivery_date", "days_past_requested_date",
                                                 "open_delivery_qty", "confirmed_qty", "lane"), "grace_days": grace}))

        # 4. administratively closed with stock in transit
        if on("CLOSED_WITH_STOCK_IN_TRANSIT") and closed and in_transit > 0:
            out.append(Detection(rule_code="CLOSED_WITH_STOCK_IN_TRANSIT", **base, metric_label="qty in transit after closure",
                                 metric_value=in_transit, value_usd=it_value, condition_since=_d(it.get("in_transit_since")),
                                 priority="P1" if it_value >= cfg(config, "PRIORITY", "p1_value_usd") / 4 or age > 30 else "P2",
                                 root_cause="Delivery-completed set before the remaining goods receipt was posted",
                                 action="Receiving plant to post the GR for the remaining quantity, or finance to write off stock in transit",
                                 owner_role=RULES["CLOSED_WITH_STOCK_IN_TRANSIT"]["owner_role"],
                                 facts=_facts(it, "in_transit_qty", "in_transit_age_days", "received_qty", "shipped_qty", "lane")))

        # 5. intercompany billing missing
        unbilled = _f(it.get("unbilled_shipped_qty"))
        if on("IC_BILLING_MISSING") and inter and unbilled > 0:
            gi = _d(it.get("last_gi_date"))
            days = (as_of - gi).days if gi else 0
            if days >= cfg(config, "IC_BILLING_MISSING", "grace_days"):
                value = unbilled * _f(it.get("unit_price_doc")) * _f(it.get("fx_rate_to_usd"))
                out.append(Detection(rule_code="IC_BILLING_MISSING", **base, metric_label="qty dispatched, not billed",
                                     metric_value=unbilled, value_usd=round(value, 2), condition_since=gi,
                                     priority=_priority(config, value, days / 10, "P2"),
                                     root_cause="Intercompany billing (VF04 due list) not run for the delivery",
                                     action="Finance to create the intercompany invoice (IV) for the delivery",
                                     owner_role=RULES["IC_BILLING_MISSING"]["owner_role"],
                                     facts={**_facts(it, "unbilled_shipped_qty", "billed_qty", "shipped_qty", "last_gi_date",
                                                     "delivery_list", "document_currency"), "days_since_gi": days}))

        # 6. unconfirmed close to the requested date
        unconf = _f(it.get("unconfirmed_qty"))
        req_date = _d(it.get("unconfirmed_delivery_date") or it.get("requested_delivery_date"))
        if on("UNCONFIRMED_NEAR_DUE") and unconf > 0 and req_date and not it.get("is_deleted"):
            days_to = (req_date - as_of).days
            if days_to <= cfg(config, "UNCONFIRMED_NEAR_DUE", "horizon_days"):
                value = unconf * _f(it.get("unit_price_doc")) * _f(it.get("fx_rate_to_usd"))
                out.append(Detection(rule_code="UNCONFIRMED_NEAR_DUE", **base, metric_label="days to requested date",
                                     metric_value=days_to, value_usd=round(value, 2), condition_since=as_of,
                                     priority="P2" if days_to <= 7 else "P3",
                                     root_cause="Availability check not run or no supply at the supplying plant",
                                     action="Run ATP on the STO; if short, agree a new date with the receiving plant",
                                     owner_role=RULES["UNCONFIRMED_NEAR_DUE"]["owner_role"],
                                     facts={**_facts(it, "unconfirmed_qty", "confirmed_qty", "unconfirmed_delivery_date", "lane"),
                                            "days_to_requested_date": days_to}))
    return out


def sla_hours(config: dict, priority: str) -> float:
    return cfg(config, "SLA", {"P1": "p1_hours", "P2": "p2_hours"}.get(priority, "p3_hours"))


def due_at(config: dict, priority: str, start: datetime) -> datetime:
    return start + timedelta(hours=sla_hours(config, priority))


def follow_up_actions(case: dict, config: dict, now: datetime | None = None) -> list[str]:
    """Which notifications a case needs now: 'escalate' (SLA passed, or the condition persisted too long) and/or
    'remind' (owner assigned, no activity for reminder_hours). Pure: the caller records and sends them."""
    now = now or datetime.now(timezone.utc)
    if case.get("status") not in OPEN_STATUSES:
        return []
    actions = []
    due = case.get("due_at")
    level = int(case.get("escalation_level") or 0)
    since = _d(case.get("condition_since"))
    persisted = (now.date() - since).days if since else 0
    if due and now > due and level < 2:
        actions.append("escalate")
    elif level == 0 and persisted > cfg(config, "ESCALATION", "persist_days"):
        actions.append("escalate")
    last = case.get("last_activity_at") or case.get("detected_at")
    last_rem = case.get("last_reminder_at")
    gap = timedelta(hours=cfg(config, "ESCALATION", "reminder_hours"))
    if case.get("owner_email") and last and now - last > gap and (not last_rem or now - last_rem > gap):
        actions.append("remind")
    return actions
