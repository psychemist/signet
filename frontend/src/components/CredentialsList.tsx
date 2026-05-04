"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { useApi } from "@/hooks/useApi";
import { useHolderDid } from "@/hooks/useHolderDid";

type Credential = {
  id: string;
  issuer_did: string;
  holder_did: string;
  jwt: string;
  vc_payload: {
    credentialSubject?: {
      trustScore?: { score?: number; tier?: string; modelVersion?: string };
    };
  };
  issued_at: string;
  expires_at: string;
  revoked_at: string | null;
  is_expired: boolean;
  is_active: boolean;
};

type CredentialList = { items: Credential[] };

type IssuerInfo = {
  did: string;
  algorithm: string;
  credential_validity_days: number;
};

export function CredentialsList() {
  const api = useApi();
  const queryClient = useQueryClient();
  const { identity, hydrated } = useHolderDid();
  const [issueError, setIssueError] = useState<string | null>(null);

  const issuer = useQuery({
    queryKey: ["issuer-info"],
    queryFn: async () => {
      const { data } = await api.get<IssuerInfo>("/v1/credentials/issuer");
      return data;
    },
  });

  const list = useQuery({
    queryKey: ["credentials"],
    queryFn: async () => {
      const { data } = await api.get<CredentialList>("/v1/credentials");
      return data;
    },
  });

  const issue = useMutation({
    mutationFn: async (holderDid: string) => {
      const { data } = await api.post<Credential>("/v1/credentials/issue", {
        holder_did: holderDid,
      });
      return data;
    },
    onSuccess: () => {
      setIssueError(null);
      queryClient.invalidateQueries({ queryKey: ["credentials"] });
    },
    onError: (err: unknown) => {
      const msg =
        typeof err === "object" && err !== null && "message" in err
          ? String((err as { message: unknown }).message)
          : "Issuance failed";
      setIssueError(msg);
    },
  });

  const revoke = useMutation({
    mutationFn: async (credentialId: string) => {
      await api.post(`/v1/credentials/${credentialId}/revoke`);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["credentials"] });
    },
  });

  const downloadJwt = (credential: Credential) => {
    const blob = new Blob([credential.jwt], { type: "application/jwt" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `signet-credential-${credential.id}.jwt`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-6">
      <div className="border border-zinc-800 rounded-lg p-5 flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h3 className="font-medium">Issue a SignetTrustScore credential</h3>
          <p className="mt-1 text-sm text-zinc-500">
            Binds your latest trust score to your holder DID as a W3C
            Verifiable Credential (JWT-VC, EdDSA). Valid for{" "}
            {issuer.data?.credential_validity_days ?? 90} days.
          </p>
          {issuer.data ? (
            <p className="mt-2 text-xs text-zinc-500">
              Issuer:{" "}
              <code className="font-mono text-zinc-300">{issuer.data.did}</code>
            </p>
          ) : null}
          {issueError ? (
            <p className="mt-2 text-xs text-red-400">{issueError}</p>
          ) : null}
        </div>
        <button
          type="button"
          disabled={!hydrated || !identity || issue.isPending}
          onClick={() => identity && issue.mutate(identity.did)}
          className="text-sm px-4 py-2 rounded-md bg-zinc-100 text-zinc-900 font-medium hover:bg-white disabled:opacity-50 whitespace-nowrap"
        >
          {issue.isPending ? "Issuing…" : "Issue credential"}
        </button>
      </div>

      {list.isPending ? (
        <p className="text-sm text-zinc-500">Loading credentials…</p>
      ) : list.isError ? (
        <p className="text-sm text-red-400">
          Could not load credentials.{" "}
          {list.error instanceof Error ? list.error.message : ""}
        </p>
      ) : !list.data || list.data.items.length === 0 ? (
        <p className="text-sm text-zinc-500">
          No credentials yet — issue one above.
        </p>
      ) : (
        <ul className="divide-y divide-zinc-800 border border-zinc-800 rounded-lg">
          {list.data.items.map((c) => {
            const ts = c.vc_payload.credentialSubject?.trustScore;
            const expires = new Date(c.expires_at);
            const isRevoked = c.revoked_at !== null;
            const status = isRevoked
              ? { label: "revoked", color: "text-red-400" }
              : c.is_expired
                ? { label: "expired", color: "text-amber-400" }
                : { label: "active", color: "text-emerald-400" };
            return (
              <li
                key={c.id}
                className="flex items-start justify-between gap-4 px-4 py-3"
              >
                <div className="min-w-0">
                  <p className="font-medium">
                    Trust score{" "}
                    {ts?.score !== undefined ? ts.score.toFixed(1) : "—"}
                    {ts?.tier ? (
                      <span className="ml-2 text-xs text-zinc-400">
                        {ts.tier}
                      </span>
                    ) : null}
                    <span className={`ml-2 text-xs ${status.color}`}>
                      {status.label}
                    </span>
                  </p>
                  <p className="text-xs text-zinc-500 font-mono break-all">
                    {c.id}
                  </p>
                  <p className="text-xs text-zinc-500 mt-1">
                    Issued{" "}
                    {new Date(c.issued_at).toLocaleDateString(undefined, {
                      dateStyle: "medium",
                    })}{" "}
                    · expires{" "}
                    {expires.toLocaleDateString(undefined, {
                      dateStyle: "medium",
                    })}
                  </p>
                </div>
                <div className="flex flex-col gap-2 items-end">
                  <button
                    type="button"
                    onClick={() => downloadJwt(c)}
                    className="text-xs px-3 py-1.5 rounded-md bg-zinc-100 text-zinc-900 font-medium hover:bg-white"
                  >
                    Download JWT
                  </button>
                  {!isRevoked ? (
                    <button
                      type="button"
                      disabled={
                        revoke.isPending && revoke.variables === c.id
                      }
                      onClick={() => revoke.mutate(c.id)}
                      className="text-xs text-zinc-400 hover:text-red-400 disabled:opacity-50"
                    >
                      {revoke.isPending && revoke.variables === c.id
                        ? "Revoking…"
                        : "Revoke"}
                    </button>
                  ) : null}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
