"use client";

import { useState } from "react";

import { useHolderDid } from "@/hooks/useHolderDid";

export function HolderDidCard() {
  const { identity, hydrated, regenerate, ensure } = useHolderDid();
  const [copied, setCopied] = useState(false);

  if (!hydrated) {
    return (
      <div className="border border-zinc-800 rounded-lg p-5">
        <p className="text-sm text-zinc-500">Loading holder identity…</p>
      </div>
    );
  }

  if (!identity) {
    return (
      <div className="border border-zinc-800 rounded-lg p-5">
        <h3 className="font-medium">Holder DID</h3>
        <p className="mt-1 text-sm text-zinc-500">
          Generates an Ed25519 keypair locally in your browser. The private
          key never leaves this device — it&rsquo;s how Signet binds
          credentials to you.
        </p>
        <button
          type="button"
          onClick={ensure}
          className="mt-4 text-sm px-4 py-2 rounded-md bg-zinc-100 text-zinc-900 font-medium hover:bg-white"
        >
          Generate holder DID
        </button>
      </div>
    );
  }

  const onCopy = async () => {
    await navigator.clipboard.writeText(identity.did);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  const onRegenerate = () => {
    const ok = window.confirm(
      "Regenerating creates a new holder DID. Any credentials issued to your current DID will no longer bind to you. Continue?",
    );
    if (ok) regenerate();
  };

  return (
    <div className="border border-zinc-800 rounded-lg p-5">
      <h3 className="font-medium">Your holder DID</h3>
      <p className="mt-1 text-sm text-zinc-500">
        Generated locally in your browser. The private key never leaves this
        device. Credentials issued by Signet bind to this DID.
      </p>
      <div className="mt-3 flex items-center gap-2">
        <code className="flex-1 min-w-0 text-xs bg-zinc-900 border border-zinc-800 rounded px-3 py-2 font-mono break-all">
          {identity.did}
        </code>
        <button
          type="button"
          onClick={onCopy}
          className="text-xs px-3 py-2 rounded-md bg-zinc-800 hover:bg-zinc-700"
        >
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <div className="mt-3 flex items-center justify-between text-xs text-zinc-500">
        <span>
          Created{" "}
          {new Date(identity.createdAt).toLocaleString(undefined, {
            dateStyle: "medium",
            timeStyle: "short",
          })}
        </span>
        <button
          type="button"
          onClick={onRegenerate}
          className="text-zinc-400 hover:text-red-400"
        >
          Regenerate
        </button>
      </div>
    </div>
  );
}
