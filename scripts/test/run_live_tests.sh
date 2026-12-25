#!/usr/bin/env bash
set -Eeuo pipefail

: "${TEST_DATABASE_URL:?Set TEST_DATABASE_URL to a dedicated disposable PostgreSQL database}"
: "${TEST_REDIS_URL:?Set TEST_REDIS_URL to a dedicated Redis database, e.g. redis://127.0.0.1:6379/1}"
: "${DATABASE_URL_SYNC:?Set DATABASE_URL_SYNC to the ozones_migrator URL for Alembic}"

export DATABASE_URL="$TEST_DATABASE_URL"
export REDIS_URL="$TEST_REDIS_URL"
export ENVIRONMENT=testing
export PAYMENT_DEFAULT_PROVIDER=mock
export EMAIL_BACKEND=mock
export DB_POOL_SIZE="${DB_POOL_SIZE:-2}"
export DB_MAX_OVERFLOW="${DB_MAX_OVERFLOW:-2}"

python - <<'PYTEST'
import asyncio
import os
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

async def main():
    engine = create_async_engine(os.environ["TEST_DATABASE_URL"], pool_size=1, max_overflow=0)
    try:
        async with engine.connect() as conn:
            row = (await conn.execute(text("SELECT current_user, r.rolsuper, r.rolbypassrls FROM pg_roles r WHERE r.rolname = current_user"))).one()
            if row.rolsuper or row.rolbypassrls:
                raise SystemExit("TEST_DATABASE_URL must use ozones_app (non-superuser, NOBYPASSRLS).")
            print(f"PostgreSQL test role: {row.current_user} (restricted)")
    finally:
        await engine.dispose()

asyncio.run(main())
PYTEST

redis-cli -u "$TEST_REDIS_URL" ping
alembic upgrade head
pytest -v
