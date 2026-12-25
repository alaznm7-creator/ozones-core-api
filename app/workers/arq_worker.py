"""ARQ background worker with real email dispatch, SSRF-hardened webhook delivery, retries, and ledger reconciliation."""

import json
import logging
from typing import Any
from urllib.parse import urlparse, urlunparse

from app.modules.webhooks.ssrf import validate_and_resolve_webhook_target, validate_redirect_blocked
from app.modules.webhooks.dispatcher import dispatch_due_webhook_outbox, mark_delivery_outcome
from app.security.crypto import sign_webhook_payload

logger = logging.getLogger(__name__)


async def _record_dead_letter(ctx: dict[str, Any], job_name: str, payload: dict[str, Any], error: str) -> None:
    """Persist failed job payload in Redis DLQ list (or structured log when Redis is absent)."""
    redis_client = ctx.get("redis")
    if redis_client is not None:
        await redis_client.lpush(
            f"dlq:{job_name}",
            json.dumps({"job": job_name, "error": error, "payload": payload}, default=str),
        )
    logger.error("Dead-letter recorded for %s: %s", job_name, error)


def _build_default_email_provider():
    """Build configured EmailProvider lazily so workers/tests don't require pydantic_settings at import time."""
    from app.config.settings import get_settings
    from app.integrations.email.base import MockEmailProvider, SMTPEmailProvider

    settings = get_settings()
    if settings.EMAIL_BACKEND == "smtp" and settings.SMTP_HOST:
        return SMTPEmailProvider(
            host=settings.SMTP_HOST,
            port=settings.SMTP_PORT,
            username=settings.SMTP_USER,
            password=settings.SMTP_PASSWORD,
            use_tls=settings.SMTP_USE_TLS,
            from_address=settings.EMAIL_FROM_ADDRESS,
        )
    return MockEmailProvider()


async def send_email_task(
    ctx: dict[str, Any],
    recipient: str,
    subject: str,
    body: str,
    idempotency_key: str | None = None,
) -> dict[str, str]:
    """Dispatch email via configured EmailProvider.send_email() with idempotency, retry, and DLQ handling."""
    redis_client = ctx.get("redis")
    if idempotency_key and redis_client is not None:
        acquired = await redis_client.set(f"job:email:{idempotency_key}", "1", nx=True, ex=86400)
        if not acquired:
            return {"status": "duplicate_ignored", "recipient": recipient}

    provider = ctx.get("email_provider") or _build_default_email_provider()

    try:
        result = await provider.send_email(recipient=recipient, subject=subject, body_text=body)
        if result.status == "failed":
            raise RuntimeError(result.error or "Email provider returned failed status.")
        return {
            "status": result.status,
            "provider": result.provider,
            "recipient": recipient,
            "message_id": result.message_id or "",
        }
    except Exception as exc:
        if idempotency_key and redis_client is not None:
            await redis_client.delete(f"job:email:{idempotency_key}")
        job_try = int(ctx.get("job_try", 1))
        if job_try >= WorkerSettings.max_tries:
            await _record_dead_letter(
                ctx,
                "send_email_task",
                {"recipient": recipient, "subject": subject, "idempotency_key": idempotency_key},
                str(exc),
            )
        raise


def _rewrite_url_with_pinned_ip(url: str, pinned_ip: str) -> tuple[str, str]:
    """Return (pinned_url, original_host_header) so HTTP connects to the validated IP (defeats DNS rebinding)."""
    parsed = urlparse(url)
    original_host = parsed.netloc
    host_for_ip = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    netloc = f"{host_for_ip}:{parsed.port}" if parsed.port else host_for_ip
    pinned_url = urlunparse(parsed._replace(netloc=netloc))
    return pinned_url, original_host


async def _post_webhook_payload(
    ctx: dict[str, Any],
    endpoint_url: str,
    signing_secret: str,
    event_id: str,
    payload_bytes: bytes,
) -> dict[str, Any]:
    """Perform one SSRF-hardened HTTPS attempt and return the remote status code."""
    import httpx

    resolver = ctx.get("dns_resolver")
    validated_url, pinned_ip = validate_and_resolve_webhook_target(
        endpoint_url,
        require_https=True,
        resolver=resolver,
    )
    pinned_url, original_host = _rewrite_url_with_pinned_ip(validated_url, pinned_ip)
    signature, timestamp = sign_webhook_payload(signing_secret, payload_bytes)
    headers = {
        "Content-Type": "application/json",
        "Host": original_host,
        "X-Ozones-Event-Id": event_id,
        "X-Ozones-Timestamp": str(timestamp),
        "X-Ozones-Signature": signature,
    }
    transport = ctx.get("http_transport")
    parsed_orig = urlparse(validated_url)
    orig_hostname = (parsed_orig.hostname or "").rstrip(".")
    extensions = {"sni_hostname": orig_hostname} if parsed_orig.scheme.lower() == "https" else {}
    client_kwargs: dict[str, Any] = {"timeout": 10.0, "follow_redirects": False, "verify": True}
    if transport is not None:
        client_kwargs["transport"] = transport
    async with httpx.AsyncClient(**client_kwargs) as client:
        req = client.build_request(
            "POST",
            pinned_url,
            content=payload_bytes,
            headers=headers,
            extensions=extensions,
        )
        response = await client.send(req, follow_redirects=False)
        validate_redirect_blocked(response.status_code, response.headers.get("location"))
        response.raise_for_status()
        return {"status_code": response.status_code, "event_id": event_id, "pinned_ip": pinned_ip}


async def _deliver_persisted_webhook(
    ctx: dict[str, Any], delivery_id: str, organization_id: str
) -> dict[str, Any]:
    """Load, send, and persist the outcome of a durable WebhookDelivery row."""
    from datetime import datetime, timedelta, timezone
    from uuid import UUID

    from sqlalchemy import select

    from app.config.settings import get_settings
    from app.database.session import AsyncSessionLocal, apply_tenant_rls_context
    from app.modules.platform.models import WebhookDelivery, WebhookEndpoint
    from app.security.secrets_crypto import decrypt_secret

    factory = ctx.get("db_session_factory") or AsyncSessionLocal
    org_id = UUID(str(organization_id))
    row_data: dict[str, Any] | None = None
    async with factory() as session:
        await apply_tenant_rls_context(session, org_id)
        result = await session.execute(
            select(WebhookDelivery, WebhookEndpoint)
            .join(WebhookEndpoint, WebhookEndpoint.id == WebhookDelivery.endpoint_id)
            .where(
                WebhookDelivery.id == UUID(str(delivery_id)),
                WebhookDelivery.organization_id == org_id,
                WebhookEndpoint.organization_id == org_id,
            )
            .with_for_update()
        )
        pair = result.one_or_none()
        if pair is None:
            await session.rollback()
            return {"status": "not_found", "delivery_id": delivery_id}
        delivery, endpoint = pair
        if delivery.status in ("delivered", "failed"):
            await session.rollback()
            return {"status": delivery.status, "delivery_id": delivery_id}
        if (
            delivery.status == "pending_retry"
            and delivery.next_retry_at is not None
            and delivery.next_retry_at > datetime.now(timezone.utc)
        ):
            await session.rollback()
            return {"status": "not_due", "delivery_id": delivery_id}
        lease = delivery.lease_expires_at
        now = datetime.now(timezone.utc)
        if (
            delivery.status == "delivering"
            and lease is not None
            and lease > now
            and int(ctx.get("job_try", 1)) <= 1
        ):
            await session.rollback()
            return {"status": "in_progress", "delivery_id": delivery_id}
        if not endpoint.is_active:
            delivery.status = "failed"
            delivery.last_error = "Webhook endpoint is inactive."
            delivery.next_retry_at = None
            delivery.lease_expires_at = None
            await session.commit()
            return {"status": "failed", "delivery_id": delivery_id}

        now = datetime.now(timezone.utc)
        delivery.status = "delivering"
        delivery.lease_expires_at = now + timedelta(seconds=300)
        await session.commit()
        row_data = {
            "url": endpoint.url,
            "secret_encrypted": endpoint.signing_secret_encrypted,
            "payload": delivery.payload_json,
            "event_id": delivery.event_id,
        }

    assert row_data is not None
    outcome: dict[str, Any] | None = None
    error_message: str | None = None
    try:
        # Decryption/configuration failures are durable delivery failures too. They must not
        # leave the row stuck in `delivering` until the lease expires without recording why.
        settings = get_settings()
        signing_secret = decrypt_secret(
            row_data["secret_encrypted"], settings.active_webhook_encryption_keys
        )
        payload_bytes = json.dumps(row_data["payload"], default=str).encode("utf-8")
        outcome = await _post_webhook_payload(
            ctx,
            row_data["url"],
            signing_secret,
            str(row_data["event_id"]),
            payload_bytes,
        )
    except Exception as exc:
        # Persist a safe summary; exception messages may contain URL query parameters/secrets.
        error_message = f"{type(exc).__name__}: webhook delivery failed"

    async with factory() as session:
        await apply_tenant_rls_context(session, org_id)
        result = await session.execute(
            select(WebhookDelivery)
            .where(
                WebhookDelivery.id == UUID(str(delivery_id)),
                WebhookDelivery.organization_id == org_id,
            )
            .with_for_update()
        )
        delivery = result.scalar_one_or_none()
        if delivery is None:
            await session.rollback()
            raise RuntimeError("Webhook delivery record disappeared before outcome persistence.")
        if delivery.status == "delivered":
            await session.rollback()
            return {"status": "delivered", "delivery_id": delivery_id}
        if outcome is not None:
            mark_delivery_outcome(
                delivery,
                success=True,
                status_code=int(outcome["status_code"]),
            )
            await session.commit()
            return {"status": "delivered", "delivery_id": delivery_id, "status_code": outcome["status_code"]}

        mark_delivery_outcome(delivery, success=False, error=error_message)
        status = delivery.status
        next_retry_at = delivery.next_retry_at.isoformat() if delivery.next_retry_at else None
        await session.commit()
        return {"status": status, "delivery_id": delivery_id, "next_retry_at": next_retry_at}


async def deliver_webhook_task(
    ctx: dict[str, Any],
    delivery_id_or_endpoint_url: str,
    organization_id_or_signing_secret: str,
    event_id: str | None = None,
    payload_bytes: bytes | None = None,
) -> dict[str, Any]:
    """Deliver a durable record by ID; retain a legacy direct-payload path for older callers."""
    if event_id is not None and payload_bytes is not None:
        # Backward compatibility for pre-v1.0.5 queued jobs only. New jobs carry IDs only.
        try:
            return await _post_webhook_payload(
                ctx,
                delivery_id_or_endpoint_url,
                organization_id_or_signing_secret,
                event_id,
                payload_bytes,
            )
        except Exception as exc:
            job_try = int(ctx.get("job_try", 1))
            if job_try >= WorkerSettings.max_tries:
                await _record_dead_letter(
                    ctx,
                    "deliver_webhook_task",
                    {"event_id": event_id},
                    f"{type(exc).__name__}: webhook delivery failed",
                )
            raise
    return await _deliver_persisted_webhook(
        ctx, delivery_id_or_endpoint_url, organization_id_or_signing_secret
    )


async def dispatch_webhook_outbox_task(ctx: dict[str, Any]) -> dict[str, int]:
    """ARQ cron entrypoint: periodically recover due and lease-expired outbox rows."""
    pool = ctx.get("arq_pool") or ctx.get("redis")
    return await dispatch_due_webhook_outbox(pool)


async def reconcile_ledger_task(ctx: dict[str, Any], organization_id: str | None = None) -> dict[str, Any]:
    """Execute actual ledger balance reconciliation across accounts (uses DB session factory)."""
    from uuid import UUID

    from sqlalchemy import select

    from app.database.session import AsyncSessionLocal, apply_tenant_rls_context
    from app.modules.ledger.models import LedgerAccount
    from app.modules.ledger.service import LedgerService

    checked = 0
    mismatches: list[dict[str, str]] = []

    async with AsyncSessionLocal() as session:
        if organization_id:
            org_uuid = UUID(organization_id)
            await apply_tenant_rls_context(session, org_uuid)
            stmt = select(LedgerAccount).where(LedgerAccount.organization_id == org_uuid)
        else:
            stmt = select(LedgerAccount)

        accounts = list((await session.execute(stmt)).scalars().all())
        ledger_service = LedgerService(session)
        for acct in accounts:
            report = await ledger_service.reconcile_account(acct.organization_id, acct.id)
            checked += 1
            if not report.is_balanced:
                mismatches.append(
                    {
                        "organization_id": str(acct.organization_id),
                        "account_id": str(acct.id),
                        "account_code": acct.code,
                        "difference": str(report.difference),
                    }
                )

    if mismatches:
        await _record_dead_letter(
            ctx,
            "reconcile_ledger_task",
            {"checked": checked, "mismatches": mismatches},
            f"Detected {len(mismatches)} unreconciled ledger account(s).",
        )
    return {"status": "completed", "checked": checked, "mismatches": len(mismatches)}


try:
    from arq import cron as arq_cron

    _OUTBOX_CRON_JOBS = [arq_cron(dispatch_webhook_outbox_task, minute=None, run_at_startup=True)]
except ImportError:  # ARQ is an optional dependency in offline/unit-test sandboxes.
    _OUTBOX_CRON_JOBS = []


def _build_worker_redis_settings():
    """Load the configured Redis DSN for the ARQ CLI (which reads this class attribute)."""
    try:
        from arq.connections import RedisSettings

        from app.config.settings import get_settings

        return RedisSettings.from_dsn(get_settings().REDIS_URL)
    except Exception as exc:
        # Keep importable in minimal/offline test sandboxes; production must provide .env values.
        logger.warning("ARQ Redis settings could not be loaded (%s)", type(exc).__name__)
        return None


_WORKER_REDIS_SETTINGS = _build_worker_redis_settings()


class WorkerSettings:
    functions = [send_email_task, deliver_webhook_task, reconcile_ledger_task, dispatch_webhook_outbox_task]
    cron_jobs = _OUTBOX_CRON_JOBS
    redis_settings = _WORKER_REDIS_SETTINGS
    max_tries = 5
    job_timeout = 60

    @classmethod
    def load_redis_settings(cls):
        from arq.connections import RedisSettings

        from app.config.settings import get_settings

        settings = get_settings()
        return RedisSettings.from_dsn(settings.REDIS_URL)
