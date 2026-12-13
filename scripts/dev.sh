#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PIDS=()

cleanup() {
  echo ""
  echo "==> Shutting down Ezy-Rig v2 services..."
  for pid in "${PIDS[@]:-}"; do
    if [ -n "${pid}" ] && kill -0 "${pid}" 2>/dev/null; then
      kill "${pid}" 2>/dev/null || true
    fi
  done
  wait 2>/dev/null || true
}

trap cleanup INT TERM EXIT

echo "==> [1/3] Starting FastAPI backend on http://127.0.0.1:8000 ..."
(
  cd "${ROOT_DIR}/backend"
  exec uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
) &
PIDS+=("$!")

if [ -d "${ROOT_DIR}/engines/open-bone" ]; then
  echo "==> [2/3] Starting OpenBone Editor on http://127.0.0.1:5174 ..."
  (
    cd "${ROOT_DIR}/engines/open-bone"
    exec env PORT=5174 pnpm --filter @openbone/editor dev -- --host 127.0.0.1 --port 5174
  ) &
  PIDS+=("$!")
else
  echo "==> [2/3] engines/open-bone not found; skipping OpenBone Editor."
  echo "    Run ./scripts/setup.sh first to clone and install UXCentury/open-bone."
fi

echo "==> [3/3] Starting Ezy-Rig v2 Thai UI on http://127.0.0.1:5173 ..."
(
  cd "${ROOT_DIR}/frontend"
  exec npm run dev -- --host 127.0.0.1 --port 5173
) &
PIDS+=("$!")

echo ""
echo "Ezy-Rig v2 is running:"
echo "  - Thai Studio UI : http://127.0.0.1:5173"
echo "  - FastAPI Backend: http://127.0.0.1:8000"
echo "  - OpenBone Editor: http://127.0.0.1:5174"
echo "Press Ctrl+C to stop all services."

wait
