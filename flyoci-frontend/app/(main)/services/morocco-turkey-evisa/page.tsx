import {
  CatalogServiceByTypePage,
  catalogServiceMetadata,
} from "@/components/services/CatalogServiceLanding";

export const generateMetadata = () => catalogServiceMetadata("morocco_turkey_evisa");

export default function MoroccoTurkeyEvisaPage() {
  return <CatalogServiceByTypePage serviceType="morocco_turkey_evisa" />;
}
