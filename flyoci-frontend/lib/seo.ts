import type { Metadata } from "next";
import {
  FOOTER_SEO_KEYWORDS,
  FOOTER_SOCIAL_PROFILES,
  TWITTER_HANDLE,
} from "@/lib/footer-seo";

export const SITE_NAME = "FlyOCI";
export const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL || "https://flyoci.com").replace(/\/$/, "");
export const SITE_TAGLINE = "OCI, Indian e-Visa, Apostille & Passport Services for UK & US Residents";
export const DEFAULT_OG_IMAGE = "/logo.png";

const CORE_KEYWORDS = [
  "FlyOCI",
  "flyoci",
  "flyoci.com",
  "OCI card UK",
  "OCI card US",
  "OCI application UK",
  "OCI application help",
  "OCI renewal UK",
  "OCI transfer new passport",
  "new OCI card",
  "OCI update gratis",
  "Indian e-Visa UK",
  "Indian e-Visa US",
  "India e visa application",
  "Indian e visa online",
  "OCI evisa",
  "OCI apostille",
  "apostille OCI documents",
  "Indian passport renewal UK",
  "Indian passport renewal US",
  "apostille services UK",
  "apostille India documents",
  "document apostille UK",
  "birth certificate apostille UK",
  "Indian visa services",
  "VFS OCI help",
  "Overseas Citizen of India",
  "OCI card application service",
  "Indian consulate document help",
];

/** Brand keywords plus every footer service, resource, country and city tag. */
export const DEFAULT_KEYWORDS = [...new Set([...CORE_KEYWORDS, ...FOOTER_SEO_KEYWORDS])];

function marketingOtherTags(description: string): Record<string, string> {
  const tags: Record<string, string> = {
    classification: "OCI, Indian e-Visa, apostille, Indian passport, NRI consular services",
    subject: SITE_TAGLINE,
    abstract: description,
    topic: "OCI card, Indian e-Visa, apostille, passport renewal, NRI documentation",
    coverage: "United Kingdom, United States, India, Canada, Australia, UAE, Singapore, Europe",
    distribution: "global",
    rating: "general",
    "revisit-after": "7 days",
    "geo.region": "GB",
    "geo.placename": "United Kingdom",
    language: "en-GB",
    "og:see_also": FOOTER_SOCIAL_PROFILES.join(", "),
  };
  const googleSiteVerification = (process.env.NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION || "").trim();
  const bingVerification = (process.env.NEXT_PUBLIC_BING_SITE_VERIFICATION || "").trim();
  const fbAppId = (process.env.NEXT_PUBLIC_FB_APP_ID || "").trim();
  const fbPageId = (process.env.NEXT_PUBLIC_FB_PAGE_ID || "").trim();
  if (fbAppId) tags["fb:app_id"] = fbAppId;
  if (fbPageId) tags["fb:pages"] = fbPageId;
  if (googleSiteVerification) tags["google-site-verification"] = googleSiteVerification;
  if (bingVerification) tags["msvalidate.01"] = bingVerification;
  return tags;
}

export type PageSeoConfig = {
  title: string;
  description: string;
  path: string;
  keywords?: string[];
  noIndex?: boolean;
};

export function absoluteUrl(path: string = "/"): string {
  if (!path || path === "/") return SITE_URL;
  return `${SITE_URL}${path.startsWith("/") ? path : `/${path}`}`;
}

export function buildPageMetadata(config: PageSeoConfig): Metadata {
  const title = config.title.includes(SITE_NAME) ? config.title : `${config.title} | ${SITE_NAME}`;
  const url = absoluteUrl(config.path);
  const keywords = [...new Set([...(config.keywords || []), ...DEFAULT_KEYWORDS])];
  const ogImage = absoluteUrl(DEFAULT_OG_IMAGE);

  return {
    title,
    description: config.description,
    keywords,
    alternates: {
      canonical: url,
      languages: {
        "en-GB": url,
        "en-US": url,
        "x-default": url,
      },
    },
    openGraph: {
      title,
      description: config.description,
      url,
      siteName: SITE_NAME,
      locale: "en_GB",
      alternateLocale: ["en_US"],
      type: "website",
      images: [
        {
          url: ogImage,
          width: 1200,
          height: 630,
          alt: `${SITE_NAME} — ${SITE_TAGLINE}`,
        },
      ],
    },
    twitter: {
      card: "summary_large_image",
      site: TWITTER_HANDLE,
      creator: TWITTER_HANDLE,
      title,
      description: config.description,
      images: [ogImage],
    },
    robots: config.noIndex
      ? { index: false, follow: false }
      : {
          index: true,
          follow: true,
          googleBot: {
            index: true,
            follow: true,
            "max-image-preview": "large",
            "max-snippet": -1,
            "max-video-preview": -1,
          },
        },
    other: marketingOtherTags(config.description),
  };
}

export const rootMetadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: {
    default: `${SITE_NAME} | ${SITE_TAGLINE}`,
    template: `%s | ${SITE_NAME}`,
  },
  description:
    "FlyOCI helps UK and US residents with OCI card applications, OCI renewal, Indian e-Visa, apostille services, and passport renewal. Independent guidance — not a government website.",
  keywords: DEFAULT_KEYWORDS,
  applicationName: SITE_NAME,
  authors: [{ name: SITE_NAME, url: SITE_URL }],
  creator: SITE_NAME,
  publisher: SITE_NAME,
  category: "Immigration & Visa Services",
  referrer: "origin-when-cross-origin",
  formatDetection: {
    email: false,
    address: false,
    telephone: false,
  },
  icons: {
    icon: [
      { url: "/favicon.ico", sizes: "any" },
      { url: "/icon.png", type: "image/png", sizes: "192x192" },
    ],
    shortcut: "/favicon.ico",
    apple: [{ url: "/apple-icon.png", type: "image/png", sizes: "180x180" }],
  },
  alternates: {
    canonical: SITE_URL,
    languages: {
      "en-GB": SITE_URL,
      "en-US": SITE_URL,
      "x-default": SITE_URL,
    },
  },
  openGraph: {
    type: "website",
    locale: "en_GB",
    alternateLocale: ["en_US"],
    url: SITE_URL,
    siteName: SITE_NAME,
    title: `${SITE_NAME} | ${SITE_TAGLINE}`,
    description:
      "Expert OCI, Indian e-Visa, apostille and passport support for UK & US residents. Form filling and end-to-end application guidance.",
    images: [{ url: DEFAULT_OG_IMAGE, width: 1200, height: 630, alt: SITE_NAME }],
  },
  twitter: {
    card: "summary_large_image",
    site: TWITTER_HANDLE,
    creator: TWITTER_HANDLE,
    title: `${SITE_NAME} | OCI, e-Visa & Apostille Services`,
    description: "OCI, Indian e-Visa, apostille & passport services for UK & US residents.",
    images: [DEFAULT_OG_IMAGE],
  },
  robots: {
    index: true,
    follow: true,
    googleBot: {
      index: true,
      follow: true,
      "max-image-preview": "large",
      "max-snippet": -1,
      "max-video-preview": -1,
    },
  },
  verification: {
    google: process.env.NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION || undefined,
    yandex: process.env.NEXT_PUBLIC_YANDEX_VERIFICATION || undefined,
    other: process.env.NEXT_PUBLIC_BING_SITE_VERIFICATION
      ? { "msvalidate.01": process.env.NEXT_PUBLIC_BING_SITE_VERIFICATION }
      : undefined,
  },
  other: marketingOtherTags(
    "FlyOCI helps UK and US residents with OCI card applications, OCI renewal, Indian e-Visa, apostille services, and passport renewal.",
  ),
};
