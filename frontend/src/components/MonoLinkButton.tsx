"use client";

import { useEffect, useState } from "react";
import { useUser } from "@clerk/nextjs";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import Connect, { type MonoAuthSuccess } from "@mono.co/connect.js";

import { useApi } from "@/hooks/useApi";

type MonoExchangeResponse = {
  id: string;
  source: "mono";
  status: "pending" | "active" | "revoked" | "error";
  external_account_id: string | null;
  metadata_json: Record<string, unknown> | null;
  last_synced_at: string | null;
  last_error: string | null;
  created_at: string;
};

export function MonoLinkButton() {
  const { user, isLoaded } = useUser();
  const api = useApi();
  const queryClient = useQueryClient();
  // We hold the Connect instance in state so the button's `disabled` flag
  // reflects readiness. Effect creates the instance once per user identity;
  // setState in the effect body is necessary because Connect can only be
  // constructed in the browser (touches `window`).
  const [connect, setConnect] = useState<InstanceType<typeof Connect> | null>(
    null,
  );

  const exchange = useMutation({
    mutationFn: async (code: string) => {
      const { data } = await api.post<MonoExchangeResponse>(
        "/v1/connections/mono/exchange",
        { code },
      );
      return data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["connections"] });
    },
  });

  useEffect(() => {
    if (!isLoaded || !user) return;
    const publicKey = process.env.NEXT_PUBLIC_MONO_PUBLIC_KEY;
    if (!publicKey) {
      console.warn("NEXT_PUBLIC_MONO_PUBLIC_KEY not set; Mono widget disabled");
      return;
    }

    const fullName =
      user.fullName ?? `${user.firstName ?? ""} ${user.lastName ?? ""}`.trim();
    const email = user.primaryEmailAddress?.emailAddress ?? "";

    const instance = new Connect({
      key: publicKey,
      scope: "auth",
      data: {
        customer: { name: fullName || email || "Signet user", email },
      },
      reference: crypto.randomUUID(),
      onSuccess: ({ code }: MonoAuthSuccess) => {
        exchange.mutate(code);
      },
    });
    instance.setup();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- creating an external (browser-only) resource and storing the handle is the React 19 idiomatic pattern; the alternative (`useSyncExternalStore`) is overkill for a one-off widget instance.
    setConnect(instance);

    return () => {
      instance.close();
    };
    // exchange is stable per render (TanStack Query); only rebuild on user identity change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isLoaded, user]);

  return (
    <div className="flex items-center gap-3">
      <button
        type="button"
        onClick={() => connect?.open()}
        disabled={connect === null || exchange.isPending}
        className="px-4 py-2 rounded-md bg-zinc-100 text-zinc-900 text-sm font-medium hover:bg-white disabled:opacity-50"
      >
        {exchange.isPending ? "Linking…" : "Connect Nigerian bank"}
      </button>
      {exchange.isError ? (
        <span className="text-sm text-red-400">
          {exchange.error instanceof Error
            ? exchange.error.message
            : "Failed to link account"}
        </span>
      ) : null}
      {exchange.isSuccess ? (
        <span className="text-sm text-emerald-400">
          Linked — pulling 6 months of transactions in the background.
        </span>
      ) : null}
    </div>
  );
}
