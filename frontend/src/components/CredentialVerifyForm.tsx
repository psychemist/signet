"use client";

import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { publicApi } from "@/lib/api";

type VerifyResponse = {
  valid: boolean;
  reason: string | null;
  issuer: string | null;
  holder: string | null;
  expires_at: string | null;
  revoked: boolean;
  payload: Record<string, unknown> | null;
};

export function CredentialVerifyForm() {
  const [token, setToken] = useState("");

  const verify = useMutation({
    mutationFn: async (jwt: string) => {
      const { data } = await publicApi.post<VerifyResponse>(
        "/v1/credentials/verify",
        { jwt },
      );
      return data;
    },
  });

  return (
    <div className="border border-zinc-800 rounded-lg p-5">
      <h3 className="font-medium">Verify a credential</h3>
      <p className="mt-1 text-sm text-zinc-500">
        Paste any SignetTrustScore JWT-VC. Verification is public (no auth) —
        anyone can run this check.
      </p>
      <textarea
        value={token}
        onChange={(e) => setToken(e.target.value)}
        rows={5}
        spellCheck={false}
        placeholder="eyJhbGciOiJFZERTQSIsInR5cCI6IkpXVCIsImtpZCI6ImRpZDprZXk6ej..."
        className="mt-3 w-full bg-zinc-900 border border-zinc-800 rounded px-3 py-2 text-xs font-mono"
      />
      <button
        type="button"
        disabled={!token.trim() || verify.isPending}
        onClick={() => verify.mutate(token.trim())}
        className="mt-3 text-sm px-4 py-2 rounded-md bg-zinc-100 text-zinc-900 font-medium hover:bg-white disabled:opacity-50"
      >
        {verify.isPending ? "Verifying…" : "Verify"}
      </button>

      {verify.data ? (
        <div className="mt-4 text-sm">
          <p
            className={
              verify.data.valid ? "text-emerald-400" : "text-red-400"
            }
          >
            {verify.data.valid
              ? "Valid"
              : `Invalid — ${verify.data.reason ?? "unknown reason"}`}
          </p>
          {verify.data.issuer ? (
            <p className="mt-2 text-xs text-zinc-400">
              Issuer:{" "}
              <code className="font-mono text-zinc-300 break-all">
                {verify.data.issuer}
              </code>
            </p>
          ) : null}
          {verify.data.holder ? (
            <p className="mt-1 text-xs text-zinc-400">
              Holder:{" "}
              <code className="font-mono text-zinc-300 break-all">
                {verify.data.holder}
              </code>
            </p>
          ) : null}
          {verify.data.expires_at ? (
            <p className="mt-1 text-xs text-zinc-400">
              Expires{" "}
              {new Date(verify.data.expires_at).toLocaleString(undefined, {
                dateStyle: "medium",
                timeStyle: "short",
              })}
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
