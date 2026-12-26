#!/bin/sh
# All tests of Section 9, one after the other. Stops at the first group that fails.
set -eu
cd "$(dirname "$0")/.."
echo "== Backend: rules, prices, payments, access, reports (TC-01 to TC-20, TC-22)"
(cd backend && python -m pytest -q)
echo "== Web app: live map logic"
(cd frontend && npm test)
echo "== Browser: live updates, offline for 30 seconds, phone, keyboard (TC-21)"
(cd e2e && python -m pytest -q)
echo "== All tests passed"
