import { auth } from "@clerk/nextjs/server";
import { redirect } from "next/navigation";

import { BinanceLinkForm } from "@/components/BinanceLinkForm";
import { ConnectionsList } from "@/components/ConnectionsList";
import { MonoLinkButton } from "@/components/MonoLinkButton";
import { TrustScoreCard } from "@/components/TrustScoreCard";
import { WalletLinkButton } from "@/components/WalletLinkButton";

export default async function DashboardPage() {
  const { userId } = await auth();
  if (!userId) redirect("/");

  return (
    <main className="min-h-screen px-6 py-10 max-w-5xl mx-auto">
      <h1 className="text-2xl font-semibold tracking-tight">Dashboard</h1>
      <p className="mt-2 text-zinc-400">
        Connect your data sources to begin building your trust profile.
      </p>

      <section className="mt-10 grid gap-4 sm:grid-cols-2">
        <div className="border border-zinc-800 rounded-lg p-5">
          <h2 className="font-medium">Bank accounts</h2>
          <p className="mt-1 text-sm text-zinc-500">
            6 months of Nigerian bank history via Mono.
          </p>
          <div className="mt-4">
            <MonoLinkButton />
          </div>
        </div>

        <div className="border border-zinc-800 rounded-lg p-5">
          <h2 className="font-medium">Crypto wallets</h2>
          <p className="mt-1 text-sm text-zinc-500">
            Sign a one-time message to prove ownership. We pull on-chain
            history across Ethereum, Polygon, Arbitrum, Optimism, Base.
          </p>
          <div className="mt-4">
            <WalletLinkButton />
          </div>
        </div>
      </section>

      <section className="mt-10">
        <h2 className="font-medium mb-4">Exchanges</h2>
        <div className="border border-zinc-800 rounded-lg p-5">
          <h3 className="font-medium">Binance</h3>
          <p className="mt-1 text-sm text-zinc-500">
            Pulls Pay, Convert, deposit, and withdrawal history. Use a
            read-only API key — never paste a key with trading or withdrawal
            permissions.
          </p>
          <div className="mt-4">
            <BinanceLinkForm />
          </div>
        </div>
      </section>

      <section className="mt-10">
        <h2 className="font-medium mb-4">Linked sources</h2>
        <ConnectionsList />
      </section>

      <section className="mt-10">
        <TrustScoreCard />
      </section>

      <section className="mt-10 border border-zinc-800 rounded-lg p-5 flex items-center justify-between">
        <div>
          <h2 className="font-medium">Generate a visa pack</h2>
          <p className="mt-1 text-sm text-zinc-500">
            Embassy-formatted PDF with a Claude-written narrative grounded in
            your real transactions.
          </p>
        </div>
        <a
          href="/pack"
          className="text-sm px-4 py-2 rounded-md bg-zinc-100 text-zinc-900 font-medium hover:bg-white"
        >
          Open packs →
        </a>
      </section>

      <section className="mt-6 border border-zinc-800 rounded-lg p-5 flex items-center justify-between">
        <div>
          <h2 className="font-medium">Issue a verifiable credential</h2>
          <p className="mt-1 text-sm text-zinc-500">
            Portable W3C VC of your trust score, signed with EdDSA. Share the
            JWT — verifiers check it offline, no Signet round-trip needed.
          </p>
        </div>
        <a
          href="/credentials"
          className="text-sm px-4 py-2 rounded-md bg-zinc-100 text-zinc-900 font-medium hover:bg-white"
        >
          Open credentials →
        </a>
      </section>
    </main>
  );
}
