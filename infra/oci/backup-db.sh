#!/usr/bin/env bash
# Backup diário seguro do SQLite WAL (AI Trader Bot) com criptografia AES-256-CBC e upload para OCI Object Storage
set -euo pipefail
umask 077

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
COMPOSE_FILE="${COMPOSE_FILE:-${ROOT_DIR}/infra/compose/docker-compose.oci.yml}"
DATA_DIR="${TRADER_DATA_DIR:-/data/ai-trader}"
DB_PATH="${TRADER_DB_PATH:-${DATA_DIR}/trader.db}"
BACKUP_DIR="${BACKUP_DIR:-/data/backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"

if [[ -f "${ROOT_DIR}/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "${ROOT_DIR}/.env"
  set +a
fi

DATA_DIR="${TRADER_DATA_DIR:-${DATA_DIR}}"
DB_PATH="${TRADER_DB_PATH:-${DATA_DIR}/trader.db}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "${BACKUP_DIR}"
chmod 700 "${BACKUP_DIR}"

TMP_SQLITE="$(mktemp "${BACKUP_DIR}/ai_trader_${TIMESTAMP}.XXXXXX.db")"
trap 'rm -f "${TMP_SQLITE}"' EXIT

RAW_FILE="${BACKUP_DIR}/ai_trader_${TIMESTAMP}.db.gz"
TARGET_FILE="${RAW_FILE}"

echo "==> Gerando snapshot consistente do SQLite WAL..."
if [[ -f "${DB_PATH}" ]] && command -v python3 >/dev/null 2>&1; then
  python3 - "${DB_PATH}" "${TMP_SQLITE}" <<'PYEOF'
import sqlite3
import sys

src_path, dst_path = sys.argv[1], sys.argv[2]
with sqlite3.connect(src_path, timeout=30.0) as src, sqlite3.connect(dst_path) as dst:
    src.backup(dst)
PYEOF
elif [[ -f "${DB_PATH}" ]] && command -v sqlite3 >/dev/null 2>&1; then
  sqlite3 "${DB_PATH}" ".backup '${TMP_SQLITE}'"
else
  docker compose -f "${COMPOSE_FILE}" exec -T api python -c \
    "import sqlite3; src=sqlite3.connect('/app/data/trader.db', timeout=30.0); dst=sqlite3.connect('/tmp/trader_backup.db'); src.backup(dst); dst.close(); src.close()"
  docker compose -f "${COMPOSE_FILE}" cp api:/tmp/trader_backup.db "${TMP_SQLITE}"
  docker compose -f "${COMPOSE_FILE}" exec -T api rm -f /tmp/trader_backup.db || true
fi

gzip -c "${TMP_SQLITE}" > "${RAW_FILE}"
rm -f "${TMP_SQLITE}"

if [[ -n "${BACKUP_ENCRYPTION_KEY:-}" ]]; then
  echo "==> Criptografando backup com AES-256-CBC (-pbkdf2)..."
  ENC_FILE="${RAW_FILE}.enc"
  openssl enc -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_KEY -in "${RAW_FILE}" -out "${ENC_FILE}"
  rm -f "${RAW_FILE}"
  TARGET_FILE="${ENC_FILE}"
else
  echo "AVISO: BACKUP_ENCRYPTION_KEY não definida; backup local NÃO está criptografado." >&2
fi

if command -v oci >/dev/null 2>&1 && [[ -n "${OCI_BACKUP_BUCKET:-}" ]]; then
  if [[ -z "${BACKUP_ENCRYPTION_KEY:-}" ]]; then
    echo "ERRO: Defina BACKUP_ENCRYPTION_KEY antes de enviar backups para o OCI Object Storage." >&2
    exit 1
  fi
  echo "==> Enviando $(basename "${TARGET_FILE}") para bucket OCI ${OCI_BACKUP_BUCKET}..."
  NS_ARG=()
  if [[ -n "${OCI_BACKUP_NAMESPACE:-}" ]]; then
    NS_ARG=(--namespace-name "${OCI_BACKUP_NAMESPACE}")
  fi
  oci os object put \
    "${NS_ARG[@]}" \
    --bucket-name "${OCI_BACKUP_BUCKET}" \
    --file "${TARGET_FILE}" \
    --name "sqlite/$(basename "${TARGET_FILE}")" \
    --force
else
  echo "==> OCI CLI ou OCI_BACKUP_BUCKET não configurados; mantendo backup local em ${TARGET_FILE}"
fi

echo "==> Limpando backups locais com mais de ${RETENTION_DAYS} dias..."
find "${BACKUP_DIR}" -type f -name 'ai_trader_*' -mtime +"${RETENTION_DAYS}" -delete
echo "==> Backup concluído: ${TARGET_FILE}"
