"use client";

import { motion, useReducedMotion, useScroll, useTransform } from "framer-motion";
import {
  ArrowRight,
  BookUser,
  IdCard,
  Plane,
  Stamp,
  Sparkles,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { usePublicPricing } from "@/hooks/usePublicPricing";
import { formatGbp, hrefForCatalogService, type CatalogService } from "@/lib/public-pricing";
import { home } from "@/components/home/homeTheme";

type ServiceKey = string;

const ICON_BY_CATEGORY: Record<string, React.ComponentType<{ className?: string }>> = {
  oci: IdCard,
  evisa: Plane,
  passport: BookUser,
  apostille: Stamp,
};

const BLURB_BY_CATEGORY: Record<string, string> = {
  oci: "New card, renewal, or update",
  evisa: "Tourist e-Visa options",
  passport: "Indian passport renewal",
  apostille: "Document legalisation",
  other: "Extra travel & document help",
};

function landingHrefForService(service: CatalogService): string {
  if (service.serviceType === "document_audit") return "/services";
  return hrefForCatalogService(service);
}

function priceLabel(service: CatalogService): string {
  if (service.isQuoteBased) return "On request";
  if (service.totalFee <= 0) return "See fee at checkout";
  return formatGbp(service.totalFee);
}

const HERO_CHIPS = [
  { label: "OCI", href: "/services/new-oci", Icon: IdCard },
  { label: "e-Visa", href: "/services/indian-evisa", Icon: Plane },
  { label: "Passport", href: "/services/passport-renewal", Icon: BookUser },
  { label: "Apostille", href: "/apostille-services", Icon: Stamp },
] as const;

export default function HeroSection() {
  const reduceMotion = useReducedMotion();
  const sectionRef = useRef<HTMLElement>(null);
  const { scrollYProgress } = useScroll({
    target: sectionRef,
    offset: ["start start", "end start"],
  });
  const chipsY = useTransform(scrollYProgress, [0, 1], [0, reduceMotion ? 0 : 36]);
  const contentY = useTransform(scrollYProgress, [0, 1], [0, reduceMotion ? 0 : 28]);
  const contentOpacity = useTransform(scrollYProgress, [0, 0.85], [1, reduceMotion ? 1 : 0.9]);
  const { services, loading } = usePublicPricing();

  const serviceGroups = useMemo(() => {
    const visible = services.filter((row) => row.serviceType !== "document_audit");
    const byCategory = new Map<
      string,
      {
        key: ServiceKey;
        label: string;
        blurb: string;
        icon: React.ComponentType<{ className?: string }>;
        options: Array<{ id: number | string; label: string; href: string; price: string; serviceType: string }>;
      }
    >();

    for (const service of visible) {
      const rawKey = service.category || "other";
      const key =
        rawKey === "pan_card" || rawKey === "uncategorized" ? "other" : rawKey;
      const existing = byCategory.get(key);
      const option = {
        id: service.id,
        label: service.name,
        href: landingHrefForService(service),
        price: priceLabel(service),
        serviceType: service.serviceType,
      };
      if (existing) {
        existing.options.push(option);
      } else {
        byCategory.set(key, {
          key,
          label:
            key === "other"
              ? "Others"
              : service.categoryName ||
                key.replace(/-/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()),
          blurb: BLURB_BY_CATEGORY[key] || service.description || "Start your application",
          icon: ICON_BY_CATEGORY[key] || Sparkles,
          options: [option],
        });
      }
    }

    const preferred = ["oci", "passport", "evisa", "apostille", "other"];
    const rows = Array.from(byCategory.values());
    rows.sort((a, b) => {
      const ai = preferred.indexOf(a.key);
      const bi = preferred.indexOf(b.key);
      const ar = ai === -1 ? 999 : ai;
      const br = bi === -1 ? 999 : bi;
      if (ar !== br) return ar - br;
      return a.label.localeCompare(b.label);
    });
    return rows;
  }, [services]);

  const [activeGroup, setActiveGroup] = useState<ServiceKey | null>("oci");
  const [selectedOptions, setSelectedOptions] = useState<Record<ServiceKey, string>>({});

  useEffect(() => {
    if (!serviceGroups.length) return;
    setActiveGroup((current) => {
      if (current == null) return null;
      return serviceGroups.some((g) => g.key === current) ? current : serviceGroups[0].key;
    });
    setSelectedOptions((prev) => {
      const next = { ...prev };
      for (const group of serviceGroups) {
        if (!next[group.key] || !group.options.some((o) => o.label === next[group.key])) {
          next[group.key] = group.options[0]?.label ?? "";
        }
      }
      return next;
    });
  }, [serviceGroups]);

  const active = serviceGroups.find((g) => g.key === activeGroup) ?? null;
  const selectedLabel =
    (active && selectedOptions[active.key]) || active?.options[0]?.label || "";
  const selectedOption =
    active?.options.find((o) => o.label === selectedLabel) ?? active?.options[0];
  const continueHref = selectedOption?.href ?? "/services";

  return (
    <section
      ref={sectionRef}
      className="relative min-h-[min(92vh,920px)] overflow-hidden bg-transparent pt-28 pb-16 sm:pt-32 sm:pb-20 lg:pt-36 lg:pb-24"
    >

      <motion.div
        style={reduceMotion ? undefined : { y: contentY, opacity: contentOpacity }}
        className={`${home.container} relative z-10 grid grid-cols-1 items-center gap-10 will-change-transform lg:grid-cols-[minmax(0,1.2fr)_minmax(0,0.9fr)] lg:gap-14`}
      >
        <div className="relative rounded-[1.75rem] border border-white/70 bg-white/78 p-5 text-center shadow-[0_18px_50px_rgba(15,42,67,0.10)] backdrop-blur-xl sm:p-7 lg:text-left">
          <motion.p
            initial={reduceMotion ? false : { opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.45, ease: [0.22, 1, 0.36, 1] }}
            className="relative inline-flex items-center rounded-full border border-[#d5e0ea] bg-white px-3 py-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-[#163a5c]"
          >
            Trusted OCI &amp; Visa Services
          </motion.p>

          <motion.h1
            initial={reduceMotion ? false : { opacity: 0, y: 14 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.5, delay: 0.08, ease: [0.22, 1, 0.36, 1] }}
            className="relative mt-4 max-w-2xl font-heading text-[clamp(1.85rem,3.6vw,2.85rem)] font-bold leading-[1.18] tracking-[-0.03em] text-[#071422] mx-auto lg:mx-0"
          >
            Hassle-free OCI, Passport &amp; Visa services done for you with clarity and speed
          </motion.h1>

          <motion.p
            initial={reduceMotion ? false : { opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.45, delay: 0.14, ease: [0.22, 1, 0.36, 1] }}
            className="relative mt-4 max-w-xl text-[15px] font-semibold leading-relaxed text-[#0d1f2d] mx-auto lg:mx-0 sm:text-base"
          >
            For UK and US residents of Indian origin. We handle forms, documents and appointments so
            you avoid delays, stress and back-and-forth.
          </motion.p>

          <motion.div
            initial={reduceMotion ? false : { opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.4, delay: 0.18 }}
            className="relative mt-8 flex flex-col items-stretch gap-3 sm:flex-row sm:justify-center lg:justify-start"
          >
            <Link
              href="/dashboard/document-audit?start=1"
              className="inline-flex items-center justify-center gap-2 rounded-xl bg-primary px-6 py-3.5 text-[15px] font-bold text-white shadow-btn transition hover:bg-accent hover:shadow-btn-hover"
            >
              Start application
              <ArrowRight className="h-4 w-4" />
            </Link>
            <Link
              href="/how-it-works"
              className="inline-flex items-center justify-center gap-2 rounded-xl border border-[#d7e6f5] bg-white px-5 py-3 text-sm font-semibold text-[#071422] shadow-sm transition hover:border-primary/40 hover:bg-[#f7fbff]"
            >
              See how it works
            </Link>
          </motion.div>

          <p className="relative mt-5 text-[12px] font-semibold text-[#0d1f2d]">
            Independent service · Not affiliated with government or VFS
          </p>

          <motion.div
            style={reduceMotion ? undefined : { y: chipsY }}
            className="relative mt-8 flex flex-wrap items-center justify-center gap-2 lg:justify-start"
          >
            {HERO_CHIPS.map((chip, index) => {
              const Icon = chip.Icon;
              return (
                <motion.div
                  key={chip.label}
                  initial={reduceMotion ? false : { opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.4, delay: 0.22 + index * 0.06 }}
                >
                  <Link
                    href={chip.href}
                    className="inline-flex items-center gap-2 rounded-full border border-white/80 bg-white/92 px-3.5 py-2 text-[12px] font-semibold text-[#071422] shadow-[0_8px_24px_rgba(18,84,150,0.10)] backdrop-blur-md transition hover:border-primary/30 hover:bg-white"
                  >
                    <span className="flex h-6 w-6 items-center justify-center rounded-full bg-[#eef3f7] text-[#163a5c]">
                      <Icon className="h-3.5 w-3.5" />
                    </span>
                    {chip.label}
                  </Link>
                </motion.div>
              );
            })}
          </motion.div>
        </div>

        <motion.div
          initial={reduceMotion ? false : { opacity: 0, y: 24, rotateX: 12 }}
          animate={{ opacity: 1, y: 0, rotateX: 0 }}
          transition={{ duration: 0.65, delay: 0.1, ease: [0.22, 1, 0.36, 1] }}
          style={{ transformPerspective: 1200 }}
          className="mx-auto w-full max-w-md lg:mx-0 lg:max-w-none"
        >
          <div className={`${home.card} border-white/90 bg-white/95 p-5 shadow-[0_22px_56px_rgba(15,42,67,0.14)]`}>
            <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-[#163a5c]">Choose your path</p>
            <p className="mt-1.5 text-[16px] font-bold text-[#071422]">What do you need help with?</p>

            {loading && !serviceGroups.length ? (
              <p className="mt-4 text-sm font-medium text-[#2a445c]">Loading services…</p>
            ) : (
              <>
                <div className="mt-4 grid grid-cols-2 gap-2">
                  {serviceGroups.map((group) => {
                    const Icon = group.icon;
                    const selected = activeGroup === group.key;
                    const groupSelectedLabel =
                      selectedOptions[group.key] || group.options[0]?.label || "";
                    return (
                      <div
                        key={group.key}
                        className={selected ? "col-span-2" : undefined}
                      >
                        <button
                          type="button"
                          onClick={() =>
                            setActiveGroup((current) => (current === group.key ? null : group.key))
                          }
                          className={`w-full rounded-xl border px-3 py-3 text-left transition ${
                            selected
                              ? "border-primary bg-[#ecf6ff] shadow-[0_0_0_1px_rgba(51,161,253,0.25)]"
                              : "border-[#e8f0f8] bg-white hover:border-[#c8ddf5]"
                          }`}
                          aria-expanded={selected}
                        >
                          <span className="flex items-center gap-2.5">
                            <span
                              className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${
                                selected ? "bg-primary text-white" : "bg-[#ecf6ff] text-accent"
                              }`}
                            >
                              <Icon className="h-4 w-4" />
                            </span>
                            <span className="min-w-0">
                              <span className="block text-[13px] font-semibold text-dark">
                                {group.label}
                              </span>
                              {selected ? (
                                <span className="mt-0.5 block text-[11px] font-medium text-[#2a445c]">
                                  {group.blurb}
                                </span>
                              ) : null}
                            </span>
                          </span>
                        </button>

                        {selected ? (
                          <div className="mt-2 rounded-xl border border-[#e8f0f8] bg-[#f7fbff] p-3">
                            <div className="flex flex-wrap gap-2">
                              {group.options.map((opt) => {
                                const isOptSelected = groupSelectedLabel === opt.label;
                                return (
                                  <button
                                    key={`${opt.serviceType}-${opt.id}`}
                                    type="button"
                                    onClick={() =>
                                      setSelectedOptions((prev) => ({
                                        ...prev,
                                        [group.key]: opt.label,
                                      }))
                                    }
                                    title={opt.price}
                                    className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition-colors ${
                                      isOptSelected
                                        ? "border-primary bg-white text-primary shadow-sm"
                                        : "border-[#e8f0f8] bg-white text-[#2a445c] hover:border-[#163a5c]/40 hover:text-[#163a5c]"
                                    }`}
                                  >
                                    {opt.label}
                                  </button>
                                );
                              })}
                            </div>
                            <div className="mt-3 flex flex-wrap items-center gap-3">
                              <Link href={continueHref}>
                                <span className="inline-flex items-center gap-2 rounded-xl bg-primary px-4 py-2.5 text-sm font-bold text-white shadow-btn transition-colors hover:bg-accent">
                                  Get started
                                  <ArrowRight className="h-4 w-4" />
                                </span>
                              </Link>
                              <p className="text-xs font-medium text-[#2a445c]">
                                {groupSelectedLabel}
                                {group.options.find((o) => o.label === groupSelectedLabel)?.price
                                  ? ` · ${group.options.find((o) => o.label === groupSelectedLabel)?.price}`
                                  : ""}
                              </p>
                            </div>
                          </div>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              </>
            )}
          </div>
        </motion.div>
      </motion.div>
    </section>
  );
}
