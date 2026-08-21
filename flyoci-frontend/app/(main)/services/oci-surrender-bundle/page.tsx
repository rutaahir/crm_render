import {
  CatalogServiceByTypePage,
  catalogServiceMetadata,
} from "@/components/services/CatalogServiceLanding";

export const generateMetadata = () => catalogServiceMetadata("oci_surrender_bundle");

export default function OciSurrenderBundlePage() {
  return <CatalogServiceByTypePage serviceType="oci_surrender_bundle" />;
}
