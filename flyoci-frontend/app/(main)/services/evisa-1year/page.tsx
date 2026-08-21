import {
  CatalogServiceByTypePage,
  catalogServiceMetadata,
} from "@/components/services/CatalogServiceLanding";

export const generateMetadata = () => catalogServiceMetadata("evisa_1year");

export default function Page() {
  return <CatalogServiceByTypePage serviceType="evisa_1year" />;
}
