"""Playwright smoke of every page on the DEPLOYED app + one UI-driven workflow with its Lakebase effect verified.

Run: uv run --python 3.11 --with playwright --with databricks-sdk --with 'psycopg[binary]' --with psycopg-pool \
       --index-url https://pypi-proxy.dev.databricks.com/simple/ python tests/ui/e2e_smoke.py
Screenshots → docs/screenshots/. Exit code 1 on any failed check or console error from the app.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
SHOTS = ROOT / "docs" / "screenshots"
SHOTS.mkdir(parents=True, exist_ok=True)
sys.path[:0] = [str(ROOT / "app")]
os.environ.setdefault("DATABRICKS_PROFILE", "fevm-serverless-stable-bico5u")
os.environ.setdefault("LAKEBASE_ENDPOINT", "projects/stryker-demo/branches/production/endpoints/primary")


def cli(*a):
    return json.loads(subprocess.run(["databricks", *a, "-o", "json"], capture_output=True, text=True, check=True).stdout)


URL = cli("apps", "get", "stryker-uc08-sto-visibility", "--profile", "fevm-serverless-stable-bico5u")["url"]
TOKEN = cli("auth", "token", "--profile", "fevm-serverless-stable-bico5u-oauth")["access_token"]
HOST = urlparse(URL).netloc
results: list[tuple[str, bool, str]] = []
console_errors: list[str] = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))


PAGES = [
    ("01-how-it-works", "/how-it-works", "How It Works", "where-it-runs"),
    ("02-overview", "/", "STO position overview", "kpis"),
    ("03-sto-explorer", "/stos", "STO explorer", "sto-table"),
    ("04-sto-detail", "/stos/4900022002", "STO 4900022002", "timeline"),
    ("05-in-transit", "/in-transit", "In-transit monitor", "in-transit-table"),
    ("06-lanes", "/lanes", "Plant-to-plant lanes", "lane-matrix"),
    ("07-exceptions", "/exceptions", "Exceptions", "case-detail"),
    ("08-notifications", "/notifications", "Notifications", "outbox"),
    ("09-reconciliation", "/reconciliation", "Reconciliation", "recon-checks"),
    ("10-metric-dictionary", "/metrics", "Metric dictionary", "metric-table"),
    ("11-data-model", "/data-model", "Data model", "erd"),
    ("12-admin", "/admin", "Admin", "roles"),
]


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        ctx = browser.new_context(viewport={"width": 1600, "height": 1000}, device_scale_factor=1)

        def add_bearer(route):
            if urlparse(route.request.url).netloc == HOST:
                route.continue_(headers={**route.request.headers, "authorization": f"Bearer {TOKEN}"})
            else:
                route.continue_()
        ctx.route("**/*", add_bearer)
        page = ctx.new_page()

        def on_console(msg):
            if msg.type == "error":
                loc = msg.location.get("url", "") if msg.location else ""
                if not loc or HOST in loc:
                    console_errors.append(f"{page.url} :: {msg.text[:200]}")
        page.on("console", on_console)
        page.on("pageerror", lambda e: console_errors.append(f"{page.url} :: pageerror {str(e)[:200]}"))
        page.add_init_script("try { localStorage.removeItem('uc08.viewAs'); localStorage.setItem('uc08.theme','dark'); } catch (e) {}")
        hide_toasts = '[data-testid="toasts"]{display:none!important}'

        for shot, path, title, testid in PAGES:
            page.goto(URL + path, wait_until="domcontentloaded")
            try:
                page.get_by_role("heading", name=title).first.wait_for(timeout=30000)
                page.get_by_test_id(testid).first.wait_for(timeout=30000)
                page.wait_for_timeout(1800)
                src = page.get_by_test_id("source-pill").first.get_attribute("data-source") if page.get_by_test_id("source-pill").count() else "n/a"
                ok = src != "synthetic"
                page.screenshot(path=str(SHOTS / f"{shot}.png"), style=hide_toasts)
                check(f"page {path} renders", ok, f"source={src}")
            except Exception as e:  # noqa: BLE001
                page.screenshot(path=str(SHOTS / f"{shot}-FAILED.png"))
                check(f"page {path} renders", False, str(e)[:160])

        # reconciliation drill to SAP records
        page.goto(URL + "/reconciliation", wait_until="domcontentloaded")
        page.get_by_test_id("check-GI_NET").click()
        page.get_by_test_id("drill-4900012005-00010").click()
        drawer = page.get_by_test_id("records-drawer")
        drawer.get_by_test_id("records-matdoc").wait_for(timeout=30000)
        txt = drawer.inner_text()
        page.wait_for_timeout(600)
        page.screenshot(path=str(SHOTS / "13-reconciliation-drill.png"), style=hide_toasts)
        check("reconciliation drill shows the replayed reversal as excluded", "duplicate landing" in txt and "excluded" in txt)
        page.keyboard.press("Escape")

        # data model levels + export
        page.goto(URL + "/data-model", wait_until="domcontentloaded")
        page.get_by_test_id("erd").wait_for(timeout=30000)
        for lvl in ("architecture", "domain", "entity", "column"):
            page.get_by_test_id(f"erd-level-{lvl}").click()
            page.wait_for_timeout(1500)
            ok = page.get_by_test_id("erd").get_attribute("data-level") == lvl
            page.screenshot(path=str(SHOTS / f"14-data-model-{lvl}.png"), style=hide_toasts)
            check(f"data model level {lvl}", ok)
        page.get_by_test_id("erd-export-svg").click()
        page.get_by_text("Downloaded stryker-uc08-data-model-columns.svg").wait_for(timeout=20000)
        check("data model Export SVG", True)

        # STO detail with reversal trace
        page.goto(URL + "/stos/4900012005", wait_until="domcontentloaded")
        page.get_by_test_id("movements").wait_for(timeout=30000)
        page.wait_for_timeout(1200)
        page.screenshot(path=str(SHOTS / "15-sto-detail-reversal.png"), full_page=False, style=hide_toasts)
        check("STO detail shows the GI reversal pairing", "reverses 4900100006" in page.get_by_test_id("movements").inner_text())

        # UI workflow: approve a pending recommendation with a reason, then check history + Lakebase
        cases = page.request.get(URL + "/api/exceptions?status=open", headers={"Authorization": f"Bearer {TOKEN}"}).json()["data"]["cases"]
        pending = [c for c in cases if c["decision"] == "Pending" and c["rule_code"] != "IC_BILLING_MISSING"]
        if not pending:
            check("UI workflow has a pending case", False, "no pending case left")
        else:
            c = pending[0]
            page.goto(URL + f"/exceptions?case={c['case_id']}", wait_until="domcontentloaded")
            page.get_by_test_id("recommendation").wait_for(timeout=30000)
            page.get_by_test_id("btn-approve").click()
            page.get_by_test_id("decision-reason").fill("UI smoke: recommendation reviewed and approved by the STO coordinator")
            page.get_by_test_id("btn-confirm-decision").click()
            page.get_by_test_id("case-history").get_by_text("decision: Pending → Approved").wait_for(timeout=30000)
            page.get_by_test_id("comment-text").fill("UI smoke: plant asked to confirm the delivery date")
            page.get_by_test_id("btn-comment").click()
            page.get_by_test_id("case-history").get_by_text("UI smoke: plant asked").first.wait_for(timeout=30000)
            page.wait_for_timeout(800)
            page.screenshot(path=str(SHOTS / "16-exception-approved.png"), style=hide_toasts)
            from backend import lakebase, settings
            s = settings.get().pg_schema
            with lakebase.conn() as conn, conn.cursor() as cur:
                cur.execute(f"SELECT decision, decision_reason FROM {s}.exception_case WHERE case_id = %s", (c["case_id"],))
                row = cur.fetchone()
                cur.execute(f"SELECT count(*) AS n FROM {s}.exception_event WHERE case_id = %s AND event_type IN ('decision', 'comment') "
                            f"AND reason LIKE 'UI smoke:%%'", (c["case_id"],))
                n = cur.fetchone()["n"]
            check(f"UI approval of {c['case_ref']} persisted in Lakebase", row["decision"] == "Approved" and n == 2, f"decision={row['decision']} events={n}")

        # View as plant logistics: values hidden, no decision buttons
        page.goto(URL + "/", wait_until="domcontentloaded")
        page.get_by_test_id("kpis").wait_for(timeout=30000)
        page.get_by_test_id("view-as").select_option("plant_ops")
        page.get_by_text("viewing as Plant logistics").wait_for(timeout=20000)
        page.get_by_text("values restricted").first.wait_for(timeout=20000)
        page.wait_for_timeout(1200)
        page.screenshot(path=str(SHOTS / "17-view-as-plant-logistics.png"), style=hide_toasts)
        check("View as plant logistics restricts values", "$" not in page.get_by_test_id("kpis").inner_text())
        page.get_by_test_id("view-as").select_option("")
        page.get_by_text("viewing as").wait_for(state="detached", timeout=20000)

        # light theme
        page.get_by_test_id("theme-toggle").click()
        page.wait_for_timeout(1200)
        page.screenshot(path=str(SHOTS / "18-overview-light.png"), style=hide_toasts)
        check("light theme toggles", "light" in (page.evaluate("document.documentElement.className") or ""))
        page.get_by_test_id("theme-toggle").click()
        browser.close()

    check("no console errors from the app", not console_errors, "; ".join(console_errors[:5]))
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    t = time.time()
    code = main()
    print(f"took {time.time() - t:.0f}s")
    sys.exit(code)
