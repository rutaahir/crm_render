import {
  FOOTER_AREA_SERVED,
  FOOTER_COMPANY_LINKS,
  FOOTER_KNOWS_ABOUT,
  FOOTER_RESOURCE_LINKS,
  FOOTER_SERVICE_LINKS,
  FOOTER_SOCIAL_PROFILES,
} from "@/lib/footer-seo";
import { SITE_NAME, SITE_TAGLINE, SITE_URL, absoluteUrl } from "@/lib/seo";

const organizationJsonLd = {
  "@context": "https://schema.org",
  "@type": ["Organization", "ProfessionalService"],
  name: SITE_NAME,
  url: SITE_URL,
  logo: absoluteUrl("/logo.png"),
  image: absoluteUrl("/logo.png"),
  description: SITE_TAGLINE,
  slogan: SITE_TAGLINE,
  brand: SITE_NAME,
  priceRange: "££",
  areaServed: FOOTER_AREA_SERVED.map((name) => ({ "@type": "Country", name })),
  knowsAbout: FOOTER_KNOWS_ABOUT,
  sameAs: [...FOOTER_SOCIAL_PROFILES],
  contactPoint: [
    {
      "@type": "ContactPoint",
      contactType: "customer support",
      url: absoluteUrl("/contact"),
      availableLanguage: ["English"],
      areaServed: FOOTER_AREA_SERVED,
    },
  ],
  makesOffer: FOOTER_SERVICE_LINKS.map((item) => ({
    "@type": "Offer",
    itemOffered: {
      "@type": "Service",
      name: item.name,
      url: absoluteUrl(item.path),
      provider: { "@type": "Organization", name: SITE_NAME },
    },
  })),
};

const websiteJsonLd = {
  "@context": "https://schema.org",
  "@type": "WebSite",
  name: SITE_NAME,
  url: SITE_URL,
  description: SITE_TAGLINE,
  inLanguage: "en-GB",
  publisher: {
    "@type": "Organization",
    name: SITE_NAME,
    url: SITE_URL,
  },
  potentialAction: {
    "@type": "SearchAction",
    target: `${SITE_URL}/services?q={search_term_string}`,
    "query-input": "required name=search_term_string",
  },
};

const servicesJsonLd = {
  "@context": "https://schema.org",
  "@type": "ItemList",
  name: `${SITE_NAME} Services`,
  itemListElement: FOOTER_SERVICE_LINKS.map((item, index) => ({
    "@type": "ListItem",
    position: index + 1,
    name: item.name,
    url: absoluteUrl(item.path),
  })),
};

const footerNavJsonLd = {
  "@context": "https://schema.org",
  "@type": "ItemList",
  name: `${SITE_NAME} Footer`,
  itemListElement: [...FOOTER_COMPANY_LINKS, ...FOOTER_RESOURCE_LINKS, ...FOOTER_SERVICE_LINKS].map(
    (item, index) => ({
      "@type": "SiteNavigationElement",
      position: index + 1,
      name: item.name,
      url: absoluteUrl(item.path),
    }),
  ),
};

export function SiteJsonLd() {
  const blocks = [
    { key: "organization", data: organizationJsonLd },
    { key: "website", data: websiteJsonLd },
    { key: "services", data: servicesJsonLd },
    { key: "footer-nav", data: footerNavJsonLd },
  ];

  return (
    <>
      {blocks.map((block) => (
        <script
          key={block.key}
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(block.data) }}
        />
      ))}
    </>
  );
}
