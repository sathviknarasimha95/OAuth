#!/usr/bin/env bash
# Runs after the stack is up + the user has signed in via the UI (i.e., a valid sid cookie exists).
# Pass the cookie value as $1.

set -euo pipefail

SID="${1:?usage: e2e-smoke.sh <sid-cookie-value>}"
BASE="http://localhost:8080"

echo "== /me =="
curl -s -b "sid=$SID" "$BASE/me" | jq .

echo "== /api/repos/repos =="
curl -s -b "sid=$SID" "$BASE/api/repos/repos" | jq 'length'

echo "== /api/access/org/members =="
curl -s -b "sid=$SID" "$BASE/api/access/org/members" | jq 'length'

echo "== audit_events =="
docker compose -f infra/docker-compose.yml exec -T postgres \
  psql -U console -d console -c "select ts, user_login, action, result from audit_events order by ts desc limit 10"
