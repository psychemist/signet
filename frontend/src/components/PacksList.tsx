"use client";

import { useMutation, useQuery } from "@tanstack/react-query";

import { useApi } from "@/hooks/useApi";

type PackStatus =
  | "draft"
  | "awaiting_payment"
  | "paid"
  | "generating"
  | "ready"
  | "failed";

type Pack = {
  id: string;
  visa_type: string;
  status: PackStatus;
  inputs: { target_country?: string; trip_start?: string; trip_end?: string };
  price_minor: number;
  currency: string;
  paid_at: string | null;
  pdf_size: number | null;
  last_error: string | null;
  created_at: string;
};

type PackList = { items: Pack[] };

const STATUS_COLOR: Record<PackStatus, string> = {
  draft: "text-zinc-500",
  awaiting_payment: "text-amber-400",
  paid: "text-blue-400",
  generating: "text-blue-400",
  ready: "text-emerald-400",
  failed: "text-red-400",
};

const VISA_LABEL: Record<string, string> = {
  uk_standard_visitor: "UK Standard Visitor",
  schengen_france: "Schengen — France",
  portugal_d8: "Portugal D8",
  uae_freelance: "UAE Freelance",
  canada_visitor: "Canada Visitor",
};

export function PacksList() {
  const api = useApi();

  const list = useQuery({
    queryKey: ["packs"],
    queryFn: async () => {
      const { data } = await api.get<PackList>("/v1/pack");
      return data;
    },
    refetchInterval: (query) => {
      const items = query.state.data?.items ?? [];
      const transitional = items.some(
        (p) => p.status === "paid" || p.status === "generating",
      );
      return transitional ? 3000 : false;
    },
  });

  const download = useMutation({
    mutationFn: async (packId: string) => {
      const response = await api.get<Blob>(`/v1/pack/${packId}/download`, {
        responseType: "blob",
      });
      const url = URL.createObjectURL(response.data);
      const a = document.createElement("a");
      a.href = url;
      a.download = `signet-pack-${packId}.pdf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    },
  });

  if (list.isPending) {
    return <p className="text-sm text-zinc-500">Loading packs…</p>;
  }
  if (list.isError) {
    return (
      <p className="text-sm text-red-400">
        Could not load packs.{" "}
        {list.error instanceof Error ? list.error.message : ""}
      </p>
    );
  }
  if (!list.data || list.data.items.length === 0) {
    return (
      <p className="text-sm text-zinc-500">
        No packs yet — purchase one above.
      </p>
    );
  }

  return (
    <ul className="divide-y divide-zinc-800 border border-zinc-800 rounded-lg">
      {list.data.items.map((p) => (
        <li
          key={p.id}
          className="flex items-center justify-between gap-4 px-4 py-3"
        >
          <div className="min-w-0">
            <p className="font-medium">
              {VISA_LABEL[p.visa_type] ?? p.visa_type}
              <span className={`ml-2 text-xs ${STATUS_COLOR[p.status]}`}>
                {p.status}
              </span>
            </p>
            <p className="text-xs text-zinc-500">
              {p.inputs.target_country ?? ""} ·{" "}
              {p.inputs.trip_start ?? ""} → {p.inputs.trip_end ?? ""} · NGN{" "}
              {(p.price_minor / 100).toLocaleString()}
            </p>
            {p.last_error ? (
              <p className="text-xs text-red-400">{p.last_error}</p>
            ) : null}
          </div>
          {p.status === "ready" ? (
            <button
              type="button"
              onClick={() => download.mutate(p.id)}
              disabled={download.isPending && download.variables === p.id}
              className="text-xs px-3 py-1.5 rounded-md bg-zinc-100 text-zinc-900 font-medium hover:bg-white disabled:opacity-50"
            >
              {download.isPending && download.variables === p.id
                ? "Downloading…"
                : "Download PDF"}
            </button>
          ) : null}
        </li>
      ))}
    </ul>
  );
}
