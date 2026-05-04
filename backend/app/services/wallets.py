"""SIWE (EIP-4361) wallet ownership flow.

Client connects a wallet, requests a nonce, signs the EIP-4361 message,
and submits the signature. The server verifies (a) the signature is valid
for the address, (b) the message embeds the unused nonce we issued, and
(c) the message has not expired. Only then do we mark the WalletAddress
as `verified_at` and trust the address as belonging to this user.
"""
from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse
from uuid import UUID

from eth_utils.address import to_checksum_address
from siwe import SiweMessage, VerificationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import (
    ConnectionSource,
    ConnectionStatus,
    DataConnection,
    User,
    WalletAddress,
    WalletNonce,
)

NONCE_TTL_MINUTES = 15
NONCE_BYTES = 16  # 128 bits → 32 hex chars (siwe spec requires ≥8 alphanumeric)
SIWE_STATEMENT = "Sign in to Signet Trust to prove ownership of this wallet."


class WalletVerificationError(Exception):
    """Raised when SIWE verification fails for any reason."""


def _frontend_domain() -> str:
    """SIWE `domain` is the URL authority (host[:port], no scheme)."""
    parsed = urlparse(settings.frontend_origin)
    if not parsed.netloc:
        raise WalletVerificationError(
            f"FRONTEND_ORIGIN is not a valid URL: {settings.frontend_origin!r}"
        )
    return parsed.netloc


def _normalize_address(address: str) -> str:
    """Lowercase EVM address — DB unique key is lowercase."""
    return address.lower()


def _generate_nonce() -> str:
    """Hex token — alphanumeric by construction, fixed length, EIP-4361 safe."""
    return secrets.token_hex(NONCE_BYTES)


async def create_nonce(
    db: AsyncSession,
    *,
    user: User,
    address: str,
    chain_id: int,
) -> WalletNonce:
    """Issue a fresh SIWE nonce + message for the user to sign."""
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=NONCE_TTL_MINUTES)
    nonce_value = _generate_nonce()

    domain = _frontend_domain()

    siwe = SiweMessage(
        domain=domain,
        address=to_checksum_address(address),
        statement=SIWE_STATEMENT,
        uri=settings.frontend_origin,
        version="1",
        chain_id=chain_id,
        nonce=nonce_value,
        issued_at=now.isoformat(),
        expiration_time=expires_at.isoformat(),
    )
    message = siwe.prepare_message()

    row = WalletNonce(
        user_id=user.id,
        address=_normalize_address(address),
        chain_id=chain_id,
        nonce=nonce_value,
        message=message,
        expires_at=expires_at,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def verify_and_link(
    db: AsyncSession,
    *,
    user: User,
    address: str,
    chain_id: int,
    message: str,
    signature: str,
) -> WalletAddress:
    """Verify the SIWE signature; on success, persist verified WalletAddress.

    Raises WalletVerificationError on any failure (bad parse, bad signature,
    expired/used nonce, address mismatch, chain mismatch, domain mismatch).
    """
    try:
        parsed = SiweMessage.from_message(message)
    except Exception as exc:
        raise WalletVerificationError("Could not parse SIWE message") from exc

    expected_domain = _frontend_domain()
    if parsed.domain != expected_domain:
        raise WalletVerificationError(
            f"Domain mismatch: expected {expected_domain!r}, got {parsed.domain!r}"
        )
    if parsed.chain_id != chain_id:
        raise WalletVerificationError(
            f"Chain ID mismatch: expected {chain_id}, got {parsed.chain_id}"
        )
    if _normalize_address(parsed.address) != _normalize_address(address):
        raise WalletVerificationError("Address in message does not match request")

    nonce_stmt = select(WalletNonce).where(
        WalletNonce.nonce == parsed.nonce,
        WalletNonce.user_id == user.id,
    )
    nonce_row = (await db.execute(nonce_stmt)).scalar_one_or_none()
    if nonce_row is None:
        raise WalletVerificationError("Unknown nonce")
    if nonce_row.used_at is not None:
        raise WalletVerificationError("Nonce already used")

    now = datetime.now(UTC)
    if nonce_row.expires_at < now:
        raise WalletVerificationError("Nonce expired")
    if _normalize_address(nonce_row.address) != _normalize_address(address):
        raise WalletVerificationError("Nonce was issued for a different address")
    if nonce_row.chain_id != chain_id:
        raise WalletVerificationError("Nonce was issued for a different chain")

    try:
        parsed.verify(signature, domain=expected_domain, nonce=parsed.nonce)
    except VerificationError as exc:
        raise WalletVerificationError(f"SIWE signature invalid: {exc}") from exc

    nonce_row.used_at = now

    address_lower = _normalize_address(address)
    wallet_stmt = select(WalletAddress).where(
        WalletAddress.user_id == user.id,
        WalletAddress.address == address_lower,
        WalletAddress.chain_id == chain_id,
    )
    wallet = (await db.execute(wallet_stmt)).scalar_one_or_none()
    if wallet is None:
        wallet = WalletAddress(
            user_id=user.id,
            address=address_lower,
            chain_id=chain_id,
            verified_at=now,
        )
        db.add(wallet)
    else:
        wallet.verified_at = now

    # Mirror as a DataConnection so the unified sync/list APIs see this
    # wallet alongside Mono / exchange connections. One connection per
    # (user, address) — chain id stored in metadata so a single connection
    # can later cover the same address across multiple chains.
    conn_stmt = select(DataConnection).where(
        DataConnection.user_id == user.id,
        DataConnection.source == ConnectionSource.WALLET_ONCHAIN,
        DataConnection.external_account_id == address_lower,
    )
    conn = (await db.execute(conn_stmt)).scalar_one_or_none()
    if conn is None:
        conn = DataConnection(
            user_id=user.id,
            source=ConnectionSource.WALLET_ONCHAIN,
            status=ConnectionStatus.ACTIVE,
            external_account_id=address_lower,
            metadata_json={"chain_ids": [chain_id]},
        )
        db.add(conn)
    else:
        conn.status = ConnectionStatus.ACTIVE
        conn.last_error = None
        existing_meta = conn.metadata_json or {}
        chain_ids_raw = existing_meta.get("chain_ids", [])
        if isinstance(chain_ids_raw, list):
            existing_chains = {c for c in chain_ids_raw if isinstance(c, int)}
        else:
            existing_chains = set()
        existing_chains.add(chain_id)
        conn.metadata_json = {**existing_meta, "chain_ids": sorted(existing_chains)}

    await db.commit()
    await db.refresh(wallet)
    return wallet


async def list_verified_wallets(
    db: AsyncSession, *, user_id: UUID
) -> list[WalletAddress]:
    stmt = (
        select(WalletAddress)
        .where(WalletAddress.user_id == user_id)
        .order_by(WalletAddress.created_at.desc())
    )
    return list((await db.execute(stmt)).scalars().all())
