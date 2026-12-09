# Workspace resources created by UC08 (stryker-uc08-sto-visibility)

Workspace: https://fevm-serverless-stable-bico5u.cloud.databricks.com (id 7474646946702553). Nothing outside these names was
created, changed or deleted.

| Type | Name / id | Link | Notes |
|---|---|---|---|
| Databricks App | `stryker-uc08-sto-visibility` | https://stryker-uc08-sto-visibility-7474646946702553.aws.databricksapps.com · [workspace](https://fevm-serverless-stable-bico5u.cloud.databricks.com/apps/stryker-uc08-sto-visibility) | Bundle resource `sto_visibility`; app SP client id `dec858f9-60fc-4c78-9b0e-1754c17beadf` |
| App resources | `sql-warehouse` (caa78c73ee203340, CAN_USE), `postgres` (production / databricks-postgres, CAN_CONNECT_AND_CREATE), `refresh-job` (CAN_MANAGE_RUN) | – | Declared in `databricks.yml`; existing warehouse and Lakebase project are only *bound*, not created |
| Job | `stryker-uc08-sto-visibility-refresh` (id 573505915111346) | [job](https://fevm-serverless-stable-bico5u.cloud.databricks.com/jobs/573505915111346) | Serverless (environment 3), schedule defined but PAUSED; triggered from the app's Admin page |
| UC schema | `serverless_stable_bico5u_catalog.stryker_uc08_sto_visibility` | [explore](https://fevm-serverless-stable-bico5u.cloud.databricks.com/explore/data/serverless_stable_bico5u_catalog/stryker_uc08_sto_visibility) | 36 Delta tables (17 bronze, 5 reference, 9 silver, 5 gold), every table and column commented |
| UC grants | `USE CATALOG` on the catalog, `USE SCHEMA` + `SELECT` on the schema → app SP | – | Applied by `scripts/deploy.sh` |
| Lakebase Postgres schema | `stryker_uc08_sto_visibility` in `databricks_postgres` on `projects/stryker-demo/branches/production` | [project](https://fevm-serverless-stable-bico5u.cloud.databricks.com/lakebase/projects/stryker-demo) | Created and owned by the app SP at startup; 17 tables (9 workflow/admin + 8 serving copies) |
| Lakebase role | `dbrx-apps-dec858f9-60fc-4c78-9b0e-1754c17beadf` (LAKEBASE_OAUTH_V1) | – | Auto-created by the app's `postgres` resource binding (not created by hand) |
| Workspace files | `/Workspace/Users/<deployer>/.bundle/stryker-uc08-sto-visibility` | – | Bundle deployment root (source of the app and the job) |

Not created: Genie space, dashboards, volumes, secret scopes, Lakebase branches/projects, Buildpad/Confluence/Google
artifacts, GitHub remotes.

## Teardown (only if asked)
`databricks bundle destroy --profile fevm-serverless-stable-bico5u` removes the app and the job. The UC schema
(`DROP SCHEMA serverless_stable_bico5u_catalog.stryker_uc08_sto_visibility CASCADE`) and the Postgres schema
(`DROP SCHEMA stryker_uc08_sto_visibility CASCADE` on databricks_postgres) are separate and must be dropped explicitly.
