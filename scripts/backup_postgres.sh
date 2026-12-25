#!/usr/bin/env bash
set -euo pipefail

# Ozones Core API — PostgreSQL Encrypted Backup Script
# Required env: POSTGRES_DB, POSTGRES_USER, PGPASSWORD, BACKUP_DIR, BACKUP_ENCRYPTION_KEY

BACKUP_DIR="${BACKUP_DIR:-/var/backups/ozones}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/${POSTGRES_DB}_${TIMESTAMP}.sql.gz"

mkdir -p "${BACKUP_DIR}"
pg_dump --format=plain --no-owner --no-privileges -U "${POSTGRES_USER}" "${POSTGRES_DB}" | gzip > "${OUT_FILE}"

if [[ -n "${BACKUP_ENCRYPTION_KEY:-}" ]]; then
  openssl enc -aes-256-cbc -salt -pbkdf2 -in "${OUT_FILE}" -out "${OUT_FILE}.enc" -pass "env:BACKUP_ENCRYPTION_KEY"
  rm -f "${OUT_FILE}"
  OUT_FILE="${OUT_FILE}.enc"
fi

sha256sum "${OUT_FILE}" > "${OUT_FILE}.sha256"
find "${BACKUP_DIR}" -type f -mtime "+${RETENTION_DAYS}" -delete
echo "Backup completed: ${OUT_FILE}"
