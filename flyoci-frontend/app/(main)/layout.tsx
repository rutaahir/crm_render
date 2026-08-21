import { Navbar } from "@/components/Navbar";
import { Footer } from "@/components/Footer";
import { CookieBanner } from "@/components/CookieBanner";
import PageTransition from "@/components/PageTransition";
import { AdminSessionRedirectGuard } from "@/components/console/AdminSessionRedirectGuard";
import { PageVisitTracker } from "@/components/PageVisitTracker";
import { SiteJsonLd } from "@/components/seo/SiteJsonLd";
import { MarketingTags } from "@/components/seo/MarketingTags";
import { SiteFloatingMenu } from "@/components/SiteFloatingMenu";
import { HomeFixedEarthBackground } from "@/components/home/HomeFixedEarthBackground";

export default function MainLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <div className="relative min-h-[100svh] flex flex-col">
      <HomeFixedEarthBackground />
      <SiteJsonLd />
      <MarketingTags />
      <AdminSessionRedirectGuard />
      <PageVisitTracker />
      <div className="relative z-10 flex min-h-[100svh] flex-1 flex-col">
        <Navbar />
        <PageTransition>{children}</PageTransition>
        <Footer />
        <SiteFloatingMenu />
      </div>
      {/* <CookieBanner /> */}
    </div>
  );
}
