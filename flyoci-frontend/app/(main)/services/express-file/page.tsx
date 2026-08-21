import {
  CatalogServiceByTypePage,
  catalogServiceMetadata,
} from "@/components/services/CatalogServiceLanding";

export const generateMetadata = () => catalogServiceMetadata("express_file");

export default function ExpressFilePage() {
  return <CatalogServiceByTypePage serviceType="express_file" />;
}
