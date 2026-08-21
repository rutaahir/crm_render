import {
  CatalogServiceByTypePage,
  catalogServiceMetadata,
} from "@/components/services/CatalogServiceLanding";

export const generateMetadata = () => catalogServiceMetadata("oci_link_passport");

export default function OciLinkPassportPage() {
  return <CatalogServiceByTypePage serviceType="oci_link_passport" />;
}
