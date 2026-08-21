import { HUB_COUNTRIES_FALLBACK } from "@/lib/location-hub";

/** Social profiles from the public footer — used for schema sameAs + Open Graph. */
export const FOOTER_SOCIAL_PROFILES = [
  "https://www.instagram.com/flyoci",
  "https://www.linkedin.com/company/flyoci",
  "https://x.com/flyoci",
  "https://www.youtube.com/@flyoci",
  "https://www.facebook.com/flyoci",
] as const;

export const TWITTER_HANDLE = "@flyoci";

/** Footer service links (name + path) for keywords, sitemap, and JSON-LD. */
export const FOOTER_SERVICE_LINKS: Array<{ name: string; path: string }> = [
  { name: "OCI Card Application", path: "/services/new-oci" },
  { name: "OCI Renewal Application", path: "/services/oci-renewal" },
  { name: "OCI Update", path: "/services/oci-update" },
  { name: "All OCI Services", path: "/services/oci" },
  { name: "Indian Passport Renewal", path: "/services/passport-renewal" },
  { name: "Indian Passport Services", path: "/services/indian-passport" },
  { name: "Indian e-Visa", path: "/services/indian-evisa" },
  { name: "Indian Visa Services", path: "/services/indian-visa" },
  { name: "Apostille Services", path: "/apostille-services" },
  { name: "Marriage certificate Apostille", path: "/services/apostille-marriage" },
  { name: "Birth certificate Apostille", path: "/services/apostille-birth" },
  { name: "Death certificate Apostille", path: "/services/apostille-death" },
  { name: "PAN Card", path: "/services/pan-card" },
  { name: "Other Services", path: "/services/others" },
  { name: "UK passport renewal", path: "/services/uk-passport-renewal" },
  { name: "Morocco or Turkey e-Visa", path: "/services/morocco-turkey-evisa" },
];

export const FOOTER_COMPANY_LINKS: Array<{ name: string; path: string }> = [
  { name: "Home", path: "/" },
  { name: "About Us", path: "/about" },
  { name: "Contact Us", path: "/contact" },
  { name: "Blogs", path: "/blog" },
  { name: "FAQ's", path: "/faqs" },
];

export const FOOTER_RESOURCE_LINKS: Array<{ name: string; path: string }> = [
  { name: "How It Works", path: "/how-it-works" },
  { name: "Pricing", path: "/pricing" },
  { name: "FAQs", path: "/faqs" },
  { name: "Blog", path: "/blog" },
  { name: "Apostille FAQ", path: "/apostille-faq" },
  { name: "USA", path: "/service/usa" },
  { name: "UK", path: "/service/uk" },
  { name: "India", path: "/service/india" },
];

const LOCATION_KEYWORD_PREFIXES = [
  "OCI",
  "OCI card",
  "Indian e-Visa",
  "Indian passport renewal",
  "apostille",
  "Indian consular services",
  "NRI services",
];

function uniqueKeywords(values: Array<string | null | undefined>): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const value of values) {
    const next = (value || "").replace(/\s+/g, " ").trim();
    if (!next) continue;
    const key = next.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(next);
  }
  return out;
}

export const FOOTER_SERVICE_KEYWORDS = uniqueKeywords(
  FOOTER_SERVICE_LINKS.flatMap((item) => [
    item.name,
    `${item.name} UK`,
    `${item.name} US`,
    `${item.name} for NRIs`,
    `FlyOCI ${item.name}`,
  ]),
);

export const FOOTER_RESOURCE_KEYWORDS = uniqueKeywords([
  ...FOOTER_COMPANY_LINKS.map((item) => item.name),
  ...FOOTER_RESOURCE_LINKS.map((item) => item.name),
  "How It Works OCI",
  "FlyOCI pricing",
  "Track application FlyOCI",
  "Apostille FAQ UK",
  "OCI services USA",
  "OCI services UK",
  "OCI services India",
  "Indian consular services USA",
  "Indian consular services UK",
  "Indian consular services India",
]);

export const FOOTER_LOCATION_KEYWORDS = uniqueKeywords(
  HUB_COUNTRIES_FALLBACK.flatMap((country) => [
    country.name,
    ...LOCATION_KEYWORD_PREFIXES.flatMap((prefix) => [
      `${prefix} ${country.name}`,
      `${prefix} in ${country.name}`,
      `${country.name} ${prefix}`,
    ]),
    ...country.cities.flatMap((city) =>
      LOCATION_KEYWORD_PREFIXES.flatMap((prefix) => [
        `${prefix} ${city.name}`,
        `${prefix} in ${city.name}`,
        `${city.name} ${prefix}`,
      ]),
    ),
  ]),
);

export const FOOTER_HUB_PATHS: Array<{ path: string; priority: number }> = [
  ...HUB_COUNTRIES_FALLBACK.map((country) => ({
    path: `/service/${country.slug}`,
    priority: 0.8,
  })),
  ...HUB_COUNTRIES_FALLBACK.flatMap((country) =>
    country.cities.map((city) => ({
      path: `/service/${country.slug}/${city.slug}`,
      priority: 0.7,
    })),
  ),
];

export const FOOTER_AREA_SERVED = HUB_COUNTRIES_FALLBACK.map((country) => country.name);

export const FOOTER_KNOWS_ABOUT = uniqueKeywords([
  "OCI card application",
  "New OCI card",
  "OCI renewal",
  "OCI update",
  "OCI transfer to new passport",
  "Indian e-Visa",
  "1 year Indian e-Visa",
  "5 year Indian e-Visa",
  "Indian visa services",
  "Indian passport renewal",
  "Indian passport services",
  "Apostille services",
  "Birth certificate apostille",
  "Marriage certificate apostille",
  "Death certificate apostille",
  "PAN card for NRIs",
  "UK passport renewal",
  "Morocco e-Visa",
  "Turkey e-Visa",
  "Indian consular services",
  "NRI documentation",
  "VFS Global OCI help",
]);

/** All footer-derived SEO / digital-marketing keywords. */
export const FOOTER_SEO_KEYWORDS = uniqueKeywords([
  ...FOOTER_SERVICE_KEYWORDS,
  ...FOOTER_RESOURCE_KEYWORDS,
  ...FOOTER_LOCATION_KEYWORDS,
  ...FOOTER_KNOWS_ABOUT,
  "FlyOCI",
  "Overseas Citizen of India",
  "NRI OCI application",
  "best OCI service UK",
  "OCI application help UK",
  "OCI application help USA",
  "independent OCI consultancy",
  "Indian consular services for NRIs",
]);
