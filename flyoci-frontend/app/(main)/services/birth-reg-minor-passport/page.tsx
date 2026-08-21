import {
  CatalogServiceByTypePage,
  catalogServiceMetadata,
} from "@/components/services/CatalogServiceLanding";

export const generateMetadata = () => catalogServiceMetadata("birth_reg_minor_passport");

export default function Page() {
  return <CatalogServiceByTypePage serviceType="birth_reg_minor_passport" />;
}
