import type { MetadataRoute } from "next";
import { SITE_URL } from "@/lib/seo";
import { PUBLIC_SITEMAP_PATHS } from "@/lib/seo-pages";
import { FOOTER_HUB_PATHS } from "@/lib/footer-seo";
import { fetchPublicPricing, hrefForServiceType } from "@/lib/public-pricing";

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const lastModified = new Date();
  const seen = new Set(PUBLIC_SITEMAP_PATHS.map((entry) => entry.path));
  const entries: MetadataRoute.Sitemap = PUBLIC_SITEMAP_PATHS.map((entry) => ({
    url: `${SITE_URL}${entry.path}`,
    lastModified,
    changeFrequency: entry.changeFrequency || "monthly",
    priority: entry.priority ?? 0.5,
  }));

  for (const hub of FOOTER_HUB_PATHS) {
    if (seen.has(hub.path)) continue;
    seen.add(hub.path);
    entries.push({
      url: `${SITE_URL}${hub.path}`,
      lastModified,
      changeFrequency: "weekly",
      priority: hub.priority,
    });
  }

  try {
    const { services } = await fetchPublicPricing();
    for (const service of services) {
      const path = hrefForServiceType(service.serviceType);
      if (!path.startsWith("/") || seen.has(path)) continue;
      seen.add(path);
      entries.push({
        url: `${SITE_URL}${path}`,
        lastModified,
        changeFrequency: "weekly",
        priority: 0.85,
      });
    }
  } catch {
    // Static service URLs above still publish if the live catalog is unavailable.
  }

  return entries;
}
