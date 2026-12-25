#!/usr/bin/env bash
set -euo pipefail

# Ozones Core API — Encrypted File Storage Backup Script
STORAGE_DIR="${STORAGE_DIR:-/var/lib/ozones/storage}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/ozones/files}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/storage_${TIMESTAMP}.tar.gz"

mkdir -p "${BACKUP_DIR}"
tar -czf "${OUT_FILE}" -C "${STORAGE_DIR}" .

if [[ -n "${BACKUP_ENCRYPTION_KEY:-}" ]]; then
  openssl enc -aes-256-cbc -salt -pbkdf2 -in "${OUT_FILE}" -out "${OUT_FILE}.enc" -pass "env:BACKUP_ENCRYPTION_KEY"
  rm -f "${OUT_FILE}"
  OUT_FILE="${OUT_FILE}.enc"
fi

sha256sum "${OUT_FILE}" > "${OUT_FILE}.sha256"
find "${BACKUP_DIR}" -type f -mtime "+${RETENTION_DAYS}" -delete
echo "Files backup completed: ${OUT_FILE}"
