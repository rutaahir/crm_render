import {
  CatalogServiceByTypePage,
  catalogServiceMetadata,
} from "@/components/services/CatalogServiceLanding";

export const generateMetadata = () => catalogServiceMetadata("uk_passport_renewal");

export default function UkPassportRenewalPage() {
  return <CatalogServiceByTypePage serviceType="uk_passport_renewal" />;
}
