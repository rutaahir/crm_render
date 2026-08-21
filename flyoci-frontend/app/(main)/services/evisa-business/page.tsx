import {
  CatalogServiceByTypePage,
  catalogServiceMetadata,
} from "@/components/services/CatalogServiceLanding";

export const generateMetadata = () => catalogServiceMetadata("evisa_business");

export default function Page() {
  return <CatalogServiceByTypePage serviceType="evisa_business" />;
}
