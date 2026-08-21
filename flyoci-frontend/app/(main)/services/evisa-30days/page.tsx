import {
  CatalogServiceByTypePage,
  catalogServiceMetadata,
} from "@/components/services/CatalogServiceLanding";

export const generateMetadata = () => catalogServiceMetadata("evisa_30days");

export default function Page() {
  return <CatalogServiceByTypePage serviceType="evisa_30days" />;
}
