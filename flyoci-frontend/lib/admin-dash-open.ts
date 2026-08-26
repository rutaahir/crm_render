import {
  adminDashboardOpenHref,
  isDashboardEmbedRoute,
} from "@/components/console/DashboardEmbedPanel";
import { titleForAdminPath } from "@/components/console/AdminPageChromeContext";

export { adminDashboardOpenHref, isDashboardEmbedRoute };

export function labelForAdminHref(href: string): string {
  return titleForAdminPath(href.split("?")[0] || href);
}

export function stayOnDashboardHref(href: string, home = "/admin"): string {
  return adminDashboardOpenHref(href, home);
}
