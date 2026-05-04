import { auth } from "@clerk/nextjs/server";
import { redirect } from "next/navigation";

import { CredentialVerifyForm } from "@/components/CredentialVerifyForm";
import { CredentialsList } from "@/components/CredentialsList";
import { HolderDidCard } from "@/components/HolderDidCard";

export default async function CredentialsPage() {
  const { userId } = await auth();
  if (!userId) redirect("/");

  return (
    <main className="min-h-screen px-6 py-10 max-w-5xl mx-auto">
      <h1 className="text-2xl font-semibold tracking-tight">Credentials</h1>
      <p className="mt-2 text-zinc-400">
        Portable, signed proofs of your trust score. Issue a W3C Verifiable
        Credential to share with employers, landlords, or embassies — they
        verify the signature without ever seeing your raw transactions.
      </p>

      <section className="mt-8">
        <HolderDidCard />
      </section>

      <section className="mt-8">
        <h2 className="font-medium mb-4">Issued credentials</h2>
        <CredentialsList />
      </section>

      <section className="mt-10">
        <h2 className="font-medium mb-4">Verifier</h2>
        <CredentialVerifyForm />
      </section>
    </main>
  );
}
