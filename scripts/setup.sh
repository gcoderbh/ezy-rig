#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OPENBONE_REPO="https://github.com/UXCentury/open-bone.git"
OPENBONE_SHA="7664cbd398d641157947ba837c46ec839e4a5039"
OPENBONE_DIR="${ROOT_DIR}/engines/open-bone"

echo "==> [1/3] Bootstrapping UXCentury/open-bone (${OPENBONE_SHA})..."
mkdir -p "${ROOT_DIR}/engines"
if [ ! -d "${OPENBONE_DIR}/.git" ]; then
  git clone "${OPENBONE_REPO}" "${OPENBONE_DIR}"
fi
git -C "${OPENBONE_DIR}" fetch origin "${OPENBONE_SHA}" --depth 1 || git -C "${OPENBONE_DIR}" fetch --all
git -C "${OPENBONE_DIR}" checkout --detach "${OPENBONE_SHA}"

OPENBONE_PATCH_DIR="${ROOT_DIR}/patches/open-bone"
if [ -d "${OPENBONE_PATCH_DIR}" ]; then
  echo "==> Applying local OpenBone patches from ${OPENBONE_PATCH_DIR}..."
  shopt -s nullglob
  for patch in "${OPENBONE_PATCH_DIR}"/*.patch; do
    patch_name="$(basename "${patch}")"
    if git -C "${OPENBONE_DIR}" apply --reverse --check "${patch}" 2>/dev/null; then
      echo "    - ${patch_name}: already applied, skipping."
    elif git -C "${OPENBONE_DIR}" apply --check "${patch}" 2>/dev/null; then
      git -C "${OPENBONE_DIR}" apply "${patch}"
      echo "    - ${patch_name}: applied."
    else
      echo "ERROR: Failed to apply OpenBone patch ${patch_name} cleanly against ${OPENBONE_SHA}." >&2
      exit 1
    fi
  done
  shopt -u nullglob
fi

echo "==> Installing OpenBone JS dependencies..."
(cd "${OPENBONE_DIR}" && pnpm install --frozen-lockfile)

echo "==> [2/3] Syncing backend Python dependencies with uv..."
(cd "${ROOT_DIR}/backend" && uv sync)

if [ -f "${ROOT_DIR}/frontend/package.json" ]; then
  echo "==> [3/3] Installing frontend dependencies..."
  (cd "${ROOT_DIR}/frontend" && npm install)
else
  echo "==> [3/3] frontend/package.json not present yet; skipping frontend install."
fi

echo "==> Setup complete."
