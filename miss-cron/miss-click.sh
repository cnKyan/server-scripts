#!/usr/bin/env bash
# 登录 Halo 并调用想念接口（POST /miss/records）
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${SCRIPT_DIR}/miss-cron.env"
LOG_FILE="${SCRIPT_DIR}/miss-cron.log"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "$(date '+%F %T') [ERROR] missing $ENV_FILE" >> "$LOG_FILE"
  exit 1
fi

# shellcheck disable=SC1090
source "$ENV_FILE"

: "${HALO_BASE:=https://mingyan.love}"
: "${HALO_USERNAME:?HALO_USERNAME required}"
: "${HALO_PASSWORD:?HALO_PASSWORD required}"

API_PATH="/apis/console.api.miss-count.mingyan.love/v1alpha1/miss/records"
WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT

COOKIE="${WORKDIR}/cookies.txt"
LOGIN_HTML="${WORKDIR}/login.html"
ENC_PASS="${WORKDIR}/enc.txt"

log() {
  echo "$(date '+%F %T') $*" >> "$LOG_FILE"
}

if ! curl -fsS -c "$COOKIE" "${HALO_BASE}/login" -o "$LOGIN_HTML"; then
  log "[ERROR] fetch login page failed"
  exit 1
fi

PUBKEY=$(python3 - "$LOGIN_HTML" <<'PY'
import re, sys
html = open(sys.argv[1]).read()
m = re.search(r'const publicKey = "([^"]+)"', html)
if not m:
    raise SystemExit(1)
print(m.group(1).replace("\\/", "/"))
PY
)
if [[ -z "$PUBKEY" ]]; then
  log "[ERROR] publicKey not found"
  exit 1
fi

python3 - "$PUBKEY" "$HALO_PASSWORD" "$WORKDIR/pub.pem" > "$ENC_PASS" <<'PY'
import base64, subprocess, sys, pathlib
key, password, pem_path = sys.argv[1], sys.argv[2], sys.argv[3]
pem = "-----BEGIN PUBLIC KEY-----\n" + "\n".join(key[i:i+64] for i in range(0, len(key), 64)) + "\n-----END PUBLIC KEY-----\n"
pathlib.Path(pem_path).write_text(pem)
enc = subprocess.check_output(
    ["openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", pem_path, "-pkeyopt", "rsa_padding_mode:pkcs1"],
    input=password.encode(),
)
sys.stdout.write(base64.b64encode(enc).decode())
PY

CSRF=$(grep -o 'name="_csrf" value="[^"]*"' "$LOGIN_HTML" | head -1 | sed 's/.*value="//;s/"$//')
ENC=$(cat "$ENC_PASS")

LOGIN_CODE=$(curl -s -b "$COOKIE" -c "$COOKIE" -X POST "${HALO_BASE}/login" \
  --data-urlencode "username=${HALO_USERNAME}" \
  --data-urlencode "password=${ENC}" \
  --data-urlencode "_csrf=${CSRF}" \
  -o /dev/null -w '%{http_code}')

if [[ "$LOGIN_CODE" != "302" && "$LOGIN_CODE" != "200" ]]; then
  log "[ERROR] login failed http=${LOGIN_CODE}"
  exit 1
fi

XSRF=$(awk '$6=="XSRF-TOKEN" {print $7}' "$COOKIE" | tail -1 | python3 -c 'import sys,urllib.parse; print(urllib.parse.unquote(sys.stdin.read().strip()))')

RESP_FILE="${WORKDIR}/resp.json"
HTTP_CODE=$(curl -s -b "$COOKIE" \
  -H "X-XSRF-TOKEN: ${XSRF}" \
  -H "Content-Type: application/json" \
  -X POST "${HALO_BASE}${API_PATH}" \
  -d '{"remark":""}' \
  -o "$RESP_FILE" -w '%{http_code}')

if [[ "$HTTP_CODE" == "200" ]]; then
  NAME=$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("metadata",{}).get("name","?"))' "$RESP_FILE" 2>/dev/null || echo "?")
  log "[OK] miss recorded name=${NAME} http=${HTTP_CODE}"
else
  SNIP=$(head -c 200 "$RESP_FILE" | tr '\n' ' ')
  log "[ERROR] miss API failed http=${HTTP_CODE} body=${SNIP}"
  exit 1
fi
