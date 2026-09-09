import Link from "next/link";
import { ServicePageLayout } from "@/components/services/ServicePageLayout";
import { buildPageMetadata } from "@/lib/seo";
import {
  fetchPublicPricing,
  formatGbp,
  hrefForServiceType,
  hrefForCatalogService,
  type CatalogService,
} from "@/lib/public-pricing";
import { buildLayoutPricing, getServiceLandingCopy } from "@/lib/service-landing-copy";

function normalizeType(value: string): string {
  return String(value || "")
    .trim()
    .toLowerCase()
    .replace(/[\s-]+/g, "_");
}

function syntheticService(serviceType: string): CatalogService {
  const copy = getServiceLandingCopy({
    serviceType,
    name: "",
    description: "",
    categoryName: "",
    detailNotes: [],
  });
  return {
    id: serviceType,
    serviceType,
    name: copy.title,
    description: copy.description,
    baseFee: 0,
    governmentFee: 0,
    totalFee: 0,
    auditFee: 0,
    plans: [],
    processingDays: null,
    category: "",
    categoryName: copy.eyebrow,
    categoryDisplayOrder: 999,
    href: hrefForServiceType(serviceType),
    cta: "View service",
    auditCreditEligible: false,
    isQuoteBased: false,
    isPopular: false,
    showOnHomepage: false,
    detailNotes: copy.whatYouGet.items,
  };
}

export async function resolveCatalogService(serviceType: string): Promise<CatalogService> {
  const key = normalizeType(serviceType);
  const { services } = await fetchPublicPricing();
  return (
    services.find((row) => normalizeType(row.serviceType) === key) || syntheticService(key)
  );
}

export function CatalogServiceLanding({ service }: { service: CatalogService }) {
  const copy = getServiceLandingCopy(service);
  const isCombo = service.serviceType === "combo";
  const standaloneTotal = service.comboComponents?.reduce(
    (total, component) => total + component.totalFee,
    0,
  ) || 0;
  const saving = Math.max(0, standaloneTotal - service.totalFee);
  return (
    <ServicePageLayout
      serviceType={service.serviceType}
      startServiceOptionId={service.serviceType === "combo" ? `svc-${service.id}` : undefined}
      eyebrow={copy.eyebrow}
      title={copy.title}
      description={copy.description}
      highlights={copy.highlights}
      bulletPoints={copy.bulletPoints}
      pricing={buildLayoutPricing(service)}
      whoFor={copy.whoFor}
      whatYouGet={copy.whatYouGet}
      whatWeDo={copy.whatWeDo}
      processSteps={copy.processSteps}
      extraHeroContent={
        isCombo && service.comboComponents?.length ? (
          <div className="rounded-2xl border border-[#b9d8ff] bg-white p-4 shadow-[0_10px_28px_rgba(28,105,221,0.08)] sm:p-5">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <div>
                <p className="text-[11px] font-bold uppercase tracking-[0.14em] text-[#1c69dd]">Included services</p>
                <p className="mt-1 text-sm font-semibold text-[#334e68]">One combo package, several coordinated services</p>
              </div>
              <div className="rounded-xl bg-[#e8f7f2] px-3 py-2 text-right">
                <p className="text-[10px] font-bold uppercase tracking-wide text-[#627d98]">Standalone total</p>
                <p className="text-sm font-bold text-[#627d98]">{formatGbp(standaloneTotal)}</p>
                <p className="mt-1 text-[10px] font-bold uppercase tracking-wide text-[#006f57]">Combo price</p>
                <p className="text-lg font-black text-[#006f57]">{formatGbp(service.totalFee)}</p>
                {saving > 0 ? <p className="text-[11px] font-bold text-[#006f57]">Save {formatGbp(saving)}</p> : null}
              </div>
            </div>
            <div className="mt-4 divide-y divide-[#e5edf7]">
              {service.comboComponents.map((component) => (
                <Link
                  key={String(component.id)}
                  href={hrefForCatalogService(component)}
                  className="flex items-center justify-between gap-4 py-2.5 text-sm transition-colors hover:bg-[#f0f4f9]"
                >
                  <span className="font-semibold text-[#1c69dd] hover:text-[#0f47a6]">{component.name}</span>
                  <span className="shrink-0 font-bold text-[#627d98]">Standalone: {formatGbp(component.totalFee)}</span>
                </Link>
              ))}
            </div>
          </div>
        ) : null
      }
    />
  );
}

export async function CatalogServiceByTypePage({ serviceType }: { serviceType: string }) {
  const service = await resolveCatalogService(serviceType);
  return <CatalogServiceLanding service={service} />;
}

export async function catalogServiceMetadata(serviceType: string) {
  const service = await resolveCatalogService(serviceType);
  const copy = getServiceLandingCopy(service);
  return buildPageMetadata({
    path: hrefForServiceType(serviceType),
    title: copy.seoTitle,
    description: copy.seoDescription,
    keywords: copy.keywords,
  });
}
