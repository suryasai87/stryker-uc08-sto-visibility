"""Exception rules, SLA and follow-ups on the bundled gold snapshot (pure functions)."""
from datetime import datetime, timedelta, timezone

from backend import data, rules

ITEMS = data.snapshot()["tables"]["gold_sto_item"]


def hits(config=None):
    return {(d.rule_code, d.sto_item_key) for d in rules.detect(ITEMS, config or {})}


def test_default_rules_flag_exactly_the_designed_exceptions():
    assert hits() == {
        ("IN_TRANSIT_OVERDUE", "4900012004-00010"), ("IN_TRANSIT_OVERDUE", "4900012005-00010"), ("IN_TRANSIT_OVERDUE", "4900012011-00010"),
        ("IN_TRANSIT_OVERDUE", "4900022003-00010"), ("IN_TRANSIT_OVERDUE", "4900022004-00010"), ("IN_TRANSIT_OVERDUE", "4900022004-00020"),
        ("REVERSAL_PENDING", "4900012007-00010"),
        ("AWAITING_SHIPMENT_OVERDUE", "4900012002-00010"), ("AWAITING_SHIPMENT_OVERDUE", "4900012004-00010"),
        ("AWAITING_SHIPMENT_OVERDUE", "4900022003-00010"), ("AWAITING_SHIPMENT_OVERDUE", "4900022005-00020"),
        ("CLOSED_WITH_STOCK_IN_TRANSIT", "4900022006-00010"), ("IC_BILLING_MISSING", "4900022005-00010"),
        ("UNCONFIRMED_NEAR_DUE", "4900012009-00010"),
    }


def test_suppression_pending_reversal_and_closure_are_not_double_reported():
    h = hits()
    assert ("IN_TRANSIT_OVERDUE", "4900012007-00010") not in h  # explained by REVERSAL_PENDING
    assert ("IN_TRANSIT_OVERDUE", "4900022006-00010") not in h  # explained by CLOSED_WITH_STOCK_IN_TRANSIT


def test_thresholds_drive_the_rules():
    relaxed = hits({("IN_TRANSIT_OVERDUE", "intra_days"): 30, ("IN_TRANSIT_OVERDUE", "inter_days"): 60})
    assert {k for r, k in relaxed if r == "IN_TRANSIT_OVERDUE"} == {"4900012005-00010"}
    off = hits({("AWAITING_SHIPMENT_OVERDUE", "enabled"): 0})
    assert not any(r == "AWAITING_SHIPMENT_OVERDUE" for r, _ in off)
    strict = hits({("IN_TRANSIT_OVERDUE", "inter_days"): 5})
    assert ("IN_TRANSIT_OVERDUE", "4900022002-00010") in strict and ("IN_TRANSIT_OVERDUE", "4900022012-00010") in strict


def test_recommendations_are_complete_and_prioritised():
    for d in rules.detect(ITEMS, {}):
        assert d.priority in rules.PRIORITIES and d.root_cause and d.action and d.owner_role in rules.ROLES
        assert d.rule_code in rules.RULES
    by = {(d.rule_code, d.sto_item_key): d for d in rules.detect(ITEMS, {})}
    assert by[("IN_TRANSIT_OVERDUE", "4900012005-00010")].priority == "P1"  # $276k, 47 days intracompany
    assert by[("IN_TRANSIT_OVERDUE", "4900012004-00010")].root_cause.startswith("Partial goods receipt")
    assert by[("IC_BILLING_MISSING", "4900022005-00010")].owner_role == "finance"
    assert by[("UNCONFIRMED_NEAR_DUE", "4900012009-00010")].priority == "P3"


def test_sla_and_follow_ups():
    now = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
    base = {"status": "Open", "escalation_level": 0, "condition_since": "2026-12-01", "detected_at": now - timedelta(hours=2),
            "last_activity_at": now - timedelta(hours=2), "owner_email": None, "last_reminder_at": None,
            "due_at": rules.due_at({}, "P1", now - timedelta(hours=2))}
    assert rules.follow_up_actions(base, {}, now) == []
    assert rules.follow_up_actions({**base, "due_at": now - timedelta(minutes=1)}, {}, now) == ["escalate"]
    assert rules.follow_up_actions({**base, "condition_since": "2026-10-01"}, {}, now) == ["escalate"]
    stale = {**base, "owner_email": "o@example.com", "last_activity_at": now - timedelta(hours=30)}
    assert rules.follow_up_actions(stale, {}, now) == ["remind"]
    assert rules.follow_up_actions({**stale, "last_reminder_at": now - timedelta(hours=3)}, {}, now) == []
    assert rules.follow_up_actions({**stale, "status": "Resolved"}, {}, now) == []
    assert rules.sla_hours({}, "P1") == 48 and rules.sla_hours({("SLA", "p1_hours"): 24}, "P1") == 24


def test_every_default_parameter_is_documented():
    for (rule, param), (value, unit, desc) in rules.DEFAULT_CONFIG.items():
        assert value >= 0 and unit and desc, (rule, param)
