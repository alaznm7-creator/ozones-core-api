"""Lightweight ARQ job scheduling helpers with idempotent job IDs."""

from typing import Any


async def enqueue_email_task(
    arq_pool: Any | None,
    recipient: str,
    subject: str,
    body: str,
    idempotency_key: str,
) -> dict[str, str]:
    """Schedule send_email_task on ARQ pool using deterministic _job_id for deduplication."""
    if arq_pool is None:
        return {"status": "scheduler_unavailable", "job_id": f"email:{idempotency_key}"}
    job = await arq_pool.enqueue_job(
        "send_email_task",
        recipient,
        subject,
        body,
        idempotency_key=idempotency_key,
        _job_id=f"email:{idempotency_key}",
    )
    job_id = getattr(job, "job_id", f"email:{idempotency_key}")
    return {"status": "enqueued", "job_id": str(job_id)}


async def enqueue_webhook_delivery(
    arq_pool: Any | None,
    endpoint_url: str | None,
    signing_secret: str | None,
    event_id: str,
    payload_bytes: bytes | None,
    endpoint_id: str | None = None,
    *,
    delivery_id: str | None = None,
    organization_id: str | None = None,
    dispatch_token: str | None = None,
) -> dict[str, str]:
    """Schedule a webhook delivery. Durable outbox jobs carry IDs only, never secrets/payloads.

    A unique dispatch token gives every durable retry a fresh ARQ job ID. Reusing the original
    endpoint/event ID after a completed ARQ job can otherwise collide with a retained result key
    and silently prevent a later retry from being queued.
    """
    if delivery_id is not None and organization_id is not None:
        if not dispatch_token:
            raise ValueError("Durable webhook enqueue requires a unique dispatch token.")
        dedup_key = f"webhook-delivery:{delivery_id}:{dispatch_token}"
    else:
        dedup_key = f"webhook:{endpoint_id or 'default'}:{event_id}"
    if arq_pool is None:
        return {"status": "scheduler_unavailable", "job_id": dedup_key}

    if delivery_id is not None and organization_id is not None:
        job = await arq_pool.enqueue_job(
            "deliver_webhook_task",
            delivery_id,
            organization_id,
            _job_id=dedup_key,
        )
    else:
        # Backward-compatible path for callers without a persisted WebhookDelivery row.
        if endpoint_url is None or signing_secret is None or payload_bytes is None:
            raise ValueError("Legacy webhook enqueue requires endpoint URL, signing secret, and payload.")
        job = await arq_pool.enqueue_job(
            "deliver_webhook_task",
            endpoint_url,
            signing_secret,
            event_id,
            payload_bytes,
            _job_id=dedup_key,
        )
    job_id = getattr(job, "job_id", dedup_key)
    return {"status": "enqueued", "job_id": str(job_id)}
