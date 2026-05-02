import Link from "next/link";
import { Show, SignInButton, UserButton } from "@clerk/nextjs";

export default function Home() {
  return (
    <main className="min-h-screen flex flex-col">
      <header className="flex items-center justify-between px-6 py-4 border-b border-zinc-800">
        <Link href="/" className="font-semibold tracking-tight">
          signet
        </Link>
        <div className="flex items-center gap-3">
          <Show when="signed-out">
            <SignInButton mode="modal">
              <button className="px-3 py-1.5 text-sm rounded-md bg-zinc-100 text-zinc-900 hover:bg-white">
                Sign in
              </button>
            </SignInButton>
          </Show>
          <Show when="signed-in">
            <Link
              href="/dashboard"
              className="text-sm text-zinc-300 hover:text-zinc-100"
            >
              Dashboard
            </Link>
            <UserButton />
          </Show>
        </div>
      </header>

      <section className="flex-1 flex items-center justify-center px-6">
        <div className="max-w-2xl text-center">
          <h1 className="text-4xl md:text-5xl font-semibold tracking-tight">
            Prove your financial trust.
            <br />
            Cross any border.
          </h1>
          <p className="mt-6 text-zinc-400 leading-relaxed">
            Signet aggregates your bank, on-chain, and exchange history into an
            embassy-grade visa pack. Your financial credibility, portably
            verifiable.
          </p>
          <div className="mt-8 flex items-center justify-center gap-3">
            <Show when="signed-out">
              <SignInButton mode="modal">
                <button className="px-5 py-2.5 rounded-md bg-zinc-100 text-zinc-900 font-medium hover:bg-white">
                  Get started
                </button>
              </SignInButton>
            </Show>
            <Show when="signed-in">
              <Link
                href="/dashboard"
                className="px-5 py-2.5 rounded-md bg-zinc-100 text-zinc-900 font-medium hover:bg-white"
              >
                Go to dashboard
              </Link>
            </Show>
          </div>
        </div>
      </section>
    </main>
  );
}
