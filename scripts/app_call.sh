#!/usr/bin/env bash
# Call the deployed app with the OAuth bearer: scripts/app_call.sh GET /api/health [json-body]
set -euo pipefail
URL=${APP_URL:-https://stryker-uc08-sto-visibility-7474646946702553.aws.databricksapps.com}
TOKEN=$(databricks auth token --profile fevm-serverless-stable-bico5u-oauth -o json | python3 -c "import json,sys; print(json.load(sys.stdin)['access_token'])")
M=$1; PATH_=$2; BODY=${3:-}
if [ -n "$BODY" ]; then
  curl -s -X "$M" -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" ${VIEW_AS:+-H "X-View-As-Role: $VIEW_AS"} -d "$BODY" "$URL$PATH_"
else
  curl -s -X "$M" -H "Authorization: Bearer $TOKEN" ${VIEW_AS:+-H "X-View-As-Role: $VIEW_AS"} "$URL$PATH_"
fi
