#!/usr/bin/env bash
set -euo pipefail

REPO_RAW="https://raw.githubusercontent.com/yzw15/sse-keepalive-fix/main"
BIN_DIR="${HOME}/.local/bin"
BIN_PATH="${BIN_DIR}/sse-keepalive-fix"

NO_RUN=0
DRY_RUN=0

for arg in "$@"; do
  case "$arg" in
    --no-run) NO_RUN=1 ;;
    --dry-run) DRY_RUN=1 ;;
    -h|--help)
      cat <<'EOF'
Usage: install.sh [OPTIONS]

Options:
  --no-run    Install the CLI to ~/.local/bin/sse-keepalive-fix without modifying Clash Verge Rev yet
  --dry-run   Preview Clash Verge Rev changes without writing config files
EOF
      exit 0
      ;;
  esac
done

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 (>= 3.9) is required." >&2
  exit 1
fi

echo "==> Installing sse-keepalive-fix to ${BIN_PATH}"
mkdir -p "${BIN_DIR}"
curl -fsSL "${REPO_RAW}/sse_keepalive_fix/cli.py" -o "${BIN_PATH}"
chmod +x "${BIN_PATH}"

if ! echo ":${PATH}:" | grep -q ":${BIN_DIR}:"; then
  echo ""
  echo "Note: Add ${BIN_DIR} to your PATH if 'sse-keepalive-fix' is not found:"
  echo "  export PATH=\"\$HOME/.local/bin:\$PATH\""
fi

if [ "${NO_RUN}" -eq 1 ]; then
  echo ""
  echo "Done! Run '${BIN_PATH} auto' whenever you are ready to configure Clash Verge Rev."
  exit 0
fi

echo ""
echo "==> Running sse-keepalive-fix auto..."
if [ "${DRY_RUN}" -eq 1 ]; then
  python3 "${BIN_PATH}" auto --dry-run
else
  python3 "${BIN_PATH}" auto
fi
