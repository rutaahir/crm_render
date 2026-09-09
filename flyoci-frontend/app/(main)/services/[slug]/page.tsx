import { CatalogServiceLanding } from "@/components/services/CatalogServiceLanding";
import { buildPageMetadata } from "@/lib/seo";
import {
  fetchPublicPricing,
  hrefForServiceType,
  hrefForCatalogService,
  findCatalogServiceByPublicSlug,
  publicSlugFromLandingHref,
} from "@/lib/public-pricing";
import { getServiceLandingCopy } from "@/lib/service-landing-copy";
import { notFound } from "next/navigation";
import type { Metadata } from "next";

export const revalidate = 60;

async function loadService(slug: string) {
  const { services } = await fetchPublicPricing();
  const service = findCatalogServiceByPublicSlug(slug, services);
  if (service?.serviceType === "combo") {
    service.comboComponents = services.filter((candidate) =>
      service.comboComponentIds?.includes(Number(candidate.id)),
    );
  }
  return service;
}

export async function generateStaticParams() {
  const { services } = await fetchPublicPricing();
  const slugs = services
    .map((row) => publicSlugFromLandingHref(hrefForCatalogService(row)))
    .filter((slug): slug is string => Boolean(slug));
  return [...new Set(slugs)].map((slug) => ({ slug }));
}

export async function generateMetadata({
  params,
}: {
  params: { slug: string };
}): Promise<Metadata> {
  const service = await loadService(params.slug);
  if (!service) {
    return { title: "Service not found", robots: { index: false, follow: false } };
  }
  const copy = getServiceLandingCopy(service);
  return buildPageMetadata({
    path: `/services/${params.slug}`,
    title: copy.seoTitle,
    description: copy.seoDescription,
    keywords: copy.keywords,
  });
}

export default async function CatalogServiceLandingPage({
  params,
}: {
  params: { slug: string };
}) {
  const service = await loadService(params.slug);
  if (!service) notFound();
  return <CatalogServiceLanding service={service} />;
}
