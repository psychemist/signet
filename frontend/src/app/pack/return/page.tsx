import Link from "next/link";

export default function PackReturnPage(props: {
  searchParams: Promise<{ reference?: string }>;
}) {
  return <PackReturnContent searchParamsPromise={props.searchParams} />;
}

async function PackReturnContent({
  searchParamsPromise,
}: {
  searchParamsPromise: Promise<{ reference?: string }>;
}) {
  const params = await searchParamsPromise;
  const reference = params.reference;

  return (
    <main className="min-h-screen px-6 py-10 max-w-2xl mx-auto">
      <h1 className="text-2xl font-semibold tracking-tight">Payment received</h1>
      <p className="mt-2 text-zinc-400">
        Paystack confirmed your payment
        {reference ? (
          <>
            {" "}
            (reference{" "}
            <span className="font-mono text-zinc-300">{reference}</span>)
          </>
        ) : null}
        . We&rsquo;re generating your pack now — this usually takes under a
        minute. The document will appear in your packs list when ready.
      </p>
      <Link
        href="/pack"
        className="mt-6 inline-block text-sm px-4 py-2 rounded-md bg-zinc-100 text-zinc-900 font-medium hover:bg-white"
      >
        Back to packs
      </Link>
    </main>
  );
}
