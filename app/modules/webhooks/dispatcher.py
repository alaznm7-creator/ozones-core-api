"""Transactional webhook outbox persistence, dispatch, and recovery scheduling."""

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

from app.workers.queue import enqueue_webhook_delivery

logger = logging.getLogger(__name__)

OUTBOX_LEASE_SECONDS = 300
OUTBOX_BATCH_SIZE = 100


def compute_retry_backoff_seconds(attempt: int, base_seconds: int = 30, max_seconds: int = 3600) -> int:
    """Compute bounded exponential backoff for actual webhook delivery failures."""
    safe_attempt = max(1, int(attempt))
    return min(base_seconds * (2 ** (safe_attempt - 1)), max_seconds)


def build_outbox_deliveries(
    endpoints: list[Any],
    organization_id: UUID,
    event_id: str,
    event_type: str,
    payload: dict[str, Any],
    *,
    existing_keys: set[tuple[str, str]] | None = None,
    max_attempts: int = 5,
) -> list[dict[str, Any]]:
    """Build one durable delivery record per active, subscribed endpoint."""
    seen: set[tuple[str, str]] = set(existing_keys or set())
    envelope = {"event_id": event_id, "event_type": event_type, "data": payload}
    specs: list[dict[str, Any]] = []

    for ep in endpoints:
        is_active = ep.get("is_active", True) if isinstance(ep, dict) else getattr(ep, "is_active", True)
        if not is_active:
            continue
        subscribed = ep.get("events", []) if isinstance(ep, dict) else (getattr(ep, "events_json", None) or [])
        if subscribed and event_type not in subscribed and "*" not in subscribed:
            continue
        ep_id = ep["id"] if isinstance(ep, dict) else ep.id
        dedup_key = (str(ep_id), str(event_id))
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        specs.append(
            {
                "organization_id": organization_id,
                "endpoint_id": ep_id,
                "event_id": event_id,
                "event_type": event_type,
                "payload_json": envelope,
                "attempts": 0,
                "max_attempts": max_attempts,
                "status": "pending",
                "next_retry_at": datetime.now(timezone.utc),
            }
        )
    return specs


async def persist_webhook_outbox_records(
    session: Any,
    organization_id: UUID,
    event_id: str,
    event_type: str,
    payload: dict[str, Any],
    *,
    max_attempts: int = 5,
) -> tuple[list[Any], dict[str, Any]]:
    """Persist outbox rows inside the caller's business transaction, before its commit."""
    from sqlalchemy import select

    from app.modules.platform.models import WebhookDelivery, WebhookEndpoint

    ep_res = await session.execute(
        select(WebhookEndpoint).where(
            WebhookEndpoint.organization_id == organization_id,
            WebhookEndpoint.is_active.is_(True),
        )
    )
    endpoints = list(ep_res.scalars().all())
    if not endpoints:
        return [], {}

    existing_res = await session.execute(
        select(WebhookDelivery.endpoint_id, WebhookDelivery.event_id).where(
            WebhookDelivery.organization_id == organization_id,
            WebhookDelivery.event_id == event_id,
        )
    )
    existing_keys = {(str(row[0]), str(row[1])) for row in existing_res.all()}
    specs = build_outbox_deliveries(
        endpoints,
        organization_id=organization_id,
        event_id=event_id,
        event_type=event_type,
        payload=payload,
        existing_keys=existing_keys,
        max_attempts=max_attempts,
    )

    deliveries = []
    for spec in specs:
        record = WebhookDelivery(**spec)
        session.add(record)
        deliveries.append(record)
    if deliveries:
        await session.flush()
    return deliveries, {str(ep.id): ep for ep in endpoints}


def mark_delivery_outcome(
    delivery: Any,
    *,
    success: bool,
    status_code: int | None = None,
    error: str | None = None,
    now: datetime | None = None,
) -> None:
    """Record one worker delivery attempt; queue enqueue failures do not consume attempts."""
    ts = now or datetime.now(timezone.utc)
    if status_code is not None:
        delivery.last_status_code = status_code
    delivery.attempts = int(getattr(delivery, "attempts", 0)) + 1
    delivery.lease_expires_at = None

    if success:
        delivery.status = "delivered"
        delivery.delivered_at = ts
        delivery.next_retry_at = None
        delivery.last_error = None
        return

    delivery.last_error = (error or "Delivery failed")[:500]
    max_attempts = int(getattr(delivery, "max_attempts", 5))
    if delivery.attempts >= max_attempts:
        delivery.status = "failed"
        delivery.next_retry_at = None
    else:
        delivery.status = "pending_retry"
        delivery.next_retry_at = ts + timedelta(seconds=compute_retry_backoff_seconds(delivery.attempts))


def _endpoint_values(endpoint: Any, encryption_keys: str | None) -> tuple[str, str]:
    if isinstance(endpoint, dict):
        return str(endpoint["url"]), str(endpoint["signing_secret"])
    from app.config.settings import get_settings
    from app.security.secrets_crypto import decrypt_secret

    keys = encryption_keys or get_settings().active_webhook_encryption_keys
    return str(endpoint.url), decrypt_secret(endpoint.signing_secret_encrypted, keys)


async def dispatch_pending_outbox_records(
    deliveries: list[Any],
    endpoint_map: dict[str, Any],
    arq_pool: Any | None,
    *,
    encryption_keys: str | None = None,
    session: Any | None = None,
) -> list[dict[str, Any]]:
    """Enqueue persisted delivery IDs; DB state remains recoverable if ARQ is unavailable."""
    outcomes: list[dict[str, Any]] = []
    now = datetime.now(timezone.utc)
    for delivery in deliveries:
        ep_key = str(delivery.endpoint_id)
        endpoint = endpoint_map.get(ep_key)
        if endpoint is None:
            delivery.status = "failed"
            delivery.last_error = "Webhook endpoint is missing or inactive."
            delivery.next_retry_at = None
            delivery.lease_expires_at = None
            outcomes.append({"endpoint_id": ep_key, "event_id": delivery.event_id, "status": "failed"})
            continue

        try:
            # New records are enqueued by durable IDs only. This keeps payloads and signing
            # secrets out of Redis job arguments; legacy test/adapter objects retain compatibility.
            delivery_id = getattr(delivery, "id", None)
            organization_id = getattr(delivery, "organization_id", None)
            if delivery_id is not None and organization_id is not None:
                enq = await enqueue_webhook_delivery(
                    arq_pool=arq_pool,
                    endpoint_url=None,
                    signing_secret=None,
                    event_id=str(delivery.event_id),
                    payload_bytes=None,
                    endpoint_id=ep_key,
                    delivery_id=str(delivery_id),
                    organization_id=str(organization_id),
                    dispatch_token=uuid4().hex,
                )
            else:
                # Compatibility path for old unit fixtures and callers without persisted rows.
                url, secret = _endpoint_values(endpoint, encryption_keys)
                payload_bytes = json.dumps(delivery.payload_json, default=str).encode("utf-8")
                enq = await enqueue_webhook_delivery(
                    arq_pool=arq_pool,
                    endpoint_url=url,
                    signing_secret=secret,
                    event_id=str(delivery.event_id),
                    payload_bytes=payload_bytes,
                    endpoint_id=ep_key,
                )

            if enq["status"] == "enqueued":
                delivery.status = "enqueued"
                delivery.next_retry_at = None
                delivery.lease_expires_at = now + timedelta(seconds=OUTBOX_LEASE_SECONDS)
                delivery.last_error = None
                outcomes.append(
                    {
                        "endpoint_id": ep_key,
                        "event_id": delivery.event_id,
                        "status": "enqueued",
                        "job_id": enq["job_id"],
                    }
                )
            else:
                # Queue failures are transport failures, not HTTP delivery attempts.
                delivery.status = "pending_retry"
                delivery.next_retry_at = now + timedelta(seconds=30)
                delivery.lease_expires_at = None
                delivery.last_error = "Queue unavailable; retained in durable outbox."
                outcomes.append(
                    {
                        "endpoint_id": ep_key,
                        "event_id": delivery.event_id,
                        "status": "pending_retry",
                        "job_id": enq["job_id"],
                        "next_retry_at": delivery.next_retry_at,
                    }
                )
        except Exception as exc:
            logger.warning("Failed to enqueue webhook outbox record %s (%s)", delivery.event_id, type(exc).__name__)
            delivery.status = "pending_retry"
            delivery.next_retry_at = now + timedelta(seconds=30)
            delivery.lease_expires_at = None
            delivery.last_error = "Queue enqueue failed; retained in durable outbox."
            outcomes.append(
                {
                    "endpoint_id": ep_key,
                    "event_id": delivery.event_id,
                    "status": "pending_retry",
                    "error": delivery.last_error,
                    "next_retry_at": delivery.next_retry_at,
                }
            )

    if session is not None and deliveries:
        from app.database.session import apply_tenant_rls_context

        organization_ids = {getattr(d, "organization_id", None) for d in deliveries}
        organization_ids.discard(None)
        if len(organization_ids) > 1:
            raise ValueError("Outbox batch must contain records from a single organization.")
        if organization_ids:
            await apply_tenant_rls_context(session, next(iter(organization_ids)))
        await session.commit()
    return outcomes


async def dispatch_due_webhook_outbox(
    arq_pool: Any | None,
    *,
    batch_size: int = OUTBOX_BATCH_SIZE,
    session_factory: Any | None = None,
    now: datetime | None = None,
) -> dict[str, int]:
    """Recover due and lease-expired webhook deliveries for every active organization.

    The organizations table is intentionally not tenant-RLS protected. Each outbox/endpoint
    query is then executed with that organization's transaction-local RLS context.
    """
    from sqlalchemy import and_, or_, select

    from app.database.session import AsyncSessionLocal, apply_tenant_rls_context
    from app.modules.organizations.models import Organization
    from app.modules.platform.models import WebhookDelivery, WebhookEndpoint

    factory = session_factory or AsyncSessionLocal
    current = now or datetime.now(timezone.utc)
    counters = {"organizations": 0, "scanned": 0, "enqueued": 0, "deferred": 0, "failed": 0}

    async with factory() as discovery_session:
        org_result = await discovery_session.execute(
            select(Organization.id).where(
                Organization.status == "active",
                Organization.deleted_at.is_(None),
            )
        )
        organization_ids = list(org_result.scalars().all())

    for organization_id in organization_ids:
        try:
            async with factory() as session:
                await apply_tenant_rls_context(session, organization_id)
                due_filter = or_(
                    and_(
                        WebhookDelivery.status.in_(("pending", "pending_retry")),
                        or_(WebhookDelivery.next_retry_at.is_(None), WebhookDelivery.next_retry_at <= current),
                    ),
                    and_(
                        WebhookDelivery.status.in_(("enqueued", "delivering")),
                        WebhookDelivery.lease_expires_at.is_not(None),
                        WebhookDelivery.lease_expires_at <= current,
                    ),
                )
                delivery_result = await session.execute(
                    select(WebhookDelivery)
                    .where(WebhookDelivery.organization_id == organization_id, due_filter)
                    .order_by(WebhookDelivery.created_at.asc())
                    .limit(batch_size)
                    .with_for_update(skip_locked=True)
                )
                deliveries = list(delivery_result.scalars().all())
                if not deliveries:
                    await session.rollback()
                    continue

                counters["organizations"] += 1
                counters["scanned"] += len(deliveries)
                # A lease expiry means the worker may have crashed before recording its outcome.
                # Re-dispatch is at-least-once; consumers should deduplicate by event_id.
                for delivery in deliveries:
                    if delivery.status in ("enqueued", "delivering"):
                        delivery.status = "pending_retry"
                        delivery.next_retry_at = current
                        delivery.lease_expires_at = None

                endpoint_ids = {d.endpoint_id for d in deliveries}
                endpoint_result = await session.execute(
                    select(WebhookEndpoint).where(
                        WebhookEndpoint.organization_id == organization_id,
                        WebhookEndpoint.id.in_(endpoint_ids),
                        WebhookEndpoint.is_active.is_(True),
                    )
                )
                endpoint_map = {str(ep.id): ep for ep in endpoint_result.scalars().all()}
                results = await dispatch_pending_outbox_records(
                    deliveries,
                    endpoint_map,
                    arq_pool,
                    session=session,
                )
                counters["enqueued"] += sum(1 for row in results if row["status"] == "enqueued")
                counters["deferred"] += sum(1 for row in results if row["status"] == "pending_retry")
                counters["failed"] += sum(1 for row in results if row["status"] == "failed")
        except Exception as exc:
            logger.error(
                "Webhook outbox recovery failed for organization %s (%s)",
                organization_id,
                type(exc).__name__,
            )
    return counters


async def schedule_webhook_deliveries(
    endpoints: list[dict[str, Any]],
    event_id: str,
    event_type: str,
    payload: dict[str, Any],
    arq_pool: Any | None,
    max_retries: int = 5,
) -> list[dict[str, Any]]:
    """Legacy non-persistent adapter kept for compatibility; production events use the DB outbox."""
    payload_bytes = json.dumps(
        {"event_id": event_id, "event_type": event_type, "data": payload},
        default=str,
    ).encode("utf-8")
    results: list[dict[str, Any]] = []
    seen_endpoint_ids: set[str] = set()
    for ep in endpoints:
        if not ep.get("is_active", True):
            continue
        subscribed = ep.get("events", [])
        if subscribed and event_type not in subscribed and "*" not in subscribed:
            continue
        endpoint_id = str(ep["id"])
        if endpoint_id in seen_endpoint_ids:
            continue
        seen_endpoint_ids.add(endpoint_id)
        try:
            enq = await enqueue_webhook_delivery(
                arq_pool=arq_pool,
                endpoint_url=str(ep["url"]),
                signing_secret=str(ep["signing_secret"]),
                event_id=event_id,
                payload_bytes=payload_bytes,
                endpoint_id=endpoint_id,
            )
            status = "enqueued" if enq["status"] == "enqueued" else "pending_retry"
            results.append(
                {
                    "endpoint_id": endpoint_id,
                    "event_id": event_id,
                    "event_type": event_type,
                    "status": status,
                    "job_id": enq["job_id"],
                    "max_retries": max_retries,
                    "error": None if status == "enqueued" else "Queue unavailable; no durable row was supplied.",
                }
            )
        except Exception as exc:
            results.append(
                {
                    "endpoint_id": endpoint_id,
                    "event_id": event_id,
                    "event_type": event_type,
                    "status": "pending_retry",
                    "job_id": f"webhook:{endpoint_id}:{event_id}",
                    "max_attempts": max_retries,
                    "error": str(exc),
                }
            )
    return results
