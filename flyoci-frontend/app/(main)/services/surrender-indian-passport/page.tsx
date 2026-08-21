import {
  CatalogServiceByTypePage,
  catalogServiceMetadata,
} from "@/components/services/CatalogServiceLanding";

export const generateMetadata = () => catalogServiceMetadata("surrender_indian_passport");

export default function Page() {
  return <CatalogServiceByTypePage serviceType="surrender_indian_passport" />;
}
