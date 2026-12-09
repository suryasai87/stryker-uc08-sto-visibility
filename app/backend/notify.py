"""Notification service: every message is written to `notification_outbox`.

Adapters: Microsoft Teams (POST an Adaptive Card to TEAMS_WEBHOOK_URL) and email (SMTP_*). An adapter is used only when
it is configured; otherwise the message is recorded as SIMULATED and shown on the in-app Notifications page.
"""
from __future__ import annotations

import json
import smtplib
import threading
import time
import urllib.request
from email.message import EmailMessage

from backend import settings, ws

_url_cache: tuple[float, str | None] | None = None
_lock = threading.Lock()


def app_url() -> str | None:
    global _url_cache
    with _lock:
        if _url_cache and time.time() - _url_cache[0] < 600:
            return _url_cache[1]
    try:
        url = ws.client().apps.get(settings.get().app_name).url
    except Exception:
        url = None
    with _lock:
        _url_cache = (time.time(), url)
    return url


def adaptive_card(subject: str, body: str, facts: dict, link: str | None) -> dict:
    card = {
        "type": "AdaptiveCard", "version": "1.4", "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "body": [
            {"type": "TextBlock", "text": subject, "weight": "Bolder", "size": "Medium", "wrap": True},
            {"type": "TextBlock", "text": body, "wrap": True},
            {"type": "FactSet", "facts": [{"title": str(k), "value": str(v)} for k, v in facts.items() if v not in (None, "")]},
        ],
        "actions": [{"type": "Action.OpenUrl", "title": "Open in STO Visibility", "url": link}] if link else [],
    }
    return {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": card}]}


def _send_teams(payload: dict) -> tuple[str, str]:
    url = settings.get().teams_webhook_url
    if not url:
        return "SIMULATED", "TEAMS_WEBHOOK_URL not configured: recorded in the outbox only"
    try:
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=8) as r:
            return ("SENT", f"HTTP {r.status}") if 200 <= r.status < 300 else ("FAILED", f"HTTP {r.status}")
    except Exception as e:
        return "FAILED", f"{type(e).__name__}: {str(e)[:200]}"


def _send_email(to: str, subject: str, body: str) -> tuple[str, str]:
    s = settings.get()
    if not (s.smtp_host and s.smtp_from):
        return "SIMULATED", "SMTP not configured: recorded in the outbox only"
    try:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = s.smtp_from, to, subject
        msg.set_content(body)
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=10) as smtp:
            smtp.starttls()
            if s.smtp_user:
                smtp.login(s.smtp_user, s.smtp_password or "")
            smtp.send_message(msg)
        return "SENT", f"SMTP {s.smtp_host}"
    except Exception as e:
        return "FAILED", f"{type(e).__name__}: {str(e)[:200]}"


def send(cur, *, case_id: int | None, trigger: str, channel: str, recipient: str, recipient_role: str | None,
         subject: str, body: str, facts: dict | None = None, case_ref: str | None = None) -> dict:
    """Deliver through the configured adapter (or simulate) and record the message in the outbox (same transaction)."""
    facts = facts or {}
    base = app_url()
    link = f"{base}/exceptions?case={case_id}" if base and case_id else base
    if channel == "teams":
        payload = adaptive_card(subject, body, {"Case": case_ref, **facts}, link)
        status, detail = _send_teams(payload)
    else:
        payload = {"to": recipient, "subject": subject, "body": body, "link": link, "facts": facts}
        status, detail = _send_email(recipient, subject, body + (f"\n\nOpen: {link}" if link else ""))
    s = settings.get().pg_schema
    cur.execute(f"""INSERT INTO {s}.notification_outbox (case_id, trigger, channel, recipient, recipient_role, subject, body, payload,
                    status, adapter_detail, sent_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, CASE WHEN %s = 'SENT' THEN now() END)
                    RETURNING message_id""",
                (case_id, trigger, channel, recipient, recipient_role, subject, body, json.dumps(payload, default=str), status, detail, status))
    return {"message_id": cur.fetchone()["message_id"], "status": status, "detail": detail}


def adapters() -> dict:
    s = settings.get()
    return {"teams": "configured" if s.teams_webhook_url else "simulated", "email": "configured" if (s.smtp_host and s.smtp_from) else "simulated"}
