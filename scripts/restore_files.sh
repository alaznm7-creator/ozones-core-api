#!/usr/bin/env bash
set -euo pipefail

# Ozones Core API — Encrypted File Storage Restore Script
BACKUP_FILE="${1:?Backup archive path is required}"
TARGET_DIR="${2:?Target restore directory is required}"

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
  TMP_FILE="$(mktemp --suffix=.tar.gz)"
  openssl enc -d -aes-256-cbc -pbkdf2 -in "${BACKUP_FILE}" -out "${TMP_FILE}" -pass "env:BACKUP_ENCRYPTION_KEY"
  SOURCE_TAR="${TMP_FILE}"
else
  SOURCE_TAR="${BACKUP_FILE}"
fi

mkdir -p "${TARGET_DIR}"
tar -xzf "${SOURCE_TAR}" -C "${TARGET_DIR}"
echo "Files restored into: ${TARGET_DIR}"
