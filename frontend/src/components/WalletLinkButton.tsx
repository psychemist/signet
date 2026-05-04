"use client";

import { useState } from "react";
import { ConnectButton } from "@rainbow-me/rainbowkit";
import { useAccount, useSignMessage } from "wagmi";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { useApi } from "@/hooks/useApi";

type NonceResponse = {
  nonce: string;
  message: string;
  expires_at: string;
};

type WalletPublic = {
  id: string;
  address: string;
  chain_id: number;
  verified_at: string | null;
  created_at: string;
};

export function WalletLinkButton() {
  const { address, chainId, isConnected } = useAccount();
  const { signMessageAsync } = useSignMessage();
  const api = useApi();
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);

  const verify = useMutation({
    mutationFn: async () => {
      if (!address || !chainId) {
        throw new Error("Connect a wallet first");
      }
      setError(null);

      const { data: nonce } = await api.post<NonceResponse>(
        "/v1/wallets/nonce",
        { address, chain_id: chainId },
      );

      const signature = await signMessageAsync({ message: nonce.message });

      const { data: wallet } = await api.post<WalletPublic>(
        "/v1/wallets/verify",
        {
          address,
          chain_id: chainId,
          message: nonce.message,
          signature,
        },
      );
      return wallet;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["wallets"] });
    },
    onError: (err) => {
      setError(err instanceof Error ? err.message : "Verification failed");
    },
  });

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center gap-3">
        <ConnectButton
          showBalance={false}
          accountStatus="address"
          chainStatus="icon"
        />
        {isConnected ? (
          <button
            type="button"
            onClick={() => verify.mutate()}
            disabled={verify.isPending}
            className="px-4 py-2 rounded-md bg-zinc-100 text-zinc-900 text-sm font-medium hover:bg-white disabled:opacity-50"
          >
            {verify.isPending ? "Verifying…" : "Verify ownership"}
          </button>
        ) : null}
      </div>
      {error ? <p className="text-sm text-red-400">{error}</p> : null}
      {verify.isSuccess ? (
        <p className="text-sm text-emerald-400">
          Wallet verified — on-chain history will sync next.
        </p>
      ) : null}
    </div>
  );
}
