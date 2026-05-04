import { auth } from "@clerk/nextjs/server";
import { redirect } from "next/navigation";

import { PackPurchaseForm } from "@/components/PackPurchaseForm";
import { PacksList } from "@/components/PacksList";

export default async function PackPage() {
  const { userId } = await auth();
  if (!userId) redirect("/");

  return (
    <main className="min-h-screen px-6 py-10 max-w-5xl mx-auto">
      <h1 className="text-2xl font-semibold tracking-tight">Visa packs</h1>
      <p className="mt-2 text-zinc-400">
        Embassy-formatted financial documentation, generated from your linked
        sources. One pack per application.
      </p>

      <section className="mt-8">
        <PackPurchaseForm />
      </section>

      <section className="mt-10">
        <h2 className="font-medium mb-4">Your packs</h2>
        <PacksList />
      </section>
    </main>
  );
}
