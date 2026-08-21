import {
  CatalogServiceByTypePage,
  catalogServiceMetadata,
} from "@/components/services/CatalogServiceLanding";

export const generateMetadata = () => catalogServiceMetadata("passport_services");

export default function Page() {
  return <CatalogServiceByTypePage serviceType="passport_services" />;
}
