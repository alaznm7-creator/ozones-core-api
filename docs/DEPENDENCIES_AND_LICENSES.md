# Dependencies & Licenses

Verify exact installed versions and licenses with `pip-licenses` and scan vulnerabilities with `pip-audit` in CI before commercial distribution.

| Package | License (Typical) | Purpose |
| :--- | :--- | :--- |
| `fastapi` | MIT | Async REST API framework |
| `uvicorn` | BSD-3-Clause | ASGI server |
| `pydantic` / `pydantic-settings` | MIT | Validation & environment settings |
| `email-validator` | Unlicense | RFC email syntax validation |
| `sqlalchemy` | MIT | Async ORM 2.x |
| `psycopg` | LGPL-3.0-or-later | PostgreSQL 3 driver (sync migrations and SQLAlchemy async runtime) |
| `alembic` | MIT | Database migrations |
| `redis` / `arq` | MIT | Distributed cache, rate limiting & async jobs |
| `argon2-cffi` | MIT | Argon2id password hashing |
| `PyJWT` | MIT | JWT signing/verification |
| `cryptography` | Apache-2.0 OR BSD-3-Clause | Fernet/MultiFernet secret encryption |
| `boto3` | Apache-2.0 | S3-compatible object storage adapter |
| `prometheus-client` | Apache-2.0 | Metrics exposition |
| `httpx` | BSD-3-Clause | Async HTTP client (webhooks & tests) |
| `jinja2` / `aiofiles` / `python-multipart` | BSD-3-Clause / Apache-2.0 | Templates, async IO, uploads |
