import {
  CatalogServiceByTypePage,
  catalogServiceMetadata,
} from "@/components/services/CatalogServiceLanding";

export const generateMetadata = () => catalogServiceMetadata("apostille_marriage");

export default function ApostilleMarriagePage() {
  return <CatalogServiceByTypePage serviceType="apostille_marriage" />;
}
