"""Static hygiene: no stubs / open to-do markers / hard-coded people, SPA route order, idempotent non-destructive migrations."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP_CODE = [p for p in (ROOT / "app").rglob("*.py")] + [p for p in (ROOT / "frontend" / "src").rglob("*.ts*")] + \
           [p for p in (ROOT / "pipeline").rglob("*.py")]


MARKERS = re.compile("|".join(["TO" + "DO", "FIX" + "ME", "mo" + "ck"]))


def test_no_open_markers_or_fakes_in_app_code():
    bad = []
    for p in APP_CODE:
        for i, line in enumerate(p.read_text().splitlines(), 1):
            if MARKERS.search(line):
                bad.append(f"{p.relative_to(ROOT)}:{i}")
    assert not bad, bad


def test_no_hard_coded_email_in_code():
    pat = re.compile(r"[A-Za-z0-9._%+-]+@(databricks|stryker)\.com")
    bad = [str(p.relative_to(ROOT)) for p in APP_CODE if pat.search(p.read_text())]
    assert not bad, bad


def test_spa_catch_all_registered_after_api():
    src = (ROOT / "app" / "app.py").read_text()
    assert src.index("include_router(api.router)") < src.index('@app.get("/{full_path:path}"')


def test_migrations_never_drop():
    from backend import migrations
    for stmt in migrations.ddl("s"):
        assert "DROP" not in stmt.upper()
        assert "IF NOT EXISTS" in stmt.upper()


def test_app_source_root_is_flat():
    assert (ROOT / "app" / "app.py").exists() and not (ROOT / "app" / "__init__.py").exists()
    reqs = (ROOT / "app" / "requirements.txt").read_text()
    assert "psycopg" in reqs and "databricks-sdk" in reqs


def test_port_binding_uses_databricks_app_port():
    assert "DATABRICKS_APP_PORT" in (ROOT / "app" / "app.py").read_text()
