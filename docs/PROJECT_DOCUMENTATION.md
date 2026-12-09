# Stryker UC08: End-to-End Stock Transfer Order (STO) Visibility and Consolidated Reporting

**App:** https://stryker-uc08-sto-visibility-7474646946702553.aws.databricksapps.com
**Workspace:** fevm-serverless-stable-bico5u (AWS us-east-1) · **UC schema:** `serverless_stable_bico5u_catalog.stryker_uc08_sto_visibility`
**Lakebase:** `projects/stryker-demo` · branch `production` · database `databricks_postgres` · schema `stryker_uc08_sto_visibility`
**All data is synthetic** (deterministic generator, ≤100 rows per table, SAP S/4 field names).

## 1. What the requirement asks and how it is met

| Requirement (uc08.md) | Where |
|---|---|
| Consolidate the STO lifecycle: creation → confirmation → delivery → goods issue → in transit → goods receipt → completion/closure | `gold_sto_item` (item grain) + `gold_sto_document`; lifecycle timeline on the STO detail page |
| Ordered, confirmed, shipped, received, in-transit and outstanding quantities | `ordered_qty`, `requested_qty`, `confirmed_qty`, `delivery_qty`, `shipped_qty`, `received_qty`, `in_transit_qty`, `awaiting_shipment_qty`, `closed_short_qty`, `outstanding_transfer_qty` |
| Intra- and intercompany, partial shipments, multiple deliveries, partial GRs, reversals, cancelled / administratively closed | All occur in the data (25 STOs / 35 items) and are asserted by `tests/data/test_generator.py` |
| Consistent measures: requested vs dispatched vs in transit vs awaiting shipment | `ref_metric_dictionary` (18 governed definitions) + Metric Dictionary page; one quantity bridge holds for every item |
| STO document + item grain with traceability to deliveries and inventory movements | `delivery_list`, `material_document_list`, `billing_document_list` on gold; STO detail tabs (material documents with reversal links, deliveries with batch splits, EKBE, schedule lines, billing) |
| Correct aggregation, no duplication, reconcilable with SAP | 20 reconciliation checks (all PASS) + per-item reconciliation (35/35) + drill to the landed SAP rows |
| Material, plant, organisational, delivery, status and financial information | Material + division (MARA/MAKT/TSPAT), plant + company code (T001W → T001K → T001), delivery (LIKP/LIPS), status, values in document currency and USD (TCURR), intercompany billing (VBRK/VBRP) |
| Reusable across divisions, common definitions | Division is a dimension (MARA.SPART); no business-unit filter in any definition; governed movement-type and lifecycle references |

## 2. Architecture

```
SAP S/4HANA (system of record, never written)
   │ CDC extracts (weekly/daily deltas + one replay)
   ▼
Bronze (17 SAP tables as landed) ──► Silver (dedup · classify · pair reversals) ──► Gold (STO item / document / lane)
   ▲                                     ▲                                             │          │
   │                                     └── Common definitions (movement types,       │          └─► Reconciliation (20 checks)
   │                                         lifecycle statuses, metric dictionary)    │
   │                                                                                    ▼
Refresh job (serverless, rebuild + verify)                         Lakebase: serving copy of gold/silver + workflow
                                                                                        │
                                                          FastAPI + React app (this repo) ──► Teams / email outbox
```

* **Monolith Databricks App** (`app/`): FastAPI `app.py` serves `/api/*` and the built React 19 + Vite 8 + Tailwind v4 SPA
  (`app/static`, SPA catch-all registered after the API). Binds `$DATABRICKS_APP_PORT`.
* **One guarded read path** (`backend/data.py`): Lakebase serving copy → SQL warehouse (UC gold/silver) → bundled labeled
  synthetic snapshot (`backend/snapshot/uc_snapshot.json`). Every GET also has a safety net (`read_endpoint`) that re-runs on
  the snapshot after an unexpected error. Reads never 500; every page shows a source pill (amber "Synthetic" when degraded).
* **Writes** (workflow, roles, thresholds, job trigger, serving sync) go only to Lakebase / the Jobs API and fail loudly
  (400 / 403 / 404 / 409 / 503). Optimistic concurrency: every case write carries `expected_version` (409 on drift).
* **Lakebase ownership**: the app SP runs idempotent migrations at startup (`CREATE SCHEMA IF NOT EXISTS ...`), so the SP
  owns the schema and all 17 tables (verified with `scripts/row_counts.py`). Token minted with
  `w.postgres.generate_database_credential`, psycopg 3 pool with `max_lifetime=3000` and `check_connection`.
* **Serving copy**: 8 `serving_*` tables are refreshed from UC at startup when missing or older than the current gold build
  (`built_at`), from Admin, and automatically after a refresh-job run reaches SUCCESS.
* **Deploy**: Declarative Automation Bundle (`databricks.yml`): the app (inline `config` with `env` / `value_from`) + the
  refresh job. `scripts/deploy.sh` builds, deploys, grants UC to the app SP, checks the Lakebase OAuth role, starts and verifies.

## 3. Data model

36 UC tables (all commented, column by column) + 17 Lakebase tables. Row counts as deployed:

| Layer | Table | Rows | Purpose |
|---|---|---:|---|
| Bronze | bronze_sap_t001 / t001k / t001w / tspat | 5 / 10 / 10 / 3 | Company codes, valuation areas, plants, divisions |
| Bronze | bronze_sap_mara / makt / marc | 14 / 14 / 47 | Materials (OR, MS, NT), texts, plant data (SOBSL 40) |
| Bronze | bronze_sap_ekko / ekpo / eket | 26 / 40 / 36 | STO headers (UB / NB+RESWK), items (with CDC versions), schedule lines (MNG02, WAMNG, WEMNG) |
| Bronze | bronze_sap_ekbe | 67 | PO history (VGABE 6 GI, 1 GR), incl. one replayed row |
| Bronze | bronze_sap_likp / lips | 26 / 37 | Deliveries (NL / NLCC), items incl. batch splits and a replayed row |
| Bronze | bronze_sap_matdoc | 71 | 641/642/643/644/351/647/101/102 + unrelated 601/261, three replayed rows |
| Bronze | bronze_sap_vbrk / vbrp | 14 / 19 | Intercompany invoices (IV), a cancelled original + IVS cancellation, a replayed row |
| Bronze | bronze_sap_tcurr | 8 | EUR/JPY → USD (inverted GDATU, FFACT/TFACT) |
| Reference | ref_movement_type / ref_lifecycle_status / ref_metric_dictionary / ref_extract_control / ref_plant_geo | 12 / 9 / 18 / 17 / 10 | Governed common definitions |
| Silver | silver_plant / material / fx_rate | 10 / 14 / 8 | Conformed dimensions |
| Silver | silver_sto_item / sto_schedule | 35 / 36 | Latest EKPO + EKKO, transfer type from company codes |
| Silver | silver_delivery_item | 36 | Batch-split mains flagged as not counted, VGPOS normalised |
| Silver | silver_goods_movement | 66 | Dedup by MBLNR/MJAHR/ZEILE, signed, each reversal paired with its one original |
| Silver | silver_po_history / billing_item | 66 / 18 | EKBE signed; billing with cancelled/cancellation flags and USD |
| Gold | gold_sto_item | 35 | Item-grain data product (74 columns) |
| Gold | gold_sto_document / gold_sto_lane | 25 / 14 | Document and plant-lane grains |
| Gold | gold_reconciliation / _item | 20 / 35 | Checks vs SAP records with naive figures |
| Lakebase | exception_case / exception_event / notification_outbox | 15 / 29 / 19 | Workflow, full change history, outbox |
| Lakebase | rule_config / config_history | 19 / 1 | Editable thresholds + audit |
| Lakebase | app_user_role / role_audit | 1 / 3 | Personas, grant/revoke audit |
| Lakebase | serving_* (8) / serving_sync_log / job_trigger_log | 14–66 / 3 / 1 | Serving copies, sync and job-trigger logs |

The Data Model page draws it Architecture → Domains → Entities → Columns (12 domains, 41 declared logical relationships
validated against live columns, PKs declared), with Export SVG / Download PNG.

### Scenario catalogue (synthetic data designed to exercise every requirement scenario)
Intracompany UB (US01/US02/US03 → US05 Flower Mound DC, DE01 Kiel → DE05 Duisburg) and intercompany NB with supplying plant
(IE01 Cork / IE02 Limerick / DE01 / US02 → NL01 Venlo EDC, US01/US03/US02 → JP01, IE01 → US05, NL01 → DE05), in USD, EUR and
JPY: batch-split delivery (main item must not count), partial shipment with an open follow-up delivery, three deliveries for
one item, partial GR, GI reversal + re-post (a replayed reversal lands twice), GR reversal + re-post, GR reversal not
re-posted, cancelled item (CDC deletion flag), cancelled header, ATP-unconfirmed, partial ATP confirmation, administratively
closed short, administratively closed with stock still in transit, STO without delivery (351), one-step 647 with the
auto-generated receipt, cancelled and re-issued intercompany invoice, intercompany shipment not billed, sea freight 53 days
in transit, unrelated 601/261 movements. As-of date = extract high-water mark 2026-12-08.

## 4. Business rules

**Measures** (item grain, every source aggregated before joining → no fan-out):
* requested = EKPO.MENGE unless item/header LOEKZ = L · confirmed = Σ EKET.MNG02 · in delivery = Σ LIPS.LFIMG excluding batch-split mains
* dispatched = Σ MATDOC GI (641/643/351/647 +, 642/644/352/648 −) · received = Σ 101 − 102 · in transit = max(dispatched − received, 0)
* awaiting shipment = max(requested − dispatched, 0) on open items (0 when cancelled or ELIKZ) · closed short = max(requested − dispatched, 0) when ELIKZ
* outstanding = awaiting + in transit · **bridge:** requested = received + in transit + awaiting + closed short (checked per item)
* values = qty × NETPR / PEINH in document currency and × TCURR (type M, as-of) in USD · ageing = as-of − posting date of the
  oldest goods issue not yet received (FIFO), buckets 0-7 / 8-14 / 15-30 / >30 days.

**Lifecycle status** (first match wins; `ref_lifecycle_status`): Cancelled → Completed → Administratively closed → Partially
received → Fully shipped / in transit → Partially shipped → Delivery created → Confirmed → Created. All nine occur.

**Exception rules** (`backend/rules.py`, thresholds in Lakebase `rule_config`, editable by admins with a reason):

| Rule | Fires when | Recommends |
|---|---|---|
| IN_TRANSIT_OVERDUE | in transit > 10 days (intra) / 30 days (inter); suppressed when a pending reversal or a closure explains it | Root cause by facts (partial GR, possibly lost, transit delay), plant logistics |
| REVERSAL_PENDING | GR reversed (102) and not re-posted for ≥ 2 days | Re-post the GR, plant logistics |
| AWAITING_SHIPMENT_OVERDUE | awaiting > 0 and > 5 days past the requested date | Cause by stage (open delivery / follow-up delivery / due list / ATP), coordinator |
| CLOSED_WITH_STOCK_IN_TRANSIT | ELIKZ set while stock is still in transit | Post GR or write off, coordinator |
| IC_BILLING_MISSING | intercompany dispatched but not billed for ≥ 2 days | Create IV, intercompany finance |
| UNCONFIRMED_NEAR_DUE | unconfirmed quantity whose schedule-line date is ≤ 14 days away | Run ATP, coordinator |

Priority: P1 when exposure ≥ $100k or age ≥ 2 × threshold, else P2/P3. **Governed-but-editable:** a person approves,
overrides (priority / root cause / owner role) or rejects (→ Dismissed) the recommendation, always with a reason; every
change is an `exception_event`. One case per condition occurrence (a resolved/rejected occurrence is not re-raised);
cleared conditions auto-resolve. **SLA:** P1 48 h, P2 120 h, P3 240 h. **Escalation** when the SLA passes or the
condition has persisted > 30 days; **reminder** to the owner after 24 h without activity. Notifications: Teams Adaptive
Card to the owner role on detection/escalation, email to the assignee; SIMULATED (kept in the outbox) unless
`TEAMS_WEBHOOK_URL` / `SMTP_*` are configured.

**Roles** (Lakebase `app_user_role`, admin grants/revokes with a reason, audited, last-admin guard): Admin; STO coordinator
(decide, assign, detect, reminders); Plant logistics (comment, status; **no prices or values**, one redaction module on every
exit); Intercompany finance (decide on billing exceptions, comment, status); Business viewer (read). Everyone without a row
is a viewer. The deployer becomes admin via `BOOTSTRAP_ADMINS` (= the CLI user at deploy time) and the app creator. Admins
get a **View as** switcher to walk every persona (never grants more than the real admin has).

## 5. Screens
How It Works (animated flow + quantity bridge + "Where it runs" deep links) · Overview (KPIs, division, ageing, status, type,
top lanes) · STO Explorer (status/type/plant/division/material/search, item or document grain) · STO Detail (header, per-item
quantity bridge and 7-stage lifecycle timeline with events, material documents with reversal pairing and landed copies,
deliveries with batch splits, EKBE, schedule lines, billing, exceptions) · In-Transit Monitor (age vs lane standard,
buckets) · Plant Lanes (regional lane map + supplying × receiving matrix, selectable measure) · Exceptions (recommendation
approve/override/reject, assign, status, comment, history, facts, notifications; run detection / reminders) · Notifications
(outbox with adapter status and payloads) · Reconciliation (20 checks with naive figures, per-item drill, SAP-record drawer
marking every excluded row and why) · Metric Dictionary (measures, lifecycle rules, movement types, exception rules) · Data
Model (ER explorer) · Admin (roles + audit, thresholds + history, refresh job, serving sync, platform status).

## 6. How to redeploy

```bash
cd ~/code/stryker-uc08-sto-visibility
uv venv --python 3.11 .venv && uv pip install --python .venv/bin/python --index-url https://pypi-proxy.dev.databricks.com/simple/ \
  "databricks-sdk>=0.81" "psycopg[binary]" psycopg-pool fastapi uvicorn pydantic pytest httpx
(cd frontend && npm install)                       # registry: npm-proxy.dev.databricks.com (frontend/.npmrc)
.venv/bin/python scripts/build_uc.py               # (re)land bronze + silver + gold + reconciliation via the warehouse
.venv/bin/python scripts/export_snapshot.py        # refresh the labeled fallback snapshot
./scripts/deploy.sh                                # build SPA, bundle deploy, UC grants, Lakebase role check, start, verify
```
Routine refresh: Admin → *Run refresh job* (or `databricks bundle run refresh`); the serving copy follows automatically.

## 7. Test results (all run, exit codes checked)

| Suite | Command | Result |
|---|---|---|
| Offline pytest (generator, oracle vs expectations, API contract with every store down / raising, writes 400/403/503, rules, SLA, redaction, ER model, hygiene) | `.venv/bin/python -m pytest -q` | **65 passed** |
| vitest (Overview, STO explorer, STO detail, In-transit, Reconciliation, Metrics, Exceptions decision/409/role gating, Shell, ER adapter + levels + SVG/PNG export) | `cd frontend && npx vitest run` | **16 passed** |
| Live (UC gold = independent oracle for all 35 items, 20/20 PASS, every column commented, relationships vs live columns, 19 UI endpoints non-synthetic, e2e decision 400/403/409/200 → history row, assign → outbox row, override, threshold audit, role grant/revoke + last-admin guard, refresh job from the app → SUCCESS) | `.venv/bin/python -m pytest tests/live -m live -q` | **27 passed** |
| Playwright smoke on the deployed URL (12 pages, recon drill, 4 ER levels + SVG export, reversal trace, UI approval persisted in Lakebase, View-as plant logistics, light theme, no console errors) | `uv run --no-project --python 3.11 --with playwright ... python tests/ui/e2e_smoke.py` | **23/23** |

Screenshots: `docs/screenshots/01-how-it-works.png` … `18-overview-light.png`.

Reconciliation as deployed: ITEM_COUNT 35 = 35 (naive 40) · REQ_QTY 4,453 = 4,453 (naive 5,633) · CONF_QTY 4,393 · DLV_QTY
3,343 (naive 3,863) · GI_NET 3,198 (naive 3,386) · GI_EKBE 3,198 · GI_EKET 3,198 · GR_NET 2,367 (naive 3,007) · GR_EKBE 2,367 ·
GR_EKET 2,367 · IN_TRANSIT 831 · AWAITING 1,205 · BALANCE 0 · REV_MATCH 5 (naive 6) · DUP_MOVEMENTS 66 (naive 71) · BILLED_QTY
1,886 (naive 2,586) · TYPE_CONSISTENCY 0 · VALUE_USD $2,305,871.09 · DOC_ROLLUP 831 · LANE_ROLLUP $3,715,004.24 — **20/20 PASS**.

## 8. Found and fixed

| # | Found | Fix |
|---|---|---|
| 1 | Databricks CTAS cannot carry column comments (`Schema may not be specified in RTAS`) | CTAS, then one `ALTER TABLE ... ALTER COLUMN a COMMENT ..., b COMMENT ...` per table from the model catalog; build verifies 0 uncommented columns |
| 2 | Spark SQL silently drops a doubled single quote (`'SAP''s'` → `SAPs`) | Text rephrased; strings escaped with backslashes everywhere |
| 3 | No item reached "Partially shipped" (every partial shipment had a receipt) | Added STO 4900022012 (100 of 160 dispatched, none received) |
| 4 | Unconfirmed rule dated the case by the earliest schedule line, not the unconfirmed one | `unconfirmed_delivery_date` added to gold; the stale case auto-resolved on the next detection |
| 5 | Detection would re-raise an occurrence a person had already rejected or resolved | One case per condition occurrence (`rule, item, condition_since`) |
| 6 | Serving copy could lag gold after a refresh-job run | SUCCESS on the run triggers a background serving sync; startup syncs when `built_at` differs |
| 7 | First deploy: the app SP's Lakebase role may appear after startup | Migrations retried with back-off; deploy script checks / creates the LAKEBASE_OAUTH_V1 role |
| 8 | Flow diagram: riding dots sat at the SVG origin before their first cycle; edge label clipped | Negative `begin` offsets; wider node spacing, shorter labels |
| 9 | Lane map stacked European plants (Venlo/Duisburg ~60 km) | Per-region schematic projection + collision relaxation; measure selector shows labels |
| 10 | Hygiene test caught placeholder emails in inputs and the deployer email in UI fixtures | Neutral placeholders; fixtures scrubbed to `deployer@example.com` |
| 11 | typescript 7.0.x and fastapi 0.115 are no longer served by the proxies | typescript 7.1.0-beta; local venv uses current FastAPI, the app keeps the Apps-preinstalled FastAPI (code is compatible with both) |

## 9. Decisions and limitations
* **No LLM/agent**: the requirement is reporting + reconciliation; recommendations are deterministic rules (auditable,
  testable) with human approve/override/reject, so the agentic-layer house rule does not apply.
* **No Genie space** was created (not required; "Where it runs" lists only real resources).
* **Notifications are SIMULATED** (no Teams webhook / SMTP in the demo workspace); the adapters are real and switch on
  when `TEAMS_WEBHOOK_URL` / `SMTP_HOST` + `SMTP_FROM` are set.
* **As-of date** is the extract high-water mark (2026-12-08) so ageing is reproducible; SLA clocks use real time.
* **Confirmed quantity** = EKET.MNG02 (ATP-committed) — confirmation dates are not modelled.
* **Bronze is re-landed only in `--mode full`**; the routine refresh rebuilds reference, silver, gold and reconciliation.
