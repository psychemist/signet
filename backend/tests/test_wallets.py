"""SIWE round-trip tests using a generated eth_account keypair.

These exercise the pure parts of `app.services.wallets` plus
`siwe.SiweMessage.verify`, with no network and no DB.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from eth_account import Account
from eth_account.messages import encode_defunct
from siwe import SiweMessage, VerificationError


def _build_message(
    *,
    domain: str,
    address: str,
    chain_id: int,
    nonce: str,
    issued_at: datetime,
    expiration: datetime,
) -> str:
    msg = SiweMessage(
        domain=domain,
        address=address,
        statement="Sign in to Signet Trust to prove ownership of this wallet.",
        uri=f"https://{domain}",
        version="1",
        chain_id=chain_id,
        nonce=nonce,
        issued_at=issued_at.isoformat(),
        expiration_time=expiration.isoformat(),
    )
    return msg.prepare_message()


def test_siwe_round_trip_valid_signature() -> None:
    acct = Account.create()
    domain = "localhost:3000"
    nonce = "abc123def456"
    now = datetime.now(UTC)
    expires = now + timedelta(minutes=15)

    message = _build_message(
        domain=domain,
        address=acct.address,
        chain_id=1,
        nonce=nonce,
        issued_at=now,
        expiration=expires,
    )

    signed = acct.sign_message(encode_defunct(text=message))
    signature_hex = signed.signature.hex()
    if not signature_hex.startswith("0x"):
        signature_hex = "0x" + signature_hex

    parsed = SiweMessage.from_message(message)
    parsed.verify(signature_hex, domain=domain, nonce=nonce)


def test_siwe_rejects_wrong_signer() -> None:
    issuer = Account.create()
    attacker = Account.create()
    domain = "localhost:3000"
    nonce = "abc123def456"
    now = datetime.now(UTC)

    message = _build_message(
        domain=domain,
        address=issuer.address,
        chain_id=1,
        nonce=nonce,
        issued_at=now,
        expiration=now + timedelta(minutes=15),
    )

    # Attacker signs the same message with a different key.
    forged = attacker.sign_message(encode_defunct(text=message))
    forged_hex = forged.signature.hex()
    if not forged_hex.startswith("0x"):
        forged_hex = "0x" + forged_hex

    parsed = SiweMessage.from_message(message)
    with pytest.raises(VerificationError):
        parsed.verify(forged_hex, domain=domain, nonce=nonce)


def test_siwe_rejects_wrong_nonce() -> None:
    acct = Account.create()
    domain = "localhost:3000"
    now = datetime.now(UTC)

    message = _build_message(
        domain=domain,
        address=acct.address,
        chain_id=1,
        nonce="realnoncev1",
        issued_at=now,
        expiration=now + timedelta(minutes=15),
    )
    signed = acct.sign_message(encode_defunct(text=message))
    sig = signed.signature.hex()
    if not sig.startswith("0x"):
        sig = "0x" + sig

    parsed = SiweMessage.from_message(message)
    with pytest.raises(VerificationError):
        parsed.verify(sig, domain=domain, nonce="differentn1")


def test_siwe_rejects_wrong_domain() -> None:
    acct = Account.create()
    now = datetime.now(UTC)
    nonce_value = "abcdefgh1234"
    message = _build_message(
        domain="localhost:3000",
        address=acct.address,
        chain_id=1,
        nonce=nonce_value,
        issued_at=now,
        expiration=now + timedelta(minutes=15),
    )
    signed = acct.sign_message(encode_defunct(text=message))
    sig = signed.signature.hex()
    if not sig.startswith("0x"):
        sig = "0x" + sig

    parsed = SiweMessage.from_message(message)
    with pytest.raises(VerificationError):
        parsed.verify(sig, domain="evil.example.com", nonce=nonce_value)
