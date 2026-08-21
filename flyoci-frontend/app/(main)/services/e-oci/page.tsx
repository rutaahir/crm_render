import {
  CatalogServiceByTypePage,
  catalogServiceMetadata,
} from "@/components/services/CatalogServiceLanding";

export const generateMetadata = () => catalogServiceMetadata("e_oci");

export default function EOciPage() {
  return <CatalogServiceByTypePage serviceType="e_oci" />;
}
