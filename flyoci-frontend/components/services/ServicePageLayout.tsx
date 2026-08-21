import { FaqJsonLd } from "@/components/seo/FaqJsonLd";
import {
  ServicePageLayoutView,
  type ServicePageLayoutProps,
} from "@/components/services/ServicePageLayoutView";
import { loadServicePageExtras } from "@/lib/service-page-content";

export type {
  PricingLine,
  ServiceHighlight,
  ServicePageLayoutProps,
  ServiceStat,
} from "@/components/services/ServicePageLayoutView";

export async function ServicePageLayout(props: ServicePageLayoutProps) {
  const extras = await loadServicePageExtras({
    serviceType: props.serviceType,
    extraServiceTypes: props.documentServiceTypes,
    serviceName: props.title,
  });
  const docs = props.requiredDocs?.length ? props.requiredDocs : extras.docs;
  const faqs = props.faqs?.length ? props.faqs : extras.faqs;

  return (
    <>
      <FaqJsonLd items={faqs} />
      <ServicePageLayoutView {...props} requiredDocs={docs} faqs={faqs} />
    </>
  );
}
