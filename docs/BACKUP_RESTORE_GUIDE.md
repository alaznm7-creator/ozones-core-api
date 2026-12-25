# Backup & Recovery Guide — Ozones Core API

## Target Objectives (Starting Defaults)
- **RPO (Recovery Point Objective):** 24 hours (daily automated backup) — shorten cron frequency (e.g., hourly + WAL archiving) for stricter financial SLAs.
- **RTO (Recovery Time Objective):** < 30 minutes on a fresh Ubuntu 24.04 VPS with pre-built Docker images.

## 1. PostgreSQL Backup & Restore
```bash
export POSTGRES_DB=ozones_core
export POSTGRES_USER=ozones_app
export PGPASSWORD="your_db_password"
export BACKUP_ENCRYPTION_KEY="strong_external_backup_key"
./scripts/backup_postgres.sh
```
Restore into a clean staging/target database:
```bash
export TARGET_DB=ozones_restore_test
export POSTGRES_USER=ozones_app
export BACKUP_ENCRYPTION_KEY="strong_external_backup_key"
./scripts/restore_postgres.sh /var/backups/ozones/<file>.sql.gz.enc
```
> **Verification Status:** `backup_postgres.sh` / `restore_postgres.sh` passed `bash -n` syntax checks, **but live PostgreSQL dump/restore has NOT been executed inside this sandbox**.

## 2. File Storage Backup & Restore
```bash
export STORAGE_DIR=/var/lib/ozones/storage
export BACKUP_DIR=/var/backups/ozones/files
export BACKUP_ENCRYPTION_KEY="strong_external_backup_key"
./scripts/backup_files.sh
./scripts/restore_files.sh /var/backups/ozones/files/<file>.tar.gz.enc /tmp/restore_verify
```
> **Verification Status:** Tested end-to-end (encrypt + SHA-256 verify + decrypt + extract + content match) on a temporary directory inside the sandbox.

## 3. Off-Site Storage & Testing Policy
Always copy encrypted archives + `.sha256` checksums to a separate off-site bucket (S3/B2/MinIO), keep `BACKUP_ENCRYPTION_KEY` strictly outside the VPS, and run a monthly restore drill into an isolated database.
