#!/usr/bin/env bash
set -euo pipefail

SRC="$(cd "${1:-$(dirname "$0")/..}" && pwd)"
DEST=/opt/wardmd
BACKUP_ROOT=/opt/wardmd-backups
SERVICE=wardmd
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP="$BACKUP_ROOT/$STAMP"
ENV_FILE="$DEST/.env"
MONITOR_BEFORE="$(systemctl show monitor -p ActiveState -p SubState -p ActiveEnterTimestamp --no-pager 2>/dev/null || true)"

printf 'WARDMD_MEMORY_BEFORE\n'
free -m || true
ps -eo pid,comm,rss --sort=-rss | head -12 || true

[[ "$SRC" != "$DEST" ]]
for required in app/main.py index.html static/app.js static/styles.css run.py requirements.txt deploy/wardmd.service deploy/wardmd.caddy deploy/install_translation_model.py; do
  [[ -f "$SRC/$required" ]]
done

mkdir -p "$DEST/data" "$BACKUP"
if ! id wardmd >/dev/null 2>&1; then
  useradd --system --home-dir "$DEST" --shell /usr/sbin/nologin wardmd
fi
if [[ ! -x "$DEST/.venv/bin/python" ]]; then
  python3 -m venv "$DEST/.venv"
fi
"$DEST/.venv/bin/python" -m pip install --disable-pip-version-check -q -r "$SRC/requirements.txt"
"$DEST/.venv/bin/python" -m compileall -q "$SRC/app" "$SRC/run.py"
PYTHONPATH="$SRC" "$DEST/.venv/bin/python" -c "import app.main"

for path in app static deploy tests run.py requirements.txt index.html .env.example; do
  if [[ -e "$DEST/$path" ]]; then cp -a "$DEST/$path" "$BACKUP/"; fi
done
if [[ -f "$DEST/data/wardmd.db" ]]; then
  "$DEST/.venv/bin/python" - "$DEST/data/wardmd.db" "$BACKUP/wardmd.db" <<'PY'
import sqlite3, sys
source = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
backup = sqlite3.connect(sys.argv[2])
try: source.backup(backup)
finally:
    backup.close(); source.close()
PY
fi

if [[ ! -f "$ENV_FILE" ]]; then
  GENERATED_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(18))')"
  cat > "$ENV_FILE" <<EOF
PUBLIC_ACCESS=1
APP_PASSWORD=$GENERATED_PASSWORD
SESSION_SECRET=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
COOKIE_SECURE=1
DATABASE_PATH=data/wardmd.db
ARCHIVE_START=2026-01-01
FETCH_INTERVAL_HOURS=2
PARSER_DELAY_SECONDS=0.8
HTML_ARTICLE_ENRICH_LIMIT=20
BACKFILL_MAX_PAGES=12
PARSER_PROXY_URLS=
PARSER_DPI_PROXY_URL=
TELEGRAM_RSS_BRIDGE_URL=https://rss-bridge.org/bridge01/
MOONSHOT_API_KEY=
MOONSHOT_BASE_URL=https://api.moonshot.ai/v1
MOONSHOT_MODEL=kimi-k2.6
TRANSLATION_BATCH_SIZE=3
TRANSLATION_CONCURRENCY=1
TRANSLATION_CONTENT_CHARS=3000
FREE_TRANSLATION_URL=https://translate.google.com/translate_a/single
FREE_TRANSLATION_CHUNK_CHARS=1800
FREE_TRANSLATION_DELAY_SECONDS=0.15
LOCAL_TRANSLATION_MODEL_DIR=data/translation-model
DIGEST_ARTICLE_COUNT=12
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
TELEGRAM_BOT_URL=https://t.me/WrdMD_bot
WARDMD_URL=https://wardmd.ru
EOF
  install -m 0600 /dev/null /root/wardmd-credentials.txt
  printf 'WardMD URL: https://wardmd.ru\nWardMD password: %s\n' "$GENERATED_PASSWORD" > /root/wardmd-credentials.txt
fi

export ENV_FILE
python3 - <<'PY'
import os
from pathlib import Path
path = Path(os.environ["ENV_FILE"])
lines = path.read_text().splitlines()
updates = {
    "PUBLIC_ACCESS": "1",
    "COOKIE_SECURE": "1",
    "WARDMD_URL": "https://wardmd.ru",
    "TELEGRAM_RSS_BRIDGE_URL": "https://rss-bridge.org/bridge01/",
    "MOONSHOT_MODEL": "kimi-k2.6",
    "HTML_ARTICLE_ENRICH_LIMIT": "20",
    "TRANSLATION_BATCH_SIZE": "3",
    "TRANSLATION_CONCURRENCY": "1",
    "TRANSLATION_CONTENT_CHARS": "3000",
    "FREE_TRANSLATION_URL": "https://translate.google.com/translate_a/single",
    "FREE_TRANSLATION_CHUNK_CHARS": "1800",
    "FREE_TRANSLATION_DELAY_SECONDS": "0.15",
    "LOCAL_TRANSLATION_MODEL_DIR": "data/translation-model",
    "DIGEST_ARTICLE_COUNT": "12",
}
for key in ("WARDMD_APP_PASSWORD", "TELEGRAM_BOT_TOKEN", "MOONSHOT_API_KEY", "PARSER_PROXY_URLS", "PARSER_DPI_PROXY_URL"):
    if os.environ.get(key):
        updates["APP_PASSWORD" if key == "WARDMD_APP_PASSWORD" else key] = os.environ[key]
for key, value in updates.items():
    prefix = key + "="
    if any(line.startswith(prefix) for line in lines):
        lines = [prefix + value if line.startswith(prefix) else line for line in lines]
    else:
        lines.append(prefix + value)
path.write_text("\n".join(lines) + "\n")
PY

MODEL_WAS_READY=0
if [[ -s "$DEST/data/translation-model/sentencepiece.model" && -s "$DEST/data/translation-model/model/model.bin" && -s "$DEST/data/translation-model/model/config.json" && -s "$DEST/data/translation-model/model/shared_vocabulary.json" ]]; then
  MODEL_WAS_READY=1
fi
"$DEST/.venv/bin/python" "$SRC/deploy/install_translation_model.py" "$DEST/data/translation-model"
if [[ "$MODEL_WAS_READY" != 1 ]]; then
  PYTHONPATH="$SRC" "$DEST/.venv/bin/python" - "$DEST/data/translation-model" <<'PY'
import sys
from pathlib import Path
from app.translator import LocalEnglishRussianTranslator
translator = LocalEnglishRussianTranslator(Path(sys.argv[1]))
translated = translator.translate("Smart buildings and connected homes")
if not translated or translated == "Smart buildings and connected homes":
    raise RuntimeError("Local translation model self-check failed")
print("WARDMD_TRANSLATION_MODEL_OK")
PY
fi

for path in app static deploy tests; do
  mkdir -p "$DEST/$path"
  rsync -a --delete --exclude='__pycache__/' --exclude='*.pyc' "$SRC/$path/" "$DEST/$path/"
done
for path in run.py requirements.txt index.html .env.example; do
  install -m 0644 "$SRC/$path" "$DEST/$path"
done
(
  cd "$DEST"
  "$DEST/.venv/bin/python" -c 'from app import config; from app.db import Database; print("WARDMD_RECLASSIFY", Database(config.DATABASE_PATH).reclassify_existing())'
)
"$DEST/.venv/bin/python" "$DEST/deploy/fetch_fonts.py" "$DEST/static/fonts"
install -m 0644 "$SRC/deploy/wardmd.service" "/etc/systemd/system/wardmd.service"
chown -R root:wardmd "$DEST/app" "$DEST/static" "$DEST/deploy" "$DEST/tests"
chown root:wardmd "$DEST/run.py" "$DEST/requirements.txt" "$DEST/index.html" "$DEST/.env.example" "$ENV_FILE"
chmod 0640 "$ENV_FILE"
chown -R wardmd:wardmd "$DEST/data"

systemctl daemon-reload
systemctl enable wardmd >/dev/null
systemctl restart wardmd
healthy=0
for attempt in {1..15}; do
  if systemctl is-active --quiet wardmd && curl -fsS --max-time 5 http://127.0.0.1:8001/healthz >/dev/null; then
    healthy=1; break
  fi
  sleep 2
done
if [[ "$healthy" != 1 ]]; then
  journalctl -u wardmd -n 80 --no-pager >&2 || true
  if [[ -d "$BACKUP/app" ]]; then
    echo 'WardMD health check failed; restoring the previous WardMD release.' >&2
    for path in app static deploy tests; do
      if [[ -e "$BACKUP/$path" ]]; then
        rsync -a --delete "$BACKUP/$path/" "$DEST/$path/"
      fi
    done
    for path in run.py requirements.txt index.html .env.example; do
      if [[ -f "$BACKUP/$path" ]]; then cp -a "$BACKUP/$path" "$DEST/$path"; fi
    done
    if [[ -f "$BACKUP/wardmd.db" ]]; then cp -a "$BACKUP/wardmd.db" "$DEST/data/wardmd.db"; fi
    chown -R wardmd:wardmd "$DEST/data"
    systemctl restart wardmd
    for attempt in {1..10}; do
      if systemctl is-active --quiet wardmd && curl -fsS --max-time 5 http://127.0.0.1:8001/healthz >/dev/null; then
        echo 'WardMD rollback is healthy.' >&2
        break
      fi
      sleep 2
    done
  fi
  exit 1
fi

CADDYFILE=/etc/caddy/Caddyfile
CADDY_SITE=/etc/caddy/wardmd.caddy
MARKER='# WardMD isolated site'
if [[ -f "$CADDYFILE" ]]; then
  cp -a "$CADDYFILE" "$BACKUP/Caddyfile"
  install -m 0644 "$SRC/deploy/wardmd.caddy" "$CADDY_SITE"
  if ! grep -qF "$MARKER" "$CADDYFILE"; then
    printf '\n%s\nimport %s\n' "$MARKER" "$CADDY_SITE" >> "$CADDYFILE"
  fi
  caddy validate --config "$CADDYFILE" --adapter caddyfile
  systemctl reload caddy
fi

MONITOR_AFTER="$(systemctl show monitor -p ActiveState -p SubState -p ActiveEnterTimestamp --no-pager 2>/dev/null || true)"
if [[ "$MONITOR_BEFORE" != "$MONITOR_AFTER" ]]; then
  echo 'Safety check failed: monitoring service state or start time changed.' >&2
  exit 1
fi

printf 'WARDMD_DEPLOY_OK\n'
printf 'WARDMD_MEMORY_AFTER\n'
free -m || true
systemctl show wardmd -p MemoryCurrent -p MemoryPeak -p NRestarts --no-pager || true
ps -eo pid,comm,rss --sort=-rss | head -12 || true
systemctl is-active wardmd
curl -fsS http://127.0.0.1:8001/healthz
printf '\nBACKUP_DIR=%s\n' "$BACKUP"
if getent ahostsv4 wardmd.ru >/dev/null 2>&1; then
  curl -k -sS -o /dev/null -w 'WARDMD_HTTPS=%{http_code}\n' --max-time 15 https://wardmd.ru/ || true
else
  printf 'DNS_PENDING=wardmd.ru needs an A record pointing to 161.104.30.173\n'
fi
