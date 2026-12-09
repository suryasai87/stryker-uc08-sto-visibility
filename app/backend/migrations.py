"""Idempotent Lakebase migrations + seed-if-empty, run at app startup AS THE APP SERVICE PRINCIPAL so the SP owns its
schema. Never drops anything; only CREATE ... IF NOT EXISTS, additive ALTERs and seed rows when tables are empty."""
from __future__ import annotations

from backend import lakebase, rules, settings
from backend.model import catalog


def ddl(s: str) -> list[str]:
    roles = ", ".join(f"'{r}'" for r in rules.ROLES)
    return [
        f"CREATE SCHEMA IF NOT EXISTS {s}",
        f"""CREATE TABLE IF NOT EXISTS {s}.app_user_role (
            email text NOT NULL, role text NOT NULL CHECK (role IN ({roles})),
            granted_by text NOT NULL, granted_at timestamptz NOT NULL DEFAULT now(), reason text,
            PRIMARY KEY (email, role))""",
        f"""CREATE TABLE IF NOT EXISTS {s}.role_audit (
            audit_id bigserial PRIMARY KEY, email text NOT NULL, role text NOT NULL,
            action text NOT NULL CHECK (action IN ('grant', 'revoke', 'bootstrap')), actor text NOT NULL, reason text,
            at timestamptz NOT NULL DEFAULT now())""",
        f"""CREATE TABLE IF NOT EXISTS {s}.rule_config (
            rule_code text NOT NULL, param text NOT NULL, value numeric NOT NULL, unit text, description text,
            updated_by text NOT NULL DEFAULT 'seed', updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (rule_code, param))""",
        f"""CREATE TABLE IF NOT EXISTS {s}.config_history (
            change_id bigserial PRIMARY KEY, rule_code text NOT NULL, param text NOT NULL, old_value numeric, new_value numeric NOT NULL,
            actor text NOT NULL, reason text NOT NULL, at timestamptz NOT NULL DEFAULT now())""",
        f"""CREATE TABLE IF NOT EXISTS {s}.exception_case (
            case_id bigserial PRIMARY KEY, case_ref text UNIQUE, rule_code text NOT NULL,
            sto_item_key text NOT NULL, sto_number text NOT NULL, sto_item text NOT NULL,
            supplying_plant text, receiving_plant text, lane text, division text, transfer_type text, material text, material_description text,
            metric_label text, metric_value numeric, value_usd numeric, facts jsonb NOT NULL DEFAULT '{{}}'::jsonb,
            condition_since date, detected_at timestamptz NOT NULL DEFAULT now(), last_evaluated_at timestamptz NOT NULL DEFAULT now(),
            recommended_priority text NOT NULL, recommended_root_cause text NOT NULL, recommended_action text NOT NULL,
            recommended_owner_role text NOT NULL,
            decision text NOT NULL DEFAULT 'Pending' CHECK (decision IN ('Pending', 'Approved', 'Overridden', 'Rejected')),
            decision_reason text, decided_by text, decided_at timestamptz,
            priority text NOT NULL CHECK (priority IN ('P1', 'P2', 'P3')), root_cause text NOT NULL, owner_role text NOT NULL, owner_email text,
            status text NOT NULL DEFAULT 'Open' CHECK (status IN ('Open', 'In progress', 'Resolved', 'Dismissed')), resolution text,
            due_at timestamptz NOT NULL, escalation_level int NOT NULL DEFAULT 0, last_reminder_at timestamptz,
            last_activity_at timestamptz NOT NULL DEFAULT now(), data_source text, version int NOT NULL DEFAULT 1)""",
        f"""CREATE UNIQUE INDEX IF NOT EXISTS exception_case_one_open
            ON {s}.exception_case (rule_code, sto_item_key) WHERE status IN ('Open', 'In progress')""",
        f"""CREATE TABLE IF NOT EXISTS {s}.exception_event (
            event_id bigserial PRIMARY KEY, case_id bigint NOT NULL REFERENCES {s}.exception_case (case_id),
            event_type text NOT NULL, actor text NOT NULL, from_value text, to_value text, reason text,
            details jsonb NOT NULL DEFAULT '{{}}'::jsonb, at timestamptz NOT NULL DEFAULT now())""",
        f"CREATE INDEX IF NOT EXISTS exception_event_case ON {s}.exception_event (case_id, at)",
        f"""CREATE TABLE IF NOT EXISTS {s}.notification_outbox (
            message_id bigserial PRIMARY KEY, case_id bigint REFERENCES {s}.exception_case (case_id),
            trigger text NOT NULL, channel text NOT NULL CHECK (channel IN ('teams', 'email')), recipient text NOT NULL,
            recipient_role text, subject text NOT NULL, body text NOT NULL, payload jsonb NOT NULL DEFAULT '{{}}'::jsonb,
            status text NOT NULL CHECK (status IN ('SENT', 'FAILED', 'SIMULATED')), adapter_detail text,
            created_at timestamptz NOT NULL DEFAULT now(), sent_at timestamptz)""",
        f"""CREATE TABLE IF NOT EXISTS {s}.serving_sync_log (
            sync_id bigserial PRIMARY KEY, started_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz,
            status text NOT NULL, tables jsonb NOT NULL DEFAULT '{{}}'::jsonb, gold_built_at text, actor text NOT NULL, error text)""",
        f"""CREATE TABLE IF NOT EXISTS {s}.job_trigger_log (
            trigger_id bigserial PRIMARY KEY, job_id text NOT NULL, run_id bigint, actor text NOT NULL,
            triggered_at timestamptz NOT NULL DEFAULT now(), last_state text, last_checked_at timestamptz, run_page_url text, note text)""",
    ]


def comments(s: str) -> list[str]:
    out = []
    for t, (comment, _pk, _dom) in catalog.LAKEBASE.items():
        if t in catalog.SERVING_TABLES:
            continue
        out.append(f"COMMENT ON TABLE {s}.{t} IS '{comment.replace(chr(39), chr(39) * 2)}'")
    return out


def run(log=print) -> dict:
    """Create/upgrade the schema and seed config + bootstrap admins. Returns a summary."""
    s = settings.get().pg_schema
    with lakebase.conn() as c:
        with c.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (s,))
            for stmt in ddl(s) + comments(s):
                cur.execute(stmt)
            cur.execute(f"SELECT count(*) AS n FROM {s}.rule_config")
            seeded_config = 0
            if cur.fetchone()["n"] == 0:
                for (rule, param), (value, unit, desc) in rules.DEFAULT_CONFIG.items():
                    cur.execute(f"INSERT INTO {s}.rule_config (rule_code, param, value, unit, description) VALUES (%s, %s, %s, %s, %s)",
                                (rule, param, value, unit, desc))
                    seeded_config += 1
            else:  # additive: params introduced by a newer release
                for (rule, param), (value, unit, desc) in rules.DEFAULT_CONFIG.items():
                    cur.execute(f"""INSERT INTO {s}.rule_config (rule_code, param, value, unit, description)
                                    VALUES (%s, %s, %s, %s, %s) ON CONFLICT (rule_code, param) DO NOTHING""", (rule, param, value, unit, desc))
        c.commit()
    admins = bootstrap_admins()
    log(f"migrations ok (schema {s}, config seeded {seeded_config}, bootstrap admins {admins})")
    return {"schema": s, "config_seeded": seeded_config, "bootstrap_admins": admins}


def bootstrap_admins() -> list[str]:
    """The deployer becomes admin: BOOTSTRAP_ADMINS (set at deploy time from the CLI user) plus the app's creator."""
    from backend import identity
    emails = set(settings.get().bootstrap_admins)
    creator = identity.app_creator()
    if creator:
        emails.add(creator.lower())
    if not emails:
        return []
    s = settings.get().pg_schema
    added = []
    with lakebase.conn() as c:
        with c.cursor() as cur:
            for e in sorted(emails):
                cur.execute(f"""INSERT INTO {s}.app_user_role (email, role, granted_by, reason)
                                VALUES (%s, 'admin', 'bootstrap', 'Deployer / app creator') ON CONFLICT DO NOTHING RETURNING email""", (e,))
                if cur.fetchone():
                    cur.execute(f"INSERT INTO {s}.role_audit (email, role, action, actor, reason) VALUES (%s, 'admin', 'bootstrap', 'system', %s)",
                                (e, "Deployer / app creator bootstrap"))
                    added.append(e)
        c.commit()
    return added
