import {
  CatalogServiceByTypePage,
  catalogServiceMetadata,
} from "@/components/services/CatalogServiceLanding";

export const generateMetadata = () => catalogServiceMetadata("apostille_death");

export default function ApostilleDeathPage() {
  return <CatalogServiceByTypePage serviceType="apostille_death" />;
}
