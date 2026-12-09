"""Runtime settings from the environment. On Databricks Apps every value comes from the bundle's app config
(env / value_from); locally from the shell. No workspace-specific literal is needed to run elsewhere."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from backend.model import catalog


def _env(name: str, default: str | None = None) -> str | None:
    v = os.getenv(name)
    return v if v not in (None, "", "none") else default


@dataclass(frozen=True)
class Settings:
    app_name: str = field(default_factory=lambda: _env("APP_NAME", "stryker-uc08-sto-visibility"))
    catalog: str = field(default_factory=lambda: _env("UC_CATALOG", "serverless_stable_bico5u_catalog"))
    uc_schema: str = field(default_factory=lambda: _env("UC_SCHEMA", catalog.UC_SCHEMA))
    pg_schema: str = field(default_factory=lambda: _env("PG_SCHEMA", catalog.PG_SCHEMA))
    warehouse_id: str | None = field(default_factory=lambda: _env("DATABRICKS_WAREHOUSE_ID"))
    lakebase_endpoint: str | None = field(default_factory=lambda: _env("LAKEBASE_ENDPOINT"))
    lakebase_project: str | None = field(default_factory=lambda: _env("LAKEBASE_PROJECT"))
    lakebase_branch: str | None = field(default_factory=lambda: _env("LAKEBASE_BRANCH"))
    pg_host: str | None = field(default_factory=lambda: _env("PGHOST"))
    pg_database: str = field(default_factory=lambda: _env("PGDATABASE", "databricks_postgres"))
    pg_user: str | None = field(default_factory=lambda: _env("PGUSER"))
    pg_port: int = field(default_factory=lambda: int(_env("PGPORT", "5432")))
    refresh_job_id: str | None = field(default_factory=lambda: _env("REFRESH_JOB_ID"))
    bootstrap_admins: tuple = field(default_factory=lambda: tuple(
        e.strip().lower() for e in (_env("BOOTSTRAP_ADMINS", "") or "").split(",") if e.strip()))
    profile: str | None = field(default_factory=lambda: _env("DATABRICKS_PROFILE"))
    host: str | None = field(default_factory=lambda: _env("DATABRICKS_HOST"))
    teams_webhook_url: str | None = field(default_factory=lambda: _env("TEAMS_WEBHOOK_URL"))
    smtp_host: str | None = field(default_factory=lambda: _env("SMTP_HOST"))
    smtp_port: int = field(default_factory=lambda: int(_env("SMTP_PORT", "587")))
    smtp_user: str | None = field(default_factory=lambda: _env("SMTP_USER"))
    smtp_password: str | None = field(default_factory=lambda: _env("SMTP_PASSWORD"))
    smtp_from: str | None = field(default_factory=lambda: _env("SMTP_FROM"))
    local_user: str | None = field(default_factory=lambda: _env("LOCAL_DEV_USER"))
    disable_lakebase: bool = field(default_factory=lambda: _env("DISABLE_LAKEBASE", "0") == "1")
    disable_warehouse: bool = field(default_factory=lambda: _env("DISABLE_WAREHOUSE", "0") == "1")
    on_apps: bool = field(default_factory=lambda: bool(_env("DATABRICKS_APP_PORT")))

    @property
    def fq(self) -> str:
        return f"{self.catalog}.{self.uc_schema}"


_settings: Settings | None = None


def get() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reset_for_tests(**overrides) -> Settings:
    global _settings
    base = Settings()
    _settings = Settings(**{**base.__dict__, **overrides})
    return _settings
