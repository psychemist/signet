import { auth } from "@clerk/nextjs/server";
import { redirect } from "next/navigation";

export default async function DashboardPage() {
  const { userId } = await auth();
  if (!userId) redirect("/");

  return (
    <main className="min-h-screen px-6 py-10 max-w-5xl mx-auto">
      <h1 className="text-2xl font-semibold tracking-tight">Dashboard</h1>
      <p className="mt-2 text-zinc-400">
        Connect your data sources to begin building your trust profile.
      </p>

      <section className="mt-8 grid gap-4 sm:grid-cols-2">
        <div className="border border-zinc-800 rounded-lg p-5">
          <h2 className="font-medium">Bank accounts</h2>
          <p className="mt-1 text-sm text-zinc-400">
            Link Nigerian bank accounts via Mono.
          </p>
        </div>
        <div className="border border-zinc-800 rounded-lg p-5">
          <h2 className="font-medium">Crypto wallet</h2>
          <p className="mt-1 text-sm text-zinc-400">
            Connect EVM wallets to import on-chain history.
          </p>
        </div>
        <div className="border border-zinc-800 rounded-lg p-5">
          <h2 className="font-medium">Exchanges</h2>
          <p className="mt-1 text-sm text-zinc-400">
            Connect Binance, Coinbase, or Luno via API key or OAuth.
          </p>
        </div>
        <div className="border border-zinc-800 rounded-lg p-5">
          <h2 className="font-medium">Trust score</h2>
          <p className="mt-1 text-sm text-zinc-400">
            Generated after sources are linked and analyzed.
          </p>
        </div>
      </section>
    </main>
  );
}
