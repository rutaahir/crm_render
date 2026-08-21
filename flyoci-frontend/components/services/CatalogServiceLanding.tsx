import { ServicePageLayout } from "@/components/services/ServicePageLayout";
import { buildPageMetadata } from "@/lib/seo";
import {
  fetchPublicPricing,
  hrefForServiceType,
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
  return (
    <ServicePageLayout
      serviceType={service.serviceType}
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
