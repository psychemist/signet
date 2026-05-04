"use client";

/**
 * Browser-side Ed25519 holder DID generation + persistence.
 *
 * The holder's private key never leaves the browser. The public key, encoded
 * as a `did:key` per https://w3c-ccg.github.io/did-method-key/, is what the
 * backend binds the verifiable credential to.
 *
 * Storage: localStorage under `signet.holder.v1`. Regenerating the DID
 * effectively orphans previously issued credentials (verifier still sees them
 * as valid for the *old* holder), so we only regenerate on explicit user
 * action.
 */
import { ed25519 } from "@noble/curves/ed25519";
import { base58 } from "@scure/base";

const STORAGE_KEY = "signet.holder.v1";
// Multicodec varint for Ed25519 public key (registered code 0xed).
const ED25519_MULTICODEC = new Uint8Array([0xed, 0x01]);

export type HolderIdentity = {
  did: string;
  /** raw 32-byte Ed25519 secret seed, base64url-encoded for storage. */
  secretKeyB64u: string;
  /** ms since epoch when this identity was created. */
  createdAt: number;
};

function toBase64Url(bytes: Uint8Array): string {
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function fromBase64Url(s: string): Uint8Array {
  const pad = s.length % 4 === 0 ? "" : "=".repeat(4 - (s.length % 4));
  const b64 = s.replace(/-/g, "+").replace(/_/g, "/") + pad;
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function encodeDidKey(publicKey: Uint8Array): string {
  if (publicKey.length !== 32) {
    throw new Error(`Ed25519 public key must be 32 bytes, got ${publicKey.length}`);
  }
  const buf = new Uint8Array(ED25519_MULTICODEC.length + publicKey.length);
  buf.set(ED25519_MULTICODEC, 0);
  buf.set(publicKey, ED25519_MULTICODEC.length);
  return `did:key:z${base58.encode(buf)}`;
}

function isStoredIdentity(value: unknown): value is HolderIdentity {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.did === "string" &&
    typeof v.secretKeyB64u === "string" &&
    typeof v.createdAt === "number"
  );
}

export function loadHolderIdentity(): HolderIdentity | null {
  if (typeof window === "undefined") return null;
  const raw = window.localStorage.getItem(STORAGE_KEY);
  if (!raw) return null;
  try {
    const parsed: unknown = JSON.parse(raw);
    return isStoredIdentity(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

export function generateHolderIdentity(): HolderIdentity {
  if (typeof window === "undefined") {
    throw new Error("generateHolderIdentity must run in the browser");
  }
  const sk = ed25519.utils.randomPrivateKey();
  const pk = ed25519.getPublicKey(sk);
  const identity: HolderIdentity = {
    did: encodeDidKey(pk),
    secretKeyB64u: toBase64Url(sk),
    createdAt: Date.now(),
  };
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(identity));
  return identity;
}

export function getOrCreateHolderIdentity(): HolderIdentity {
  return loadHolderIdentity() ?? generateHolderIdentity();
}

export function clearHolderIdentity(): void {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(STORAGE_KEY);
}

/** Sign a payload with the stored holder key — used in Phase 4B for VPs. */
export function signWithHolderKey(
  identity: HolderIdentity,
  message: Uint8Array,
): Uint8Array {
  const sk = fromBase64Url(identity.secretKeyB64u);
  return ed25519.sign(message, sk);
}
