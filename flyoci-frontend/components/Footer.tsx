"use client";

import Image from "next/image";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { Facebook, Instagram, Linkedin, Twitter, Youtube } from "lucide-react";
import { getHubCountries, type HubCountrySummary } from "@/lib/api";
import { usePublicPricing } from "@/hooks/usePublicPricing";
import { groupServicesByCategory } from "@/lib/service-categories";
import { HUB_COUNTRIES_FALLBACK } from "@/lib/location-hub";

const COMPANY_LINKS = [
  { name: "Home", href: "/" },
  { name: "About Us", href: "/about" },
  { name: "Contact Us", href: "/contact" },
  { name: "Blogs", href: "/blog" },
  { name: "FAQ's", href: "/faqs" },
  { name: "Sitemap", href: "/sitemap.xml" },
];

const RESOURCE_LINKS = [
  { name: "How It Works", href: "/how-it-works" },
  { name: "Pricing", href: "/pricing" },
  { name: "FAQs", href: "/faqs" },
  { name: "Blog", href: "/blog" },
  { name: "Track Application", href: "/dashboard" },
  { name: "Apostille FAQ", href: "/apostille-faq" },
  { name: "USA", href: "/service/usa" },
  { name: "UK", href: "/service/uk" },
  { name: "India", href: "/service/india" },
];

const FALLBACK_SERVICE_GROUPS: Array<{ title: string; items: { name: string; href: string }[] }> = [
  {
    title: "OCI Card",
    items: [
      { name: "OCI Card Application", href: "/services/new-oci" },
      { name: "OCI Renewal Application", href: "/services/oci-renewal" },
      { name: "OCI Update", href: "/services/oci-update" },
      { name: "All OCI Services", href: "/services/oci" },
    ],
  },
  {
    title: "Passport Services",
    items: [
      { name: "Indian Passport Renewal", href: "/services/passport-renewal" },
      { name: "Indian Passport Services", href: "/services/indian-passport" },
    ],
  },
  {
    title: "Indian Visa & Consular",
    items: [
      { name: "Indian e-Visa", href: "/services/indian-evisa" },
      { name: "Indian Visa Services", href: "/services/indian-visa" },
      { name: "Apostille Services", href: "/apostille-services" },
      { name: "Marriage certificate Apostille", href: "/services/apostille-marriage" },
      { name: "Birth certificate Apostille", href: "/services/apostille-birth" },
      { name: "Death certificate Apostille", href: "/services/apostille-death" },
      { name: "PAN Card", href: "/services/pan-card" },
      { name: "Other Services", href: "/services/others" },
    ],
  },
];

const SOCIAL_LINKS = [
  { name: "Instagram", href: "https://www.instagram.com/flyoci", Icon: Instagram },
  { name: "LinkedIn", href: "https://www.linkedin.com/company/flyoci", Icon: Linkedin },
  { name: "X", href: "https://x.com/flyoci", Icon: Twitter },
  { name: "YouTube", href: "https://www.youtube.com/@flyoci", Icon: Youtube },
  { name: "Facebook", href: "https://www.facebook.com/flyoci", Icon: Facebook },
] as const;

const FALLBACK_COUNTRIES: HubCountrySummary[] = HUB_COUNTRIES_FALLBACK.map((c, index) => ({
  id: index + 1,
  name: c.name,
  slug: c.slug,
  currency_code: "",
  currency_symbol: "",
  cities: c.cities.map((city, cityIndex) => ({
    id: cityIndex + 1,
    name: city.name,
    slug: city.slug,
  })),
}));

function FooterTextLink({ href, children }: { href: string; children: React.ReactNode }) {
  const className = "text-[13px] leading-6 text-white/80 transition-colors hover:text-white";
  if (href.startsWith("http") || href.endsWith(".xml")) {
    return (
      <a href={href} className={className} {...(href.startsWith("http") ? { target: "_blank", rel: "noopener noreferrer" } : {})}>
        {children}
      </a>
    );
  }
  return (
    <Link href={href} className={className}>
      {children}
    </Link>
  );
}

function SectionRule({ children }: { children: React.ReactNode }) {
  return <div className="border-t border-white/20 pt-7">{children}</div>;
}

function LinkGrid({
  items,
  columns = "grid-cols-2 sm:grid-cols-3 lg:grid-cols-4",
}: {
  items: { name: string; href: string }[];
  columns?: string;
}) {
  if (!items.length) return null;
  return (
    <div className={`grid gap-x-6 gap-y-1 ${columns}`}>
      {items.map((item) => (
        <FooterTextLink key={`${item.href}-${item.name}`} href={item.href}>
          {item.name}
        </FooterTextLink>
      ))}
    </div>
  );
}

function sortCountries(countries: HubCountrySummary[]) {
  return countries
    .filter((c) => c.is_active !== false)
    .slice()
    .sort((a, b) => {
      const ao = typeof a.display_order === "number" ? a.display_order : 999;
      const bo = typeof b.display_order === "number" ? b.display_order : 999;
      if (ao !== bo) return ao - bo;
      return String(a.name).localeCompare(String(b.name));
    });
}

function FooterShine() {
  return (
    <div aria-hidden className="pointer-events-none absolute inset-0 overflow-hidden">
      <div
        className="absolute -right-1/4 -top-1/3 h-[140%] w-[80%] rotate-[-28deg]"
        style={{
          background:
            "linear-gradient(90deg, transparent 0%, rgba(180,210,255,0.10) 38%, rgba(255,255,255,0.22) 50%, rgba(180,210,255,0.08) 62%, transparent 100%)",
        }}
      />
    </div>
  );
}

export function Footer({ compact = false }: { compact?: boolean }) {
  const pathname = usePathname() || "";
  if (pathname.startsWith("/auth")) {
    return null;
  }

  const isDashboard = pathname.startsWith("/dashboard");
  const useCompact = compact || isDashboard;
  const { services } = usePublicPricing();
  const [countries, setCountries] = useState<HubCountrySummary[]>(FALLBACK_COUNTRIES);

  useEffect(() => {
    if (useCompact) return;
    let cancelled = false;
    getHubCountries()
      .then((rows) => {
        if (cancelled) return;
        setCountries(rows.length ? rows : FALLBACK_COUNTRIES);
      })
      .catch(() => {
        if (!cancelled) setCountries(FALLBACK_COUNTRIES);
      });
    return () => {
      cancelled = true;
    };
  }, [useCompact]);

  const serviceGroups = useMemo(() => {
    const grouped = groupServicesByCategory(services).filter((group) => group.services.length > 0);
    if (!grouped.length) return FALLBACK_SERVICE_GROUPS;
    return grouped.map((group) => ({
      title: group.title,
      items: group.services.map((service) => ({
        name: service.name,
        href: service.href || group.href,
      })),
    }));
  }, [services]);

  const countryRows = useMemo(() => sortCountries(countries), [countries]);
  const cityGroups = useMemo(
    () =>
      countryRows
        .map((country) => ({
          ...country,
          cities: (country.cities || []).filter((city) => city.is_active !== false),
        }))
        .filter((country) => country.cities.length > 0),
    [countryRows],
  );

  if (useCompact) {
    return (
      <footer className="relative z-10 isolate overflow-hidden bg-[#0A1628] text-white">
        <FooterShine />
        <div className="relative px-5 py-6 sm:px-8">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <Link href="/" className="inline-flex rounded-md bg-white px-2 py-1.5">
              <Image src="/logo.png" alt="FlyOCI" width={120} height={48} className="h-8 w-auto" />
            </Link>
            <div className="flex flex-wrap gap-x-5 gap-y-1">
              {COMPANY_LINKS.slice(0, 5).map((link) => (
                <FooterTextLink key={link.href} href={link.href}>
                  {link.name}
                </FooterTextLink>
              ))}
            </div>
          </div>
          <p className="mt-4 text-[12px] leading-relaxed text-white/50">
            FlyOCI is an independent private consultancy — not affiliated with the Government of India. © {new Date().getFullYear()} FlyOCI.
          </p>
        </div>
      </footer>
    );
  }

  return (
    <footer className="relative z-10 isolate overflow-hidden bg-[#0A1628] text-white">
      <FooterShine />
      <div className="relative mx-auto w-full max-w-[1440px] px-5 py-12 sm:px-8 lg:px-10 xl:px-12">
        <div className="grid gap-10 lg:grid-cols-[220px_minmax(0,1fr)] lg:gap-14 xl:grid-cols-[240px_minmax(0,1fr)]">
          <aside className="space-y-8 lg:pt-1">
            <div>
              <Link href="/" className="inline-flex rounded-md bg-white px-2.5 py-2">
                <Image src="/logo.png" alt="FlyOCI" width={140} height={60} className="h-10 w-auto" priority />
              </Link>
              <p className="mt-5 text-[13px] leading-relaxed text-white/70">
                FlyOCI is your one-stop solution for OCI Card Application &amp; Indian Consular Services for NRIs.
              </p>
            </div>

            <div>
              <h2 className="text-[15px] font-semibold text-white">Follow us</h2>
              <div className="mt-3 flex flex-wrap gap-2">
                {SOCIAL_LINKS.map(({ name, href, Icon }) => (
                  <a
                    key={name}
                    href={href}
                    target="_blank"
                    rel="me noopener noreferrer"
                    aria-label={name}
                    className="inline-flex h-9 w-9 items-center justify-center rounded-[6px] bg-[#1C69DD] text-white transition hover:bg-[#1558c0]"
                  >
                    <Icon className="h-4 w-4" />
                  </a>
                ))}
              </div>
            </div>

            <div>
              <h2 className="text-[15px] font-semibold text-white">Company</h2>
              <nav className="mt-3 flex flex-col gap-1.5">
                {COMPANY_LINKS.map((link) => (
                  <FooterTextLink key={link.href} href={link.href}>
                    {link.name}
                  </FooterTextLink>
                ))}
              </nav>
            </div>
          </aside>

          <div className="min-w-0 space-y-7">
            <section>
              <h2 className="text-[17px] font-bold text-white">Services</h2>
              <div className="mt-5 space-y-6">
                {serviceGroups.map((group) => (
                  <div key={group.title}>
                    <h3 className="mb-2.5 text-[13px] font-semibold text-white">{group.title}</h3>
                    <LinkGrid items={group.items} />
                  </div>
                ))}
              </div>
            </section>

            <SectionRule>
              <h2 className="text-[17px] font-bold text-white">Resources</h2>
              <div className="mt-4">
                <LinkGrid items={RESOURCE_LINKS} />
              </div>
            </SectionRule>

            {countryRows.length > 0 ? (
              <SectionRule>
                <h2 className="text-[17px] font-bold text-white">Countries We Serve</h2>
                <div className="mt-4">
                  <LinkGrid
                    columns="grid-cols-2 sm:grid-cols-3 lg:grid-cols-5"
                    items={countryRows.map((country) => ({
                      name: country.name,
                      href: `/service/${country.slug}`,
                    }))}
                  />
                </div>
              </SectionRule>
            ) : null}

            {cityGroups.length > 0 ? (
              <SectionRule>
                <h2 className="text-[17px] font-bold text-white">Cities We Serve</h2>
                <div className="mt-5 space-y-0">
                  {cityGroups.map((country) => (
                    <div key={country.slug} className="border-t border-white/15 py-5 first:border-t-0 first:pt-0">
                      <h3 className="mb-3 text-[13px] font-semibold text-white">{country.name}</h3>
                      <LinkGrid
                        columns="grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5"
                        items={country.cities.map((city) => ({
                          name: city.name,
                          href: `/service/${country.slug}/${city.slug}`,
                        }))}
                      />
                    </div>
                  ))}
                </div>
              </SectionRule>
            ) : null}

            <SectionRule>
              <p className="text-[13px] leading-relaxed text-white/75">
                FlyOCI is your one-stop solution for OCI, Indian e-Visa, apostille and Indian passport support. You can
                count on us for a new OCI application, OCI renewal or update, Indian e-Visa filing, apostille legalisation,
                or Indian passport renewal assistance.
              </p>
              <p className="mt-4 text-[12px] leading-relaxed text-white/55">
                FlyOCI is a private consultancy not affiliated with the Indian government. We do not issue or facilitate
                the issuance of passports or OCI cards. Services are limited to document assistance only. Government fees
                are paid separately to the respective authorities.
              </p>
              <div className="mt-5 flex flex-wrap gap-x-5 gap-y-1 text-[12px] text-white/50">
                <Link href="/terms-and-conditions" className="hover:text-white">
                  Terms
                </Link>
                <Link href="/privacy-policy" className="hover:text-white">
                  Privacy
                </Link>
                <Link href="/refund-policy" className="hover:text-white">
                  Refunds
                </Link>
                <Link href="/disclaimer" className="hover:text-white">
                  Disclaimer
                </Link>
                <Link href="/cookies" className="hover:text-white">
                  Cookies
                </Link>
                <span>© {new Date().getFullYear()} FlyOCI. All rights reserved.</span>
              </div>
            </SectionRule>
          </div>
        </div>
      </div>
    </footer>
  );
}
