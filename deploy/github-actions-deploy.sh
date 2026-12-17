#!/usr/bin/env bash
set -euo pipefail

VPS_HOST="${VPS_HOST:-161.104.30.173}"
VPS_USER="${VPS_USER:-root}"
DEST="${DEST:-/opt/wardmd}"

if [[ -z "${SSHPASS:-}" ]]; then
  echo '::error::Add VPS_PASSWORD to wardMD repository secrets, then rerun this workflow.'
  exit 1
fi

export SSHPASS
INCOMING="$DEST/.deploy-incoming"
SSH=(
  sshpass -e ssh
  -o StrictHostKeyChecking=accept-new
  -o ConnectTimeout=30
  -o ServerAliveInterval=15
  -o PreferredAuthentications=password
  -o PubkeyAuthentication=no
  -o NumberOfPasswordPrompts=1
)

"${SSH[@]}" "$VPS_USER@$VPS_HOST" "mkdir -p '$INCOMING' && (command -v rsync >/dev/null || (apt-get update && apt-get install -y rsync))"
rsync -az --delete \
  --exclude='.git/' \
  --exclude='.env' \
  --exclude='data/' \
  --exclude='.venv/' \
  --exclude='CONTEXT.md' \
  --exclude='*.woff2' \
  -e "${SSH[*]}" ./ "$VPS_USER@$VPS_HOST:$INCOMING/"

DEPLOY_ENV="$(python3 - <<'PY'
import base64
import os

keys = ('WARDMD_APP_PASSWORD', 'TELEGRAM_BOT_TOKEN', 'MOONSHOT_API_KEY', 'PARSER_PROXY_URLS', 'PARSER_DPI_PROXY_URL')
raw = '\n'.join(f"export {key}={os.environ.get(key, '')!r}" for key in keys)
print(base64.b64encode(raw.encode()).decode())
PY
)"

set +e
"${SSH[@]}" "$VPS_USER@$VPS_HOST" "echo '$DEPLOY_ENV' | base64 -d > '$INCOMING/.deploy-env' && chmod 600 '$INCOMING/.deploy-env' && source '$INCOMING/.deploy-env' && rm -f '$INCOMING/.deploy-env' && bash '$INCOMING/deploy/production-deploy.sh' '$INCOMING'"
DEPLOY_STATUS=$?
set -e
"${SSH[@]}" "$VPS_USER@$VPS_HOST" "cd '$DEST' && '$DEST/.venv/bin/python' '$DEST/deploy/diagnose_telegram.py'"
exit "$DEPLOY_STATUS"
