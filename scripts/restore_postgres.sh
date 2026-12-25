#!/usr/bin/env bash
set -euo pipefail

# Ozones Core API — PostgreSQL Restore Script
# Usage: ./scripts/restore_postgres.sh <backup_file.sql.gz[.enc]>

BACKUP_FILE="${1:?Backup file path is required}"
TARGET_DB="${TARGET_DB:?TARGET_DB is required}"
POSTGRES_USER="${POSTGRES_USER:?POSTGRES_USER is required}"

if [[ -f "${BACKUP_FILE}.sha256" ]]; then
  sha256sum -c "${BACKUP_FILE}.sha256"
fi

TMP_FILE=""
cleanup() {
  [[ -n "${TMP_FILE}" && -f "${TMP_FILE}" ]] && rm -f "${TMP_FILE}"
}
trap cleanup EXIT

if [[ "${BACKUP_FILE}" == *.enc ]]; then
  : "${BACKUP_ENCRYPTION_KEY:?BACKUP_ENCRYPTION_KEY required for encrypted backups}"
  TMP_FILE="$(mktemp --suffix=.sql.gz)"
  openssl enc -d -aes-256-cbc -pbkdf2 -in "${BACKUP_FILE}" -out "${TMP_FILE}" -pass "env:BACKUP_ENCRYPTION_KEY"
  SOURCE_GZ="${TMP_FILE}"
else
  SOURCE_GZ="${BACKUP_FILE}"
fi

gunzip -c "${SOURCE_GZ}" | psql -U "${POSTGRES_USER}" -d "${TARGET_DB}" --set ON_ERROR_STOP=1
echo "Restore completed into database: ${TARGET_DB}"
