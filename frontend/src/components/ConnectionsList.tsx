"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useApi } from "@/hooks/useApi";

type ConnectionSource =
  | "mono"
  | "wallet_onchain"
  | "binance"
  | "coinbase"
  | "luno";

type ConnectionPublic = {
  id: string;
  source: ConnectionSource;
  status: "pending" | "active" | "revoked" | "error";
  external_account_id: string | null;
  metadata_json: Record<string, unknown> | null;
  last_synced_at: string | null;
  last_error: string | null;
  created_at: string;
};

type ConnectionList = { items: ConnectionPublic[] };

type SyncResult = {
  connection_id: string;
  transactions_pulled: number;
  snapshot_id: string;
};

const CHAIN_NAMES: Record<number, string> = {
  1: "Ethereum",
  10: "Optimism",
  56: "BNB Chain",
  137: "Polygon",
  8453: "Base",
  42161: "Arbitrum",
};

const SOURCE_LABEL: Record<ConnectionSource, string> = {
  mono: "Mono",
  wallet_onchain: "Wallet",
  binance: "Binance",
  coinbase: "Coinbase",
  luno: "Luno",
};

function describePrimary(c: ConnectionPublic): string {
  const meta = c.metadata_json ?? {};
  if (c.source === "wallet_onchain" && c.external_account_id) {
    const addr = c.external_account_id;
    return `${addr.slice(0, 6)}…${addr.slice(-4)}`;
  }
  if (c.source === "mono" && typeof meta["full_name"] === "string") {
    return meta["full_name"] as string;
  }
  return c.external_account_id ?? "—";
}

function describeSecondary(c: ConnectionPublic): string {
  const meta = c.metadata_json ?? {};
  const parts: string[] = [];
  if (c.source === "wallet_onchain") {
    const chainIdsRaw = meta["chain_ids"];
    if (Array.isArray(chainIdsRaw)) {
      const chainNames = chainIdsRaw
        .filter((x): x is number => typeof x === "number")
        .map((id) => CHAIN_NAMES[id] ?? `Chain ${id}`)
        .join(", ");
      if (chainNames) parts.push(chainNames);
    }
  }
  if (c.last_synced_at) {
    parts.push(`synced ${new Date(c.last_synced_at).toLocaleString()}`);
  }
  return parts.join(" · ");
}

export function ConnectionsList() {
  const api = useApi();
  const queryClient = useQueryClient();

  const list = useQuery({
    queryKey: ["connections"],
    queryFn: async () => {
      const { data } = await api.get<ConnectionList>("/v1/connections");
      return data;
    },
  });

  const sync = useMutation({
    mutationFn: async (connectionId: string) => {
      const { data } = await api.post<SyncResult>(
        `/v1/connections/${connectionId}/sync`,
      );
      return data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["connections"] });
    },
  });

  if (list.isPending) {
    return <p className="text-sm text-zinc-500">Loading connections…</p>;
  }
  if (list.isError) {
    return (
      <p className="text-sm text-red-400">
        Could not load connections.{" "}
        {list.error instanceof Error ? list.error.message : ""}
      </p>
    );
  }
  if (!list.data || list.data.items.length === 0) {
    return (
      <p className="text-sm text-zinc-500">
        No connections yet — link a bank or wallet above.
      </p>
    );
  }

  return (
    <ul className="divide-y divide-zinc-800 border border-zinc-800 rounded-lg">
      {list.data.items.map((c) => {
        const secondary = describeSecondary(c);
        return (
          <li
            key={c.id}
            className="flex items-center justify-between gap-4 px-4 py-3"
          >
            <div className="min-w-0">
              <p className="font-medium">
                {SOURCE_LABEL[c.source]}{" "}
                <span
                  className={
                    c.status === "active"
                      ? "ml-2 text-xs text-emerald-400"
                      : c.status === "error"
                        ? "ml-2 text-xs text-red-400"
                        : "ml-2 text-xs text-zinc-500"
                  }
                >
                  {c.status}
                </span>
              </p>
              <p
                className={
                  c.source === "wallet_onchain"
                    ? "text-xs font-mono text-zinc-400 truncate"
                    : "text-xs text-zinc-500 truncate"
                }
              >
                {describePrimary(c)}
              </p>
              {secondary ? (
                <p className="text-xs text-zinc-500">{secondary}</p>
              ) : null}
              {c.last_error ? (
                <p className="text-xs text-red-400">{c.last_error}</p>
              ) : null}
            </div>
            <button
              type="button"
              onClick={() => sync.mutate(c.id)}
              disabled={sync.isPending && sync.variables === c.id}
              className="text-xs px-3 py-1.5 rounded-md border border-zinc-700 hover:bg-zinc-900 disabled:opacity-50"
            >
              {sync.isPending && sync.variables === c.id ? "Syncing…" : "Sync"}
            </button>
          </li>
        );
      })}
    </ul>
  );
}
