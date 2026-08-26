"use client";

import Link from "next/link";
import { FadeInUp } from "@/components/FadeInUp";
import { ParallaxBlob } from "@/components/home/HomeScrollMotion";
import { Button } from "@/components/ui/Button";
import { usePublicPricing } from "@/hooks/usePublicPricing";
import { home } from "@/components/home/homeTheme";

/**
 * Homepage "Assessment Promo" module (`document_audit` key).
 * Visibility/order controlled from Admin → Homepage settings.
 */
export function DocumentAuditPromoSection() {
  const { assessmentFee } = usePublicPricing();
  const assessmentLabel =
    assessmentFee != null && assessmentFee > 0
      ? `£${assessmentFee % 1 === 0 ? assessmentFee.toFixed(0) : assessmentFee.toFixed(2)}`
      : null;

  return (
    <section className={home.sectionWhite}>
      <ParallaxBlob
        speed={40}
        className="pointer-events-none absolute -left-16 top-0 h-72 w-72 rounded-full bg-[radial-gradient(circle,rgba(0,152,119,0.10)_0%,transparent_70%)]"
      />
      <div className={home.container}>
        <FadeInUp>
          <div className={`${home.card} overflow-hidden p-6 sm:p-8 md:p-10`}>
            <div className="grid gap-6 md:grid-cols-[1.2fr_0.8fr] md:items-center">
              <div>
                <p className={home.eyebrow}>Document assessment</p>
                <h2 className={`mt-2 ${home.h2}`}>
                  {assessmentLabel
                    ? `Check your documents early — from ${assessmentLabel}`
                    : "Check your documents before you submit"}
                </h2>
                <p className={`${home.lead} !mx-0 mt-3 max-w-xl`}>
                  Spot missing papers, name mismatches, and quality issues before they delay your OCI,
                  e-Visa, passport, or apostille application.
                  {assessmentLabel
                    ? ` The assessment fee is credited against eligible services if you continue within 30 days.`
                    : ""}
                </p>
                <div className="mt-7 flex flex-wrap gap-3">
                  <Link href="/dashboard/document-audit?start=1">
                    <Button variant="primary" className="px-7 py-3.5 text-base shadow-btn">
                      Start assessment
                    </Button>
                  </Link>
                  <Link href="/services" className={home.btnOutline}>
                    Browse services
                  </Link>
                </div>
              </div>
              <div className="rounded-2xl border border-[#D9E1EA] bg-[#F8FBFF] p-5">
                <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-[#163a5c]">
                  What you get
                </p>
                <ul className="mt-3 space-y-2.5 text-sm font-semibold text-[#0d1f2d]">
                  <li>Clear checklist for your selected service</li>
                  <li>Early flags for missing or unclear documents</li>
                  <li>Guidance before government submission</li>
                  {assessmentLabel ? <li>Fee credit on eligible FlyOCI services</li> : null}
                </ul>
              </div>
            </div>
          </div>
        </FadeInUp>
      </div>
    </section>
  );
}
