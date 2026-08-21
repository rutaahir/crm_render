import {
  CatalogServiceByTypePage,
  catalogServiceMetadata,
} from "@/components/services/CatalogServiceLanding";

export const generateMetadata = () => catalogServiceMetadata("apostille_birth");

export default function ApostilleBirthPage() {
  return <CatalogServiceByTypePage serviceType="apostille_birth" />;
}
