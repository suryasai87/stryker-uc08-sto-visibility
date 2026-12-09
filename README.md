# Stryker UC08 · End-to-End STO Visibility

One governed, reconciled view of every Stock Transfer Order: what was requested, confirmed, dispatched, received, what is in
transit and what still awaits shipment, at STO document and item grain, traceable to deliveries, material documents and
intercompany billing, with an exception workflow on Lakebase.

* **App:** https://stryker-uc08-sto-visibility-7474646946702553.aws.databricksapps.com
* **Full documentation:** [docs/PROJECT_DOCUMENTATION.md](docs/PROJECT_DOCUMENTATION.md) (architecture, data model, business rules, redeploy, tests, found & fixed)
* **Created resources:** [CREATED_RESOURCES.md](CREATED_RESOURCES.md)
* **Requirement:** `~/code/stryker-usecases/requirements/uc08.md`

## Layout
| Path | What |
|---|---|
| `app/` | Databricks App source root: `app.py` (FastAPI), `backend/` (read path, workflow, rules, roles, notifications, ER model), `static/` (built SPA), `requirements.txt` |
| `app/backend/model/catalog.py` | Single source of truth for every table: columns, comments, PKs, domains, relationships |
| `pipeline/synth/generate.py` | Deterministic SAP S/4-style generator (every requirement scenario) |
| `pipeline/sql/` | Silver, gold, reconciliation SQL · `pipeline/build.py` runs it through the warehouse or Spark |
| `pipeline/jobs/refresh_job.py` | Serverless refresh job entry |
| `frontend/` | React 19 + Vite 8 + Tailwind v4 + framer-motion + recharts + React Flow |
| `databricks.yml` | Bundle: app + refresh job |
| `scripts/` | `build_uc.py`, `export_snapshot.py`, `deploy.sh`, `row_counts.py`, `app_call.sh` |
| `tests/` | `data/` + `backend/` (offline pytest), `live/` (workspace + deployed app), `ui/e2e_smoke.py` (Playwright) |

## Quick start
```bash
./scripts/deploy.sh                                  # build + deploy + grant + start + verify
.venv/bin/python -m pytest -q                        # offline (65)
(cd frontend && npx vitest run)                      # UI (16)
.venv/bin/python -m pytest tests/live -m live -q     # live (27)
```
