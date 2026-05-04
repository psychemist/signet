"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { AxiosError } from "axios";

import { useApi } from "@/hooks/useApi";

type SignalDetail = { score: number } & Record<string, unknown>;

type RedFlag = {
  code: string;
  message: string;
  severity: "low" | "medium" | "high";
};

type TrustScore = {
  id: string;
  score: number;
  tier: string;
  model_version: string;
  signals: Record<string, SignalDetail>;
  red_flags: RedFlag[];
  inputs_summary: Record<string, unknown>;
  fx_date: string | null;
  computed_at: string;
};

const SIGNAL_LABELS: Record<string, string> = {
  income_stability: "Income stability",
  income_level: "Income level",
  savings_buffer: "Savings buffer",
  transaction_pattern_health: "Pattern health",
  on_chain_credibility: "On-chain credibility",
  source_diversity: "Source diversity",
  identity_strength: "Identity strength",
};

const TIER_COLOR: Record<string, string> = {
  gold: "text-amber-300",
  silver: "text-zinc-200",
  bronze: "text-orange-400",
  unrated: "text-zinc-500",
};

const SEVERITY_COLOR: Record<RedFlag["severity"], string> = {
  low: "text-zinc-400",
  medium: "text-amber-400",
  high: "text-red-400",
};

export function TrustScoreCard() {
  const api = useApi();
  const queryClient = useQueryClient();

  const score = useQuery({
    queryKey: ["score"],
    queryFn: async () => {
      try {
        const { data } = await api.get<TrustScore>("/v1/score");
        return data;
      } catch (err) {
        const ax = err as AxiosError;
        if (ax.response?.status === 404) return null;
        throw err;
      }
    },
  });

  const compute = useMutation({
    mutationFn: async () => {
      const { data } = await api.post<TrustScore>("/v1/score/compute");
      return data;
    },
    onSuccess: (data) => {
      queryClient.setQueryData(["score"], data);
    },
  });

  const data = score.data;
  const tierColor = data ? (TIER_COLOR[data.tier] ?? "text-zinc-200") : "";

  return (
    <div className="border border-zinc-800 rounded-lg p-5">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 className="font-medium">Trust score</h2>
          <p className="mt-1 text-sm text-zinc-500">
            Computed from your linked sources. Recompute after each sync.
          </p>
        </div>
        <button
          type="button"
          onClick={() => compute.mutate()}
          disabled={compute.isPending}
          className="text-xs px-3 py-1.5 rounded-md border border-zinc-700 hover:bg-zinc-900 disabled:opacity-50"
        >
          {compute.isPending ? "Computing…" : data ? "Recompute" : "Compute"}
        </button>
      </div>

      {compute.isError ? (
        <p className="mt-3 text-sm text-red-400">
          {compute.error instanceof Error
            ? compute.error.message
            : "Failed to compute score."}
        </p>
      ) : null}

      {score.isPending ? (
        <p className="mt-4 text-sm text-zinc-500">Loading score…</p>
      ) : !data ? (
        <p className="mt-4 text-sm text-zinc-500">
          No score yet. Link sources, sync them, then click Compute.
        </p>
      ) : (
        <>
          <div className="mt-6 flex items-end gap-4">
            <div className="text-5xl font-semibold tabular-nums">
              {data.score.toFixed(0)}
            </div>
            <div className="pb-1">
              <div className={`text-sm font-medium uppercase ${tierColor}`}>
                {data.tier}
              </div>
              <div className="text-xs text-zinc-500">
                model {data.model_version} · computed{" "}
                {new Date(data.computed_at).toLocaleString()}
              </div>
            </div>
          </div>

          <div className="mt-6 grid gap-2 sm:grid-cols-2">
            {Object.entries(data.signals).map(([name, detail]) => (
              <div
                key={name}
                className="border border-zinc-800 rounded-md p-3"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs text-zinc-400">
                    {SIGNAL_LABELS[name] ?? name}
                  </span>
                  <span className="text-sm font-medium tabular-nums">
                    {detail.score.toFixed(0)}
                  </span>
                </div>
                <div className="mt-1 h-1 rounded bg-zinc-800 overflow-hidden">
                  <div
                    className="h-full bg-zinc-200"
                    style={{ width: `${Math.max(0, Math.min(100, detail.score))}%` }}
                  />
                </div>
              </div>
            ))}
          </div>

          {data.red_flags.length > 0 ? (
            <div className="mt-6">
              <h3 className="text-sm font-medium">Red flags</h3>
              <ul className="mt-2 space-y-1">
                {data.red_flags.map((f) => (
                  <li key={f.code} className="text-xs">
                    <span className={SEVERITY_COLOR[f.severity]}>
                      [{f.severity}]
                    </span>{" "}
                    <span className="text-zinc-400">{f.message}</span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}
