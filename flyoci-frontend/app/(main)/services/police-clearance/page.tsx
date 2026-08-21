import {
  CatalogServiceByTypePage,
  catalogServiceMetadata,
} from "@/components/services/CatalogServiceLanding";

export const generateMetadata = () => catalogServiceMetadata("police_clearance");

export default function Page() {
  return <CatalogServiceByTypePage serviceType="police_clearance" />;
}
