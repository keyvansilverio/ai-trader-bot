#!/usr/bin/env bash
# Smoke test pós-deploy do AI Trader Bot (API local ou OCI HTTPS via Caddy)
set -euo pipefail

BASE_URL="${1:-http://127.0.0.1:8000}"
API_TOKEN="${2:-${APP_API_TOKEN:-}}"

echo "==> Executando smoke test em ${BASE_URL}..."

curl -fsS "${BASE_URL}/health/live" | grep -q '"alive"'
echo "OK /health/live"

curl -fsS "${BASE_URL}/health/ready" | grep -q '"ready"'
echo "OK /health/ready"

HEADERS_FILE="$(mktemp)"
trap 'rm -f "${HEADERS_FILE}"' EXIT
curl -fsS -D "${HEADERS_FILE}" -o /dev/null "${BASE_URL}/health/live"

for hdr in "x-content-type-options" "x-frame-options" "referrer-policy" "content-security-policy"; do
  if ! grep -qi "^${hdr}:" "${HEADERS_FILE}"; then
    echo "FALHA: Header de segurança ausente: ${hdr}" >&2
    exit 1
  fi
done
if [[ "${BASE_URL}" == https://* ]]; then
  if ! grep -qi "^strict-transport-security:" "${HEADERS_FILE}"; then
    echo "FALHA: Header Strict-Transport-Security ausente em HTTPS" >&2
    exit 1
  fi
fi
echo "OK security headers"

UNAUTH_STATUS="$(curl -s -o /dev/null -w '%{http_code}' "${BASE_URL}/api/dashboard")"
if [[ -n "${API_TOKEN}" ]]; then
  if [[ "${UNAUTH_STATUS}" != "401" ]]; then
    echo "FALHA: /api/dashboard sem token retornou HTTP ${UNAUTH_STATUS} (esperado 401)" >&2
    exit 1
  fi
  echo "OK /api/dashboard bloqueado sem token (401)"
  curl -fsS "${BASE_URL}/api/dashboard" \
    -H "Authorization: Bearer ${API_TOKEN}" \
    | grep -q '"total_equity"'
  echo "OK /api/dashboard autenticado com Bearer token"
else
  echo "AVISO: APP_API_TOKEN não informado; testando /api/dashboard sem Bearer (esperado apenas em dev local)."
  curl -fsS "${BASE_URL}/api/dashboard" | grep -q '"total_equity"'
  echo "OK /api/dashboard (dev)"
fi

echo "==> Smoke test finalizado com sucesso!"
