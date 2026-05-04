"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { useApi } from "@/hooks/useApi";

type VisaType =
  | "uk_standard_visitor"
  | "schengen_france"
  | "portugal_d8"
  | "uae_freelance"
  | "canada_visitor";

type PackResponse = {
  id: string;
  visa_type: VisaType;
  status: string;
  paystack_authorization_url: string | null;
  price_minor: number;
  currency: string;
};

const VISA_OPTIONS: { value: VisaType; label: string; price_ngn: number }[] = [
  { value: "uk_standard_visitor", label: "UK Standard Visitor", price_ngn: 99_000 },
  { value: "schengen_france", label: "Schengen — France", price_ngn: 99_000 },
  { value: "portugal_d8", label: "Portugal D8 (Digital Nomad)", price_ngn: 125_000 },
  { value: "uae_freelance", label: "UAE Freelance Permit", price_ngn: 89_000 },
  { value: "canada_visitor", label: "Canada Visitor", price_ngn: 99_000 },
];

const COUNTRY_FOR_VISA: Record<VisaType, string> = {
  uk_standard_visitor: "United Kingdom",
  schengen_france: "France",
  portugal_d8: "Portugal",
  uae_freelance: "United Arab Emirates",
  canada_visitor: "Canada",
};

export function PackPurchaseForm() {
  const api = useApi();
  const queryClient = useQueryClient();

  const [visaType, setVisaType] = useState<VisaType>("uk_standard_visitor");
  const [travelPurpose, setTravelPurpose] = useState("");
  const [tripStart, setTripStart] = useState("");
  const [tripEnd, setTripEnd] = useState("");

  const purchase = useMutation({
    mutationFn: async () => {
      const { data } = await api.post<PackResponse>("/v1/pack/purchase", {
        visa_type: visaType,
        target_country: COUNTRY_FOR_VISA[visaType],
        travel_purpose: travelPurpose,
        trip_start: tripStart,
        trip_end: tripEnd,
      });
      return data;
    },
    onSuccess: (data) => {
      void queryClient.invalidateQueries({ queryKey: ["packs"] });
      if (data.paystack_authorization_url) {
        window.location.href = data.paystack_authorization_url;
      }
    },
  });

  const errorMessage =
    purchase.error instanceof Error ? purchase.error.message : null;

  const selected = VISA_OPTIONS.find((o) => o.value === visaType);

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        purchase.mutate();
      }}
      className="border border-zinc-800 rounded-lg p-5 flex flex-col gap-4"
    >
      <div>
        <h2 className="font-medium">Generate a visa pack</h2>
        <p className="mt-1 text-sm text-zinc-500">
          Pay via Paystack. After confirmation we generate your embassy-formatted
          PDF using a Claude Sonnet 4.6 narrative grounded in your real
          transaction data — no fabricated figures.
        </p>
      </div>

      <label className="flex flex-col gap-1 text-sm">
        <span className="text-zinc-400">Visa type</span>
        <select
          value={visaType}
          onChange={(e) => setVisaType(e.target.value as VisaType)}
          className="px-3 py-2 rounded-md border border-zinc-800 bg-zinc-950 text-sm"
        >
          {VISA_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label} — NGN {o.price_ngn.toLocaleString()}
            </option>
          ))}
        </select>
      </label>

      <label className="flex flex-col gap-1 text-sm">
        <span className="text-zinc-400">Travel purpose</span>
        <input
          type="text"
          value={travelPurpose}
          onChange={(e) => setTravelPurpose(e.target.value)}
          placeholder="Conference attendance / family visit / business meetings"
          className="px-3 py-2 rounded-md border border-zinc-800 bg-zinc-950 text-sm"
          required
          minLength={2}
          maxLength={256}
        />
      </label>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <label className="flex flex-col gap-1 text-sm">
          <span className="text-zinc-400">Trip start</span>
          <input
            type="date"
            value={tripStart}
            onChange={(e) => setTripStart(e.target.value)}
            className="px-3 py-2 rounded-md border border-zinc-800 bg-zinc-950 text-sm"
            required
          />
        </label>
        <label className="flex flex-col gap-1 text-sm">
          <span className="text-zinc-400">Trip end</span>
          <input
            type="date"
            value={tripEnd}
            onChange={(e) => setTripEnd(e.target.value)}
            className="px-3 py-2 rounded-md border border-zinc-800 bg-zinc-950 text-sm"
            required
            min={tripStart || undefined}
          />
        </label>
      </div>

      <div className="flex items-center justify-between">
        <p className="text-sm text-zinc-400">
          {selected
            ? `NGN ${selected.price_ngn.toLocaleString()} (~$${(selected.price_ngn / 1600).toFixed(0)} USD)`
            : ""}
        </p>
        <button
          type="submit"
          disabled={
            purchase.isPending || !travelPurpose || !tripStart || !tripEnd
          }
          className="px-4 py-2 rounded-md bg-zinc-100 text-zinc-900 text-sm font-medium hover:bg-white disabled:opacity-50"
        >
          {purchase.isPending ? "Redirecting…" : "Pay with Paystack"}
        </button>
      </div>

      {errorMessage ? (
        <p className="text-sm text-red-400">{errorMessage}</p>
      ) : null}
    </form>
  );
}
