"""Mono.co webhook handler.

Mono signs webhooks via a plain shared secret in the `mono-webhook-secret`
header — there is no HMAC. We use `hmac.compare_digest` to mitigate timing
attacks on the equality check, and apply application-level idempotency.
"""
from __future__ import annotations

import hmac
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.models import (
    ConnectionSource,
    ConnectionStatus,
    DataConnection,
)
from app.services import packs as packs_svc
from app.services import paystack as paystack_svc

router = APIRouter(prefix="/webhooks", tags=["webhooks"])
log = logging.getLogger(__name__)


def _verify_secret(provided: str | None) -> None:
    expected = settings.mono_webhook_secret.get_secret_value()
    if not expected:
        # Refuse to accept unsigned webhooks rather than fail-open.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Webhook receiver not configured",
        )
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook secret",
        )


def _account_id_from_payload(payload: dict[str, Any]) -> str | None:
    """Mono webhooks place the account in different keys depending on event."""
    data = payload.get("data")
    if isinstance(data, dict):
        candidate = data.get("id") or data.get("account_id") or data.get("account")
        if isinstance(candidate, dict):
            inner = candidate.get("_id") or candidate.get("id")
            if isinstance(inner, str):
                return inner
        if isinstance(candidate, str):
            return candidate
    return None


@router.post("/mono", status_code=status.HTTP_200_OK)
async def mono_webhook(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    mono_webhook_secret: Annotated[str | None, Header(alias="mono-webhook-secret")] = None,
) -> dict[str, str]:
    _verify_secret(mono_webhook_secret)

    try:
        payload: dict[str, Any] = await request.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid JSON body",
        ) from exc

    event = payload.get("event")
    if not isinstance(event, str):
        log.warning("mono webhook with no event field: %r", payload)
        return {"status": "ignored"}

    account_id = _account_id_from_payload(payload)
    if not account_id:
        log.info("mono webhook %s without resolvable account_id; skipping", event)
        return {"status": "ignored"}

    stmt = select(DataConnection).where(
        DataConnection.source == ConnectionSource.MONO,
        DataConnection.external_account_id == account_id,
    )
    result = await db.execute(stmt)
    connection = result.scalar_one_or_none()
    if connection is None:
        log.info("mono webhook %s for unknown account_id=%s", event, account_id)
        return {"status": "ignored"}

    # Event-specific handling. Mono events:
    #   - mono.events.account_connected
    #   - mono.events.account_updated
    #   - mono.events.account_income
    #   - mono.events.statement_data_available
    #   - mono.events.reauthorisation_required
    if event == "mono.events.reauthorisation_required":
        connection.status = ConnectionStatus.ERROR
        connection.last_error = "Reauthorisation required"
    elif event == "mono.events.account_income":
        # Stash the income payload alongside metadata for later scoring use.
        existing = connection.metadata_json or {}
        existing["income"] = payload.get("data")
        connection.metadata_json = existing
    elif event in {
        "mono.events.account_connected",
        "mono.events.account_updated",
    }:
        connection.status = ConnectionStatus.ACTIVE
        connection.last_error = None

    await db.commit()
    return {"status": "ok"}


@router.post("/paystack", status_code=status.HTTP_200_OK)
async def paystack_webhook(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    x_paystack_signature: Annotated[
        str | None, Header(alias="x-paystack-signature")
    ] = None,
) -> dict[str, str]:
    """Paystack webhook receiver.

    Verifies the HMAC-SHA512 signature against the raw body, then dispatches
    on `event`. We always return 200 after signature verification — Paystack
    retries on non-2xx, and we want to avoid retry storms on application
    errors (those are logged for manual reconciliation).
    """
    raw = await request.body()
    if not paystack_svc.verify_webhook_signature(
        raw_body=raw, signature_header=x_paystack_signature
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Paystack signature",
        )

    try:
        payload: dict[str, Any] = await request.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON body"
        ) from exc

    event = payload.get("event")
    data = payload.get("data") or {}
    if not isinstance(event, str) or not isinstance(data, dict):
        return {"status": "ignored"}

    if event != "charge.success":
        log.info("paystack webhook event=%s ignored", event)
        return {"status": "ignored"}

    reference = data.get("reference")
    if not isinstance(reference, str):
        log.warning("paystack charge.success without reference: %r", data)
        return {"status": "ignored"}

    try:
        await packs_svc.finalize_paid(
            db, paystack_reference=reference, paystack_event_data=data
        )
    except packs_svc.PackError:
        log.exception("paystack finalize failed reference=%s", reference)
    return {"status": "ok"}
