"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { CheckCircle2 } from "lucide-react";
import {
  createComboPaymentOrder,
  getLatestUnpaidCombo,
  verifyComboPayment,
  type ComboResult,
} from "@/lib/api";
import { getStripeCheckoutUrl, readStripeReturnParams, redirectToStripeCheckout } from "@/lib/stripe-checkout";

export default function ComboSuccessPage() {
  const params = useSearchParams();
  const [result, setResult] = useState<ComboResult | null>(null);
  const [message, setMessage] = useState("Checking combo payment...");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;

    async function load() {
      const returned = readStripeReturnParams();
      try {
        if (returned.reference && returned.sessionId) {
          const verified = await verifyComboPayment({
            referenceNumber: returned.reference,
            stripeSessionId: returned.sessionId,
          });
          if (!cancelled) {
            setResult(verified);
            setMessage("Payment confirmed.");
          }
          return;
        }

        const recovered = await getLatestUnpaidCombo();
        if (!cancelled) {
          setResult(recovered);
          setMessage("Your unpaid combo was recovered. Continue payment to resume.");
        }
      } catch (cause) {
        if (!cancelled) {
          setMessage(cause instanceof Error ? cause.message : "No pending combo was found.");
        }
      }
    }

    void load();
    return () => {
      cancelled = true;
    };
  }, [params]);

  async function resumePayment() {
    if (!result?.combo_reference_number) return;
    setBusy(true);
    try {
      const payment = await createComboPaymentOrder(result.combo_reference_number);
      redirectToStripeCheckout(getStripeCheckoutUrl(payment));
    } catch (cause) {
      setMessage(cause instanceof Error ? cause.message : "Unable to resume payment.");
      setBusy(false);
    }
  }

  return (
    <main className="min-h-[70vh] bg-[#f4f8fc] px-4 py-28 sm:px-6">
      <section className="mx-auto max-w-2xl rounded-2xl border border-[#dbe8f5] bg-white p-6 shadow-[0_18px_45px_rgba(15,63,110,0.08)] sm:p-8">
        <div className={`flex h-14 w-14 items-center justify-center rounded-full ${result?.payment_confirmed ? "bg-emerald-100 text-emerald-600" : "bg-[#e8f3ff] text-[#1c69dd]"}`}>
          {result?.payment_confirmed ? <CheckCircle2 className="h-8 w-8" /> : <span className="text-xl font-bold">£</span>}
        </div>
        <h1 className="mt-5 text-2xl font-bold text-[#0d1f3d]">{result?.payment_confirmed ? "Payment confirmed" : "Combo payment"}</h1>
        <p className="mt-3 text-sm leading-relaxed text-[#627d98]">{message}</p>
      {result ? (
        <section className="mt-6 space-y-5">
          <p className="rounded-xl bg-[#f7fbff] px-4 py-3 text-sm text-[#486581]">Combo reference: <span className="font-bold text-[#0d1f3d]">{result.combo_reference_number}</span></p>
          <div>
            <h2 className="text-sm font-bold text-[#0d1f3d]">Application references</h2>
            <ul className="mt-2 grid gap-2 sm:grid-cols-2">
              {result.application_references.map((reference) => <li key={reference}>{reference}</li>)}
            </ul>
          </div>
          {!result.payment_confirmed ? (
            <button disabled={busy} onClick={resumePayment} className="rounded-xl bg-[#009877] px-5 py-3 text-sm font-bold text-white disabled:opacity-60">
              {busy ? "Preparing checkout..." : "Resume payment"}
            </button>
          ) : null}
        </section>
      ) : null}
        <Link className="mt-7 inline-flex rounded-xl border border-[#cfe1f3] px-5 py-3 text-sm font-bold text-[#1c69dd] hover:bg-[#f7fbff]" href="/dashboard">Return to dashboard</Link>
      </section>
    </main>
  );
}
