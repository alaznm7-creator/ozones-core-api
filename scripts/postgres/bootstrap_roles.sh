#!/usr/bin/env bash
set -Eeuo pipefail

: "${POSTGRES_DB:?Set POSTGRES_DB to the target database name}"
: "${OZONES_MIGRATOR_PASSWORD:?Set OZONES_MIGRATOR_PASSWORD}"
: "${OZONES_APP_PASSWORD:?Set OZONES_APP_PASSWORD}"
POSTGRES_ADMIN_USER="${POSTGRES_ADMIN_USER:-${POSTGRES_USER:-$(id -un)}}"

psql -X -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_ADMIN_USER" \
  --dbname "$POSTGRES_DB" \
  --set=db_name="$POSTGRES_DB" \
  --set=migrator_password="$OZONES_MIGRATOR_PASSWORD" \
  --set=app_password="$OZONES_APP_PASSWORD" <<'SQL'
BEGIN;
SELECT format(
    'CREATE ROLE ozones_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS NOINHERIT PASSWORD %L',
    :'migrator_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ozones_migrator')
\gexec

SELECT format(
    'CREATE ROLE ozones_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT PASSWORD %L',
    :'app_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ozones_app')
\gexec

SELECT 'CREATE ROLE ozones_webhook_resolver NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ozones_webhook_resolver')
\gexec

ALTER ROLE ozones_migrator WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS NOINHERIT PASSWORD :'migrator_password';
ALTER ROLE ozones_app WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT PASSWORD :'app_password';
ALTER ROLE ozones_webhook_resolver WITH NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS;
GRANT ozones_webhook_resolver TO ozones_migrator;
ALTER SCHEMA public OWNER TO ozones_migrator;
GRANT CONNECT ON DATABASE :"db_name" TO ozones_app, ozones_migrator;
GRANT USAGE ON SCHEMA public TO ozones_app, ozones_webhook_resolver;
GRANT CREATE ON SCHEMA public TO ozones_webhook_resolver;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM ozones_app;
REVOKE ozones_migrator FROM ozones_app;
REVOKE ozones_webhook_resolver FROM ozones_app;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM ozones_app;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM ozones_app;

-- Upgrade existing databases whose tables were previously created by the
-- bootstrap/superuser runtime role. Keep object ownership with the migrator.
DO $$
DECLARE
    obj record;
BEGIN
    FOR obj IN
        SELECT n.nspname, c.relname, c.relkind
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relkind IN ('r', 'p', 'S', 'v', 'm', 'f')
          AND c.relowner <> (SELECT oid FROM pg_roles WHERE rolname = 'ozones_migrator')
    LOOP
        IF obj.relkind = 'S' THEN
            EXECUTE format('ALTER SEQUENCE %I.%I OWNER TO ozones_migrator', obj.nspname, obj.relname);
        ELSIF obj.relkind = 'v' THEN
            EXECUTE format('ALTER VIEW %I.%I OWNER TO ozones_migrator', obj.nspname, obj.relname);
        ELSIF obj.relkind = 'm' THEN
            EXECUTE format('ALTER MATERIALIZED VIEW %I.%I OWNER TO ozones_migrator', obj.nspname, obj.relname);
        ELSIF obj.relkind = 'f' THEN
            EXECUTE format('ALTER FOREIGN TABLE %I.%I OWNER TO ozones_migrator', obj.nspname, obj.relname);
        ELSE
            EXECUTE format('ALTER TABLE %I.%I OWNER TO ozones_migrator', obj.nspname, obj.relname);
        END IF;
    END LOOP;

    FOR obj IN
        SELECT n.nspname, p.proname, p.prokind, pg_get_function_identity_arguments(p.oid) AS identity_args
        FROM pg_proc AS p
        JOIN pg_namespace AS n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public'
          AND p.prokind IN ('f', 'p', 'w')
          AND p.proname IN ('resolve_payment_tenant', 'forbid_ledger_mutation', 'forbid_audit_mutation')
          AND p.proowner <> (SELECT oid FROM pg_roles WHERE rolname = 'ozones_migrator')
    LOOP
        EXECUTE format(
            'ALTER %s %I.%I(%s) OWNER TO ozones_migrator',
            CASE WHEN obj.prokind = 'p' THEN 'PROCEDURE' ELSE 'FUNCTION' END,
            obj.nspname,
            obj.proname,
            obj.identity_args
        );
    END LOOP;
END
$$;
ALTER DEFAULT PRIVILEGES FOR ROLE ozones_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ozones_app;
ALTER DEFAULT PRIVILEGES FOR ROLE ozones_migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO ozones_app;
ALTER DEFAULT PRIVILEGES FOR ROLE ozones_migrator IN SCHEMA public
    REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
COMMIT;
SQL

echo "Database roles configured for ${POSTGRES_DB}: ozones_migrator, ozones_app, ozones_webhook_resolver."
