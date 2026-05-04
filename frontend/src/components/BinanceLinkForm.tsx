"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { useApi } from "@/hooks/useApi";

type ConnectionPublic = {
  id: string;
  source: "binance";
  status: "active" | "pending" | "error" | "revoked";
  external_account_id: string | null;
};

export function BinanceLinkForm() {
  const api = useApi();
  const queryClient = useQueryClient();
  const [apiKey, setApiKey] = useState("");
  const [secret, setSecret] = useState("");
  const [showHelp, setShowHelp] = useState(false);

  const link = useMutation({
    mutationFn: async () => {
      const { data } = await api.post<ConnectionPublic>(
        "/v1/connections/binance",
        { api_key: apiKey, secret },
      );
      return data;
    },
    onSuccess: () => {
      setApiKey("");
      setSecret("");
      void queryClient.invalidateQueries({ queryKey: ["connections"] });
    },
  });

  const errorMessage =
    link.error instanceof Error ? link.error.message : null;

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        link.mutate();
      }}
      className="flex flex-col gap-3"
    >
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <input
          type="text"
          placeholder="API key"
          value={apiKey}
          onChange={(e) => setApiKey(e.target.value)}
          autoComplete="off"
          spellCheck={false}
          className="px-3 py-2 rounded-md border border-zinc-800 bg-zinc-950 font-mono text-sm placeholder:text-zinc-600"
        />
        <input
          type="password"
          placeholder="API secret"
          value={secret}
          onChange={(e) => setSecret(e.target.value)}
          autoComplete="off"
          spellCheck={false}
          className="px-3 py-2 rounded-md border border-zinc-800 bg-zinc-950 font-mono text-sm placeholder:text-zinc-600"
        />
      </div>
      <div className="flex items-center gap-3">
        <button
          type="submit"
          disabled={!apiKey || !secret || link.isPending}
          className="px-4 py-2 rounded-md bg-zinc-100 text-zinc-900 text-sm font-medium hover:bg-white disabled:opacity-50"
        >
          {link.isPending ? "Verifying…" : "Link Binance"}
        </button>
        <button
          type="button"
          onClick={() => setShowHelp((v) => !v)}
          className="text-xs text-zinc-500 hover:text-zinc-300"
        >
          {showHelp ? "Hide" : "How to create a read-only key"}
        </button>
      </div>
      {showHelp ? (
        <div className="text-xs text-zinc-400 leading-relaxed border border-zinc-800 rounded-md p-3">
          <ol className="list-decimal list-inside space-y-1">
            <li>
              Visit{" "}
              <span className="font-mono">
                binance.com/en/my/settings/api-management
              </span>{" "}
              (a VPN may be needed from Nigerian ISPs).
            </li>
            <li>Create a new API key labelled <span className="font-mono">signet-readonly</span>.</li>
            <li>
              Enable <strong>only</strong> &ldquo;Enable Reading&rdquo;. Leave
              spot/futures/withdrawals disabled.
            </li>
            <li>
              Copy the <span className="font-mono">API Key</span> and{" "}
              <span className="font-mono">Secret</span> here. The secret is
              encrypted at rest before storage.
            </li>
          </ol>
        </div>
      ) : null}
      {errorMessage ? (
        <p className="text-sm text-red-400">{errorMessage}</p>
      ) : null}
      {link.isSuccess ? (
        <p className="text-sm text-emerald-400">
          Binance linked — sync to pull Pay, Convert, deposits, and
          withdrawals.
        </p>
      ) : null}
    </form>
  );
}
