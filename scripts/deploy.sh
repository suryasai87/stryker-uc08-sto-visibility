#!/usr/bin/env bash
# Build + deploy + grant + start + verify the UC08 app. Usage: scripts/deploy.sh [--code-only]
set -euo pipefail
cd "$(dirname "$0")/.."
P=fevm-serverless-stable-bico5u
OAUTH=fevm-serverless-stable-bico5u-oauth
APP=stryker-uc08-sto-visibility
CATALOG=serverless_stable_bico5u_catalog
SCHEMA=stryker_uc08_sto_visibility
WH=caa78c73ee203340
BRANCH=projects/stryker-demo/branches/production

echo "== 1/6 build frontend"
(cd frontend && npm run build >/tmp/uc08_build_frontend.log 2>&1) || { tail -30 /tmp/uc08_build_frontend.log; exit 1; }

echo "== 2/6 bundle deploy"
databricks bundle deploy --profile "$P"

echo "== 3/6 UC grants for the app service principal"
SP=$(databricks apps get "$APP" --profile "$P" -o json | python3 -c "import json,sys; print(json.load(sys.stdin)['service_principal_client_id'])")
echo "   app SP client id: $SP"
.venv/bin/python - "$SP" <<PY
import sys, time
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementState
sp = sys.argv[1]
w = WorkspaceClient(profile="$P")
for stmt in [f"GRANT USE CATALOG ON CATALOG $CATALOG TO \`{sp}\`",
             f"GRANT USE SCHEMA, SELECT ON SCHEMA $CATALOG.$SCHEMA TO \`{sp}\`"]:
    r = w.statement_execution.execute_statement(warehouse_id="$WH", statement=stmt, wait_timeout="50s")
    while r.status.state in (StatementState.PENDING, StatementState.RUNNING):
        time.sleep(1); r = w.statement_execution.get_statement(r.statement_id)
    print("  ", r.status.state.value, stmt)
    if r.status.state != StatementState.SUCCEEDED:
        raise SystemExit(r.status.error.message)
PY

echo "== 4/6 Lakebase OAuth role for the app SP"
if databricks postgres list-roles "$BRANCH" --profile "$P" -o json | grep -q "\"$SP\""; then
  echo "   role present"
else
  echo "   role missing: creating LAKEBASE_OAUTH_V1 role"
  databricks postgres create-role "$BRANCH" --role-id "sp-uc08-sto-visibility" --profile "$P" \
    --json "{\"spec\":{\"identity_type\":\"SERVICE_PRINCIPAL\",\"postgres_role\":\"$SP\",\"auth_method\":\"LAKEBASE_OAUTH_V1\"}}"
fi

echo "== 5/6 deploy + start the app"
databricks bundle run sto_visibility --profile "$P" || echo "   (bundle run returned non-zero; polling the app state)"

echo "== 6/6 verify"
for i in $(seq 1 40); do
  STATE=$(databricks apps get "$APP" --profile "$P" -o json | python3 -c "
import json,sys; a=json.load(sys.stdin)
print((a.get('app_status') or {}).get('state'), (a.get('compute_status') or {}).get('state'), (a.get('active_deployment') or {}).get('status',{}).get('state'), 'pending' if a.get('pending_deployment') else '-')")
  echo "   $STATE"
  case "$STATE" in "RUNNING ACTIVE SUCCEEDED -") break;; esac
  sleep 15
done
URL=$(databricks apps get "$APP" --profile "$P" -o json | python3 -c "import json,sys; print(json.load(sys.stdin)['url'])")
TOKEN=$(databricks auth token --profile "$OAUTH" -o json | python3 -c "import json,sys; print(json.load(sys.stdin)['access_token'])")
curl -s -o /dev/null -w "   GET / -> %{http_code}\n" -H "Authorization: Bearer $TOKEN" "$URL/"
curl -s -H "Authorization: Bearer $TOKEN" "$URL/api/health" | python3 -c "import json,sys; d=json.load(sys.stdin); print('   health', d['startup']['state'], [ (s['step'], s['ok']) for s in d['startup']['steps']])"
echo "   $URL"
