import {
  CatalogServiceByTypePage,
  catalogServiceMetadata,
} from "@/components/services/CatalogServiceLanding";

export const generateMetadata = () => catalogServiceMetadata("oci_through_spouse");

export default function OciThroughSpousePage() {
  return <CatalogServiceByTypePage serviceType="oci_through_spouse" />;
}
