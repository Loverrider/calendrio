#!/usr/bin/env bash
# Python tests of all packages + web typecheck/tests/build + real-browser e2e. Stops at the first failure.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
echo "== python tests =="
.venv/bin/python -m pytest packages services -q
echo "== web: typecheck / unit tests / build =="
(cd apps/web && npm run typecheck && npm test -- --run && npm run build)
echo "== demo data + e2e (real stack, headless Chromium) =="
.venv/bin/python scripts/make_demo_data.py >/dev/null
node tests/e2e/run.js
node tests/e2e/registration.js
echo "ALL TESTS PASSED"
