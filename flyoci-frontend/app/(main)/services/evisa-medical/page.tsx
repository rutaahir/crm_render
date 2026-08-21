import {
  CatalogServiceByTypePage,
  catalogServiceMetadata,
} from "@/components/services/CatalogServiceLanding";

export const generateMetadata = () => catalogServiceMetadata("evisa_medical");

export default function Page() {
  return <CatalogServiceByTypePage serviceType="evisa_medical" />;
}
