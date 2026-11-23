#!/usr/bin/env bash
# Single process demo: API + built web app on http://127.0.0.1:8000 (open it, upload data/demo/phantom_ct_dicom.zip).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
[ -f apps/web/dist/index.html ] || (cd apps/web && npm run build)
[ -f data/demo/phantom_ct_dicom.zip ] || .venv/bin/python scripts/make_demo_data.py
export FDT_AUTH_MODE="${FDT_AUTH_MODE:-disabled}"    # no accounts/tokens: every request is allowed (demo only)
export FDT_ENCRYPTION="${FDT_ENCRYPTION:-disabled}"   # no master key needed (demo only)
export FDT_DATA_DIR="${FDT_DATA_DIR:-$ROOT/data/runtime}"
echo "Facial digital twin demo (SYNTHETIC data, research prototype, NOT for clinical use)"
echo "  web + API : http://127.0.0.1:8000   API docs: http://127.0.0.1:8000/api/docs   data: $FDT_DATA_DIR"
exec .venv/bin/python -m uvicorn fdt_api.app:app --host 127.0.0.1 --port "${PORT:-8000}"
