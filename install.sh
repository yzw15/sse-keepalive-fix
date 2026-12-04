#!/usr/bin/env bash
set -euo pipefail

REPO_RAW="https://raw.githubusercontent.com/yzw15/sse-keepalive-fix/main"
BIN_DIR="${HOME}/.local/bin"
BIN_PATH="${BIN_DIR}/sse-keepalive-fix"

SKILL_ONLY=0
NO_RUN=0
DRY_RUN=0

for arg in "$@"; do
  case "$arg" in
    --skill-only) SKILL_ONLY=1 ;;
    --no-run) NO_RUN=1 ;;
    --dry-run) DRY_RUN=1 ;;
    -h|--help)
      cat <<'EOF'
Usage: install.sh [OPTIONS]

Options:
  --skill-only   Only install the Agent Skill (Antigravity / Codex / Claude Code / Cursor)
  --no-run       Install CLI & Skill without modifying Clash Verge Rev config yet
  --dry-run      Preview Clash Verge Rev changes without writing config files
EOF
      exit 0
      ;;
  esac
done

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 (>= 3.9) is required." >&2
  exit 1
fi

echo "==> Installing sse-keepalive-fix CLI to ${BIN_PATH}"
mkdir -p "${BIN_DIR}"
curl -fsSL "${REPO_RAW}/skills/sse-keepalive-fix/scripts/sse_keepalive.py" -o "${BIN_PATH}"
chmod +x "${BIN_PATH}"

install_skill_to() {
  local target_root="$1"
  local skill_dir="${target_root}/sse-keepalive-fix"
  mkdir -p "${skill_dir}/scripts" "${skill_dir}/references"
  curl -fsSL "${REPO_RAW}/skills/sse-keepalive-fix/SKILL.md" -o "${skill_dir}/SKILL.md"
  cp "${BIN_PATH}" "${skill_dir}/scripts/sse_keepalive.py"
  chmod +x "${skill_dir}/scripts/sse_keepalive.py"
  curl -fsSL "${REPO_RAW}/skills/sse-keepalive-fix/references/root-cause.md" -o "${skill_dir}/references/root-cause.md"
  curl -fsSL "${REPO_RAW}/skills/sse-keepalive-fix/references/clash-verge-templates.md" -o "${skill_dir}/references/clash-verge-templates.md"
  echo "    Installed Agent Skill -> ${skill_dir}"
}

echo "==> Detecting AI Agent skill directories..."
INSTALLED_ANY_SKILL=0
for base in \
  "${HOME}/.gemini/config" \
  "${HOME}/.codex" \
  "${HOME}/.claude" \
  "${HOME}/.cursor"; do
  if [ -d "${base}" ]; then
    install_skill_to "${base}/skills"
    INSTALLED_ANY_SKILL=1
  fi
done

if [ "${INSTALLED_ANY_SKILL}" -eq 0 ]; then
  install_skill_to "${HOME}/.gemini/config/skills"
fi

if ! echo ":${PATH}:" | grep -q ":${BIN_DIR}:"; then
  echo ""
  echo "Note: Add ${BIN_DIR} to your PATH if 'sse-keepalive-fix' is not found:"
  echo "  export PATH=\"\$HOME/.local/bin:\$PATH\""
fi

if [ "${SKILL_ONLY}" -eq 1 ] || [ "${NO_RUN}" -eq 1 ]; then
  echo ""
  echo "Done! Run '${BIN_PATH} auto' whenever you are ready to patch Clash Verge Rev."
  exit 0
fi

echo ""
echo "==> Running sse-keepalive-fix auto..."
if [ "${DRY_RUN}" -eq 1 ]; then
  python3 "${BIN_PATH}" auto --dry-run
else
  python3 "${BIN_PATH}" auto
fi
