# Environment Audit Report (Phase 0)

**Project:** Ozones Core API  
**Baseline date:** 2026-12-23  
**Workspace:** `ozones-core-api/`

## 1. Available Capabilities

| Category | Tool / Library | Status | Details |
| :--- | :--- | :--- | :--- |
| File System | Create / Edit / Read | AVAILABLE | Full read/write access inside workspace directory |
| Python Runtime | `python3` | AVAILABLE | Python 3.11.2 (`/usr/bin/python3`) |
| Web Framework | `fastapi` | AVAILABLE | 0.139.2 |
| Data Validation | `pydantic` | AVAILABLE | 2.13.5 |
| ASGI Server | `uvicorn` | AVAILABLE | 0.35.0 |
| HTTP Client | `httpx` | AVAILABLE | 0.23.3 |
| Cryptography | `cryptography` | AVAILABLE | 38.0.4 |
| Async Files | `aiofiles` | AVAILABLE | 23.1.0 |
| Templates | `Jinja2` | AVAILABLE | 3.1.6 |
| CLI Tools | `git`, `openssl` | AVAILABLE | `/usr/bin/git`, `/usr/bin/openssl` |
| Stdlib | `sqlite3`, `unittest`, `decimal`, `hmac`, `hashlib`, `secrets`, `ast`, `py_compile` | AVAILABLE | Python 3.11 standard library |

## 2. Unavailable Capabilities / Sandbox Constraints

| Category | Tool / Library | Status | Impact |
| :--- | :--- | :--- | :--- |
| Network / Installs | `pip install`, `apt-get`, `curl`, `wget`, `git clone` | NOT AVAILABLE | Outbound internet disabled; cannot install missing packages |
| Containerization | `docker`, `docker-compose` | NOT AVAILABLE | Cannot build images or run Docker Compose locally |
| Database Server | `psql`, `postgres`, `pg_dump` | NOT AVAILABLE | Cannot run live PostgreSQL migrations, RLS, or backup tests |
| Cache / Broker | `redis-server`, `redis-cli` | NOT AVAILABLE | Cannot run live Redis rate limiting or ARQ workers |
| Reverse Proxy | `nginx` | NOT AVAILABLE | Cannot run `nginx -t` or live proxy tests |
| ORM / Migrations | `sqlalchemy`, `alembic`, `psycopg` | NOT AVAILABLE in original baseline sandbox | Live PostgreSQL testing is delegated to the documented local test environment |
| Task Queue | `arq`, `celery`, `taskiq` | NOT AVAILABLE | Cannot run live worker daemon here |
| Auth Libraries | `argon2-cffi`, `passlib`, `bcrypt`, `PyJWT`, `python-jose` | NOT AVAILABLE | Cannot run Argon2id/PyJWT runtime tests here |
| Testing / Lint | `pytest`, `ruff`, `mypy` | NOT AVAILABLE | Cannot run Pytest/Ruff/Mypy here; using `unittest`/`compileall`/`ast` instead |
| Observability / S3 | `structlog`, `prometheus_client`, `boto3`, `minio` | NOT AVAILABLE | Cannot execute S3/Prometheus integration runtime tests here |
| Remote Host | SSH / Cloud / Live VPS | NOT AVAILABLE | Cannot deploy directly to Ubuntu 24.04 VPS |

## 3. Verification Strategy Within Sandbox Limits

> This document records the original v0.1.0 sandbox baseline, not the user phone environment. v1.0.6 uses Psycopg 3 for both SQLAlchemy async operations and Alembic sync migrations.

1. **Syntax & AST Verification:** Run `python3 -m compileall` and `ast.parse` on all `.py` files.
2. **Import & Dependency Graph Audit:** Verify zero circular imports across internal modules using static AST analysis.
3. **Pure-Python / Stdlib Verification Tests:** Execute real `unittest` suites covering pure domain logic (Pydantic validation, double-entry ledger balance math, `Decimal` precision, HMAC webhook signing/verification & replay window, API key hashing & prefix generation, RBAC permission matching, safe path traversal checks, idempotency fingerprinting).
4. **Full Runtime Verification Handoff:** Deliver complete `pytest` suites (unit, integration, tenant isolation, concurrency, financial, security, E2E), `Dockerfile`, `docker-compose.yml`, and `.github/workflows/ci.yml` so the buyer or CI/CD runner can execute full PostgreSQL + Redis + Docker verification.
