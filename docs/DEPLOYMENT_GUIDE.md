# Deployment Guide — Ubuntu Server 24.04 LTS

> **Note:** Remote VPS deployment has **not** been executed from this sandbox. Run these steps on your target server.

## 1. Server Hardening
1. Keep the `ozones_app` database credentials separate from the bootstrap and migration credentials. The API role must never be a table owner, superuser, or `BYPASSRLS` role.
2. Create a non-root sudo user and disable SSH password login (`PasswordAuthentication no`, `PermitRootLogin no`).
3. Configure UFW firewall:
   ```bash
   sudo ufw allow OpenSSH
   sudo ufw allow 80/tcp
   sudo ufw allow 443/tcp
   sudo ufw enable
   ```
4. Install `fail2ban` and enable automatic security updates (`unattended-upgrades`).

## 2. Install Docker & Compose
Install official Docker Engine + `docker-compose-plugin` following Docker's Ubuntu 24.04 repository guide.

## 3. Configure Environment & Secrets
```bash
git clone <your-private-repo> ozones-core-api
cd ozones-core-api
cp .env.example .env
chmod 600 .env
# Generate strong secrets:
openssl rand -hex 64   # SECRET_KEY
openssl rand -hex 64   # JWT_SECRET_KEY
```
Set `ENVIRONMENT=production`, `DEBUG=false`, and update `ALLOWED_HOSTS`, `CORS_ORIGINS`, and `deployment/nginx/nginx.conf` with your domain.

## 4. Obtain TLS Certificate (Let's Encrypt / Certbot)
Install Certbot, issue a certificate for your domain, and verify paths match `deployment/nginx/nginx.conf`.

## 5. Build, Migrate & Launch
The `.env` file must contain three different database passwords: bootstrap, migrator, and runtime. The database remains owned by the bootstrap administrator; the migrator owns the `public` schema and its application objects. Never use the bootstrap or migrator credentials in the API runtime URL.

```bash
docker compose build
docker compose up -d
```

The Compose stack initializes the roles on a new PostgreSQL volume and runs the `migrate` one-shot service as `ozones_migrator` before starting API/Worker. The Nginx TLS proxy is intentionally disabled by default so a fresh install does not restart-loop while certificates are absent. After placing valid certificates under `/etc/letsencrypt` and updating the server name in `deployment/nginx/nginx.conf`, start it with `LETSENCRYPT_DIR=/etc/letsencrypt docker compose --profile tls up -d nginx`. For an existing PostgreSQL volume created by an older release, run `scripts/postgres/bootstrap_roles.sh` with the bootstrap administrator before the first v1.0.6 migration; init scripts do not rerun on an initialized volume.

## 6. Post-Deploy Verification
- `curl -fsS https://api.yourdomain.com/api/v1/health/live`
- `curl -fsS https://api.yourdomain.com/api/v1/health/ready`
- Verify `/docs` returns `404` when `ENVIRONMENT=production`.
- Schedule `scripts/backup_postgres.sh` via cron/systemd timer and test restore on a staging DB.

## 7. Rollback Plan
1. Keep the previous Docker image tag before deploying updates.
2. Take a fresh `backup_postgres.sh` snapshot before running `alembic upgrade head`.
3. If an update fails, revert to the previous image tag and restore the pre-migration backup only if destructive schema changes occurred.


## Platform superadmin and RLS
All cross-tenant admin routes must depend on `require_superadmin`. That dependency verifies the persisted superadmin flag and sets the transaction-local `app.is_platform_admin` setting for the same request-scoped database session. Do not set this setting manually in tenant routes or expose it as a client-controlled API parameter. PostgreSQL policies use it only as an additional server-authorized policy path; the application role remains `NOBYPASSRLS` and is never a table owner.
