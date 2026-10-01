"use client";

import { FormEvent, useState } from "react";
import { useSearchParams } from "next/navigation";
import { createApplication, createComboPaymentOrder } from "@/lib/api";
import { getStripeCheckoutUrl, redirectToStripeCheckout } from "@/lib/stripe-checkout";

export default function ComboStartPage() {
  const params = useSearchParams();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [mobile, setMobile] = useState("");
  const [applyingFrom, setApplyingFrom] = useState("");
  const [verificationToken, setVerificationToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");

    try {
      const serviceId = Number(params.get("service_id"));
      if (!Number.isFinite(serviceId) || serviceId <= 0) {
        throw new Error("A valid combo service is required.");
      }

      const isExpress =
        params.get("express") === "1" ||
        params.get("express") === "true" ||
        params.get("prefer_express") === "1" ||
        params.get("prefer_express") === "true";

      const created = await createApplication("combo", {
        serviceId,
        applicantName: name,
        applicantEmail: email,
        applicantMobile: mobile,
        applyingFrom,
        applicantEmailVerificationToken: verificationToken,
        feePlanCode: isExpress ? "express" : undefined,
        preferExpress: isExpress,
      });
      const reference = created.combo_reference_number;
      if (!reference) throw new Error("The combo reference was not returned.");

      const payment = await createComboPaymentOrder(reference);
      redirectToStripeCheckout(getStripeCheckoutUrl(payment));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to start combo checkout.");
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto max-w-xl px-4 py-10">
      <h1 className="text-2xl font-semibold">Start combo application</h1>
      <form onSubmit={submit} className="mt-6 space-y-4">
        <input required value={name} onChange={(event) => setName(event.target.value)} placeholder="Applicant name" className="w-full rounded border px-3 py-2" />
        <input required type="email" value={email} onChange={(event) => setEmail(event.target.value)} placeholder="Applicant email" className="w-full rounded border px-3 py-2" />
        <input value={mobile} onChange={(event) => setMobile(event.target.value)} placeholder="Mobile number" className="w-full rounded border px-3 py-2" />
        <input value={applyingFrom} onChange={(event) => setApplyingFrom(event.target.value)} placeholder="Applying from" className="w-full rounded border px-3 py-2" />
        <input value={verificationToken} onChange={(event) => setVerificationToken(event.target.value)} placeholder="Email verification token" className="w-full rounded border px-3 py-2" />
        {error ? <p className="text-sm text-red-600" role="alert">{error}</p> : null}
        <button disabled={busy} type="submit" className="rounded bg-[#009877] px-4 py-2 font-semibold text-white disabled:opacity-60">
          {busy ? "Preparing checkout..." : "Continue to payment"}
        </button>
      </form>
    </main>
  );
}
