"""One redaction module on every exit that returns STO rows: roles without `see_values` (Plant logistics) get
quantities and statuses but no prices, values or billing amounts (value fields become null and the envelope says
`values_restricted: true`, so the UI shows a lock instead of a number)."""
from __future__ import annotations

VALUE_KEYS = {
    "unit_price_doc", "net_price", "fx_rate_to_usd", "ordered_value_doc", "shipped_value_doc", "in_transit_value_doc",
    "awaiting_value_doc", "ordered_value_usd", "shipped_value_usd", "received_value_usd", "in_transit_value_usd",
    "awaiting_value_usd", "outstanding_value_usd", "billed_value_doc", "billed_value_usd", "net_value_doc", "net_value_usd",
    "value_usd", "amount_local", "NETPR", "NETWR", "DMBTR",
}


def rows(data, user) -> object:
    if user is None or user.can("see_values"):
        return data
    if isinstance(data, list):
        return [rows(r, user) for r in data]
    if isinstance(data, dict):
        return {k: (None if k in VALUE_KEYS else rows(v, user)) for k, v in data.items()}
    return data
