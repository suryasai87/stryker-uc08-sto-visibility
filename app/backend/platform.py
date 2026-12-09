"""'Where it runs' deep links, built at request time from DATABRICKS_HOST + env (never hard-coded). A failed lookup
drops that item; the endpoint never raises."""
from __future__ import annotations

from backend import notify, settings, ws


def resources() -> dict:
    s = settings.get()
    host = ws.host()

    def url(path: str) -> str | None:
        return f"{host}{path}" if host else None

    groups = []
    compute = []
    app_url = None
    try:
        app_url = notify.app_url()
    except Exception:
        app_url = None
    compute.append({"label": "Databricks App", "value": s.app_name, "url": url(f"/apps/{s.app_name}")})
    if app_url:
        compute.append({"label": "App URL", "value": app_url, "url": app_url})
    if s.warehouse_id:
        compute.append({"label": "SQL warehouse", "value": s.warehouse_id, "url": url(f"/sql/warehouses/{s.warehouse_id}")})
    groups.append({"title": "Compute", "items": compute})

    groups.append({"title": "Unity Catalog", "items": [
        {"label": "Catalog", "value": s.catalog, "url": url(f"/explore/data/{s.catalog}")},
        {"label": "Schema (bronze · silver · gold)", "value": s.fq, "url": url(f"/explore/data/{s.catalog}/{s.uc_schema}")},
        {"label": "Gold STO item", "value": f"{s.fq}.gold_sto_item", "url": url(f"/explore/data/{s.catalog}/{s.uc_schema}/gold_sto_item")},
        {"label": "Reconciliation", "value": f"{s.fq}.gold_reconciliation", "url": url(f"/explore/data/{s.catalog}/{s.uc_schema}/gold_reconciliation")},
    ]})

    lb = []
    project = s.lakebase_project or (s.lakebase_endpoint.split("/branches/")[0] if s.lakebase_endpoint else None)
    branch = s.lakebase_branch or (s.lakebase_endpoint.split("/endpoints/")[0] if s.lakebase_endpoint else None)
    if project:
        pid = project.split("/", 1)[1] if project.startswith("projects/") else project
        lb.append({"label": "Project", "value": project, "url": url(f"/lakebase/projects/{pid}")})
        if branch:
            bid = branch.rsplit("/", 1)[-1]
            lb.append({"label": "Branch", "value": branch, "url": url(f"/lakebase/projects/{pid}/branches/{bid}")})
    lb.append({"label": "Database · schema", "value": f"{s.pg_database} · {s.pg_schema}", "url": None})
    groups.append({"title": "Lakebase", "items": lb})

    jobs = []
    if s.refresh_job_id:
        jobs.append({"label": "Refresh job (silver → gold → reconciliation)", "value": s.refresh_job_id, "url": url(f"/jobs/{s.refresh_job_id}")})
    if jobs:
        groups.append({"title": "Jobs", "items": jobs})
    groups.append({"title": "Notifications", "items": [
        {"label": "Teams adapter", "value": notify.adapters()["teams"], "url": None},
        {"label": "Email adapter", "value": notify.adapters()["email"], "url": None},
    ]})
    return {"host": host, "groups": [g for g in groups if g["items"]]}
