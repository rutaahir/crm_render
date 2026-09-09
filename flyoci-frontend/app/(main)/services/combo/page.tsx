import { ServiceCategoryPageContent } from "@/components/services/ServiceCategoryPageContent";
import { getServiceCategoryPage } from "@/lib/service-category-pages";
import { buildPageMetadata } from "@/lib/seo";
import { PAGE_SEO } from "@/lib/seo-pages";

const config = getServiceCategoryPage("combo")!;

export const metadata = buildPageMetadata(PAGE_SEO.categoryCombo);

export default function ComboCategoryPage() {
  return <ServiceCategoryPageContent config={config} />;
}