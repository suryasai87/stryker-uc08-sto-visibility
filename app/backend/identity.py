"""Who is calling, which roles they hold, and what they may do.

Identity = `X-Forwarded-Email` set by the Databricks Apps proxy (locally: LOCAL_DEV_USER or the CLI user).
Roles live in Lakebase `app_user_role`; anyone without a row is a Business viewer. Admins may "view as" another role
(header `X-View-As-Role`) to walk every persona; that never grants more than the real admin already has.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from fastapi import HTTPException, Request

from backend import lakebase, rules, settings, ws

PERMS = {
    "read": {"admin", "sto_coordinator", "plant_ops", "finance", "viewer"},
    "see_values": {"admin", "sto_coordinator", "finance", "viewer"},
    "comment": {"admin", "sto_coordinator", "plant_ops", "finance"},
    "update_status": {"admin", "sto_coordinator", "plant_ops", "finance"},
    "assign": {"admin", "sto_coordinator"},
    "decide": {"admin", "sto_coordinator", "finance"},
    "detect": {"admin", "sto_coordinator"},
    "run_reminders": {"admin", "sto_coordinator"},
    "admin": {"admin"},
}

_creator_cache: tuple[float, str | None] | None = None
_lock = threading.Lock()


def app_creator() -> str | None:
    global _creator_cache
    with _lock:
        if _creator_cache and time.time() - _creator_cache[0] < 600:
            return _creator_cache[1]
    creator = None
    try:
        creator = ws.client().apps.get(settings.get().app_name).creator
    except Exception:
        creator = None
    with _lock:
        _creator_cache = (time.time(), creator)
    return creator


_local_user: str | None = None


def _local_identity() -> str | None:
    global _local_user
    s = settings.get()
    if s.local_user:
        return s.local_user
    if s.on_apps:
        return None
    if _local_user is None:
        try:
            _local_user = ws.client().current_user.me().user_name
        except Exception:
            _local_user = ""
    return _local_user or None


@dataclass
class User:
    email: str
    roles: set = field(default_factory=set)
    is_admin: bool = False
    view_as: str | None = None
    roles_source: str = "lakebase"

    @property
    def effective_roles(self) -> set:
        if self.view_as and self.is_admin:
            return {self.view_as}
        return self.roles or {"viewer"}

    @property
    def primary_role(self) -> str:
        order = ["admin", "sto_coordinator", "finance", "plant_ops", "viewer"]
        er = self.effective_roles
        return next((r for r in order if r in er), "viewer")

    def can(self, perm: str) -> bool:
        return bool(self.effective_roles & PERMS[perm])

    def to_dict(self) -> dict:
        return {"email": self.email, "roles": sorted(self.roles), "effective_roles": sorted(self.effective_roles),
                "primary_role": self.primary_role, "role_label": rules.ROLES[self.primary_role],
                "is_admin": self.is_admin, "view_as": self.view_as if self.is_admin else None, "roles_source": self.roles_source,
                "permissions": {p: self.can(p) for p in PERMS}}


def roles_for(email: str) -> tuple[set, str]:
    s = settings.get()
    try:
        with lakebase.conn() as c, c.cursor() as cur:
            cur.execute(f"SELECT role FROM {s.pg_schema}.app_user_role WHERE lower(email) = lower(%s)", (email,))
            return {r["role"] for r in cur.fetchall()}, "lakebase"
    except Exception:
        # Lakebase down: only the bootstrap admins keep admin (so the deployer can still see the Admin page)
        boot = set(s.bootstrap_admins) | ({(app_creator() or "").lower()} - {""})
        return ({"admin"} if email.lower() in boot else set()), "bootstrap-only"


def current_user(request: Request) -> User:
    email = (request.headers.get("x-forwarded-email") or "").strip() or _local_identity()
    if not email:
        raise HTTPException(status_code=401, detail="No user identity on the request")
    roles, src = roles_for(email)
    u = User(email=email.lower(), roles=roles, is_admin="admin" in roles, roles_source=src)
    va = (request.headers.get("x-view-as-role") or "").strip()
    if va and u.is_admin and va in rules.ROLES:
        u.view_as = va
    return u


def require(user: User, perm: str) -> None:
    if not user.can(perm):
        raise HTTPException(status_code=403, detail=f"Your role ({rules.ROLES[user.primary_role]}) may not {perm.replace('_', ' ')}")
