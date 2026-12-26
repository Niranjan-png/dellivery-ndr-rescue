#!/bin/sh
# Starts the whole system locally (fake TMS, Python app, Worker) and drives it in a browser.
# Usage: sh ui-check.sh tests/ui.mjs <existing-screenshot-folder>   (needs Microsoft Edge)
export PYTHONUTF8=1; PY=.venv/Scripts/python.exe; [ -x $PY ] || PY=.venv/bin/python
D=$(mktemp -d); SEC=local-$$
npx --no-install wrangler d1 migrations apply ndr-rescue --local --persist-to $D/state >$D/m 2>&1
$PY tests/fake_server.py >$D/f 2>&1 & A=$!
DB_URL=http://127.0.0.1:8787/db GATEWAY_SECRET=$SEC EVAL_ENABLED=true TMS_URL=http://127.0.0.1:8799 OPS_PASSWORD=rescue-demo-2026 $PY -m uvicorn server:app --app-dir src --port 8790 >$D/s 2>&1 & B=$!
timeout 170 node node_modules/wrangler/bin/wrangler.js dev --port 8787 --persist-to $D/state --var GATEWAY_SECRET:$SEC --var BACKEND_URL:http://127.0.0.1:8790 >$D/w 2>&1 </dev/null & W=$!
for i in $(seq 40); do curl -sf -m 3 localhost:8787/api/health/db && break; sleep 1; done
curl -s -X POST -H "x-gateway-secret: $SEC" localhost:8787/api/internal/tick; sleep 5
timeout 120 node "$1" "$2"; rc=$?
grep -A12 Traceback $D/s | tail -30; kill $A $B $W 2>/dev/null; exit $rc
