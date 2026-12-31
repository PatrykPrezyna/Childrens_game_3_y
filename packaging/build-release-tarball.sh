#!/bin/bash
# Build a versioned source/install tarball for GitHub Releases.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION="${1:-${GITHUB_REF_NAME:-v0.0.0}}"
VERSION="${VERSION#v}"
NAME="coloring-kiosk-${VERSION}"
OUT_DIR="${ROOT_DIR}/artifacts"
STAGE="${OUT_DIR}/${NAME}"

rm -rf "${STAGE}"
mkdir -p "${STAGE}"

# Copy installable tree (no rsync required)
mkdir -p "${STAGE}"
# shellcheck disable=SC2164
(
  cd "${ROOT_DIR}"
  tar \
    --exclude='.git' \
    --exclude='.venv' \
    --exclude='artifacts' \
    --exclude='__pycache__' \
    --exclude='.pytest_cache' \
    --exclude='.ruff_cache' \
    --exclude='*.egg-info' \
    -cf - .
) | tar -C "${STAGE}" -xf -

# Wrapper so consumers can: tar xf … && sudo ./install.sh
cat >"${STAGE}/install.sh" <<'EOF'
#!/bin/bash
set -euo pipefail
exec "$(cd "$(dirname "$0")" && pwd)/packaging/install.sh" "$@"
EOF
chmod +x \
  "${STAGE}/install.sh" \
  "${STAGE}/packaging/install.sh" \
  "${STAGE}/packaging/uninstall.sh" \
  "${STAGE}/packaging/build-release-tarball.sh" \
  "${STAGE}/packaging/kiosk/coloring-kiosk-session" \
  "${STAGE}/packaging/kiosk/coloring-kiosk-enable-autologin" \
  "${STAGE}/packaging/kiosk/coloring-kiosk-disable-autologin"

mkdir -p "${OUT_DIR}"
TAR="${OUT_DIR}/${NAME}.tar.gz"
tar -C "${OUT_DIR}" -czf "${TAR}" "${NAME}"
echo "Wrote ${TAR}"
sha256sum "${TAR}" | tee "${TAR}.sha256"
