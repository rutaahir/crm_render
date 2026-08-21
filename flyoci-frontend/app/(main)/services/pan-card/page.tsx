import {
  CatalogServiceByTypePage,
  catalogServiceMetadata,
} from "@/components/services/CatalogServiceLanding";

export const generateMetadata = () => catalogServiceMetadata("pan_card");

export default function PanCardPage() {
  return <CatalogServiceByTypePage serviceType="pan_card" />;
}
