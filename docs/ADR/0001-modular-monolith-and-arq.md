# ADR-0001: Modular Monolith & ARQ Background Jobs

## Status
Accepted

## Context
Ozones Core API must support 20 backend modules, run cleanly on a single Ubuntu 24.04 VPS for initial commercial buyers, scale horizontally later, and avoid operational complexity.

## Decision
1. **Modular Monolith** over Microservices: All modules deploy as one FastAPI codebase with strict internal boundaries (`router -> service -> repository -> models`). This provides atomic PostgreSQL transactions across `billing`, `subscriptions`, and `ledger` without distributed 2PC complexity.
2. **ARQ** over Celery/Taskiq: ARQ is lightweight, asyncio-native (matches FastAPI + SQLAlchemy Async), uses Redis directly (already required for rate limiting and caching), supports retries/cron/timeouts, and requires minimal memory on a single VPS.

## Consequences
- Positive: Fast local onboarding, ACID transactions across financial/tenant domains, low infra cost.
- Negative: Scaling a single heavy module requires extracting it later or running separate ARQ worker queues.
