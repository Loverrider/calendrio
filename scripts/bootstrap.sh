#!/usr/bin/env bash
# Create .venv, install pinned third-party deps + the 8 local packages (editable), build the web app.
# Requires: uv, python >= 3.11, node + npm. Re-runnable.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
[ -d .venv ] || uv venv .venv
uv pip install --python .venv/bin/python -r requirements.txt
for d in packages/anatomical-schema services/ingestion services/anatomical-reconstruction \
         services/biomechanics services/surgical-planning services/validation services/registration services/api; do
  uv pip install --python .venv/bin/python --no-deps -e "$d"
done
(cd apps/web && npm ci && npm run build)
echo "bootstrap done. Demo data:  .venv/bin/python scripts/make_demo_data.py ;  run:  scripts/run_demo.sh"
