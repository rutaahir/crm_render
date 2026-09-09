"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { StatCard } from "@/components/ui/console/StatCard";
import {
  ArrowUpDown,
  ArrowUp,
  ArrowDown,
  Users,
  Briefcase,
  IndianRupee,
  Clock,
  SearchCheck,
  Banknote,
  AlertTriangle,
  ShieldCheck,
  RefreshCw,
  ClipboardList,
  CheckCircle2,
  LayoutDashboard,
  X,
  Workflow,
  Activity,
  Layers,
  Plane,
  FolderArchive,
  UserCog,
  Landmark,
  PieChart as PieChartIcon,
  Newspaper,
  Bell,
  Settings,
  Logs,
  ExternalLink,
} from "lucide-react";
import { useSetAdminPageChrome, type AdminPageChromeConfig } from "@/components/console/AdminPageChromeContext";
import { WorkloadView } from "@/components/console/workload/WorkloadView";
import { KanbanView } from "@/components/console/kanban/KanbanView";
import { canEmbedAdminHref, DashboardChromeBridge, DashboardEmbedPanel, adminDashboardOpenHref } from "@/components/console/DashboardEmbedPanel";
import { labelForAdminHref } from "@/lib/admin-dash-open";
import {
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Line,
  Bar,
  ComposedChart,
  PieChart,
  Pie,
  Cell,
  Legend,
} from "recharts";
import { useAdminAuth } from "@/context/AdminAuthContext";
import {
  formatTaskCompletionAttribution,
  formatTaskDisplayStatus,
  formatTaskStatusLabel,
  formatTaskTypeLabel,
  getAdminAlerts,
  getAdminDashboardOverview,
  getStaffPerformanceBadge,
  hasFlyOciConsoleAccess,
  collapseCompletedTasksByCase,
  isOpenCustomerWaitTask,
  isStaffOwnRevenueDashboard,
  listAdminApplications,
  listAdminTasks,
  patchAdminApplication,
  patchAdminTask,
  staffIdsMatch,
  type AdminAlert,
  type AdminApplication,
  type AdminDashboardOverview,
  type AdminTaskItem,
} from "@/lib/admin-auth";
import toast from "react-hot-toast";
import { useRouter, useSearchParams } from "next/navigation";
import { SlideOverPanel } from "@/components/console/kanban/SlideOverPanel";
import { useAdminCaseSlideOver } from "@/components/console/kanban/useAdminCaseSlideOver";
import { subscribeOpenAdminCase } from "@/lib/admin-open-case";
import { compareExpressFirst, isExpressOrUrgentPlan, taskIsExpress } from "@/lib/kanban";
import { ExpressBadge } from "@/components/console/ExpressBadge";

type DashboardKpiKey =
  | "all"
  | "leads"
  | "today"
  | "converted"
  | "revenue"
  | "audit"
  | "avg_ticket"
  | "pending"
  | "alerts";

type AlertSeverityFilter = "critical_plus" | "priority" | "super_critical" | "critical" | "high" | "all";
type AlertStatusFilter = "open" | "acknowledged" | "all";

const ALERT_SEVERITY_ORDER: Record<AdminAlert["severity"], number> = {
  super_critical: 0,
  critical: 1,
  high: 2,
  medium: 3,
  low: 4,
};

function sortAlertsBySeverity(alerts: AdminAlert[]) {
  return [...alerts].sort((a, b) => {
    const severityDiff = ALERT_SEVERITY_ORDER[a.severity] - ALERT_SEVERITY_ORDER[b.severity];
    if (severityDiff !== 0) return severityDiff;
    return new Date(b.last_seen_at || b.first_seen_at || 0).getTime() - new Date(a.last_seen_at || a.first_seen_at || 0).getTime();
  });
}

function alertSeverityLabel(severity: AdminAlert["severity"]) {
  switch (severity) {
    case "super_critical":
      return "Super critical";
    case "critical":
      return "Critical";
    case "high":
      return "High";
    case "medium":
      return "Medium";
    default:
      return "Low";
  }
}

function alertSeverityTone(severity: AdminAlert["severity"]) {
  switch (severity) {
    case "super_critical":
      return "border-[#7F1D1D] bg-[#FEE2E2] text-[#991B1B]";
    case "critical":
      return "border-[#F1A7A0] bg-[#FDECEC] text-[#B42318]";
    case "high":
      return "border-[#F4D89A] bg-[#FFF8E8] text-[#8D5E12]";
    case "medium":
      return "border-[#D9E1EA] bg-[#F5F7FA] text-[#486581]";
    default:
      return "border-[#D9E1EA] bg-white text-[#627D98]";
  }
}

function alertStatusTone(status: AdminAlert["status"]) {
  switch (status) {
    case "open":
      return "border-[#F0D2A8] bg-[#FFF8F1] text-[#9C4F17]";
    case "acknowledged":
      return "border-[#B6E3D8] bg-[#F0FDFA] text-[#0F766E]";
    case "resolved":
      return "border-[#B6E3D8] bg-[#ECFDF5] text-[#047857]";
    default:
      return "border-[#D9E1EA] bg-[#F5F7FA] text-[#627D98]";
  }
}

function isActiveAlertStatus(status: AdminAlert["status"]) {
  return status !== "resolved" && status !== "dismissed";
}

const PAID_STATUSES = new Set([
  "paid",
  "payment_received",
  "completed",
  "dispatched",
  "approved",
  "submitted",
]);

const PENDING_PAY_STATUSES = new Set([
  "payment_pending",
  "pending_quote",
  "quoted",
  "final_submission_pending",
]);

function startOfToday() {
  const d = new Date();
  d.setHours(0, 0, 0, 0);
  return d;
}

function startOfThisMonth() {
  const d = startOfToday();
  d.setDate(1);
  return d;
}

function daysAgo(n: number) {
  const d = startOfToday();
  d.setDate(d.getDate() - n);
  return d;
}

function appCreatedAt(app: AdminApplication) {
  const raw = app.created_at || app.application_date;
  if (!raw) return null;
  const date = new Date(raw);
  return Number.isNaN(date.getTime()) ? null : date;
}

function isPaidApplication(app: AdminApplication) {
  const status = String(app.application_status || "").toLowerCase();
  return (
    Boolean(app.payment_confirmed) ||
    String(app.full_payment_status || "").toLowerCase() === "paid" ||
    PAID_STATUSES.has(status)
  );
}

function formatInr(amount: number) {
  return `₹${Number(amount || 0).toLocaleString("en-IN", {
    maximumFractionDigits: 0,
  })}`;
}

/** What the customer still owes on this case (for Pending pay drill-down). */
function getPendingPaymentDetail(app: AdminApplication): {
  amountPence: number;
  kind: string;
} {
  const amountDue = Math.max(0, Number(app.amount_due_pence || 0));
  const auditFee = Math.max(0, Number(app.audit_fee_pence || 0));
  const auditPaid =
    Boolean(app.audit_fee_paid) ||
    ["paid", "succeeded", "complete"].includes(String(app.audit_payment_status || "").toLowerCase());
  const fullPaid = isPaidApplication(app);
  const quotePence = Math.max(
    0,
    Number(app.quote_amount_pence || 0) || Math.round(Number(app.quoted_fee || 0) * 100),
  );
  const status = String(app.application_status || "").toLowerCase();
  const quoteStatus = String(app.quote_status || "").toLowerCase();

  if (fullPaid) {
    return { amountPence: 0, kind: "Paid" };
  }
  if (amountDue > 0) {
    return { amountPence: amountDue, kind: "Service balance" };
  }
  if (!auditPaid && auditFee > 0) {
    return { amountPence: auditFee, kind: "Audit fee" };
  }
  if (
    quotePence > 0 &&
    (PENDING_PAY_STATUSES.has(status) || ["quoted", "pending_quote"].includes(quoteStatus))
  ) {
    return { amountPence: quotePence, kind: "Quoted fee" };
  }
  return { amountPence: 0, kind: "No amount set" };
}

function matchesDashboardKpi(app: AdminApplication, kpi: DashboardKpiKey) {
  const created = appCreatedAt(app);
  const auditStatus = String(app.audit_payment_status || "").toLowerCase();
  const pending = getPendingPaymentDetail(app);
  const inThisMonth = Boolean(created && created >= startOfThisMonth());

  switch (kpi) {
    case "all":
      return true;
    case "leads":
      return inThisMonth;
    case "today":
      return Boolean(created && created >= startOfToday());
    case "converted":
      return isPaidApplication(app) && inThisMonth;
    case "revenue":
      return isPaidApplication(app) && inThisMonth;
    case "audit":
      return (
        inThisMonth &&
        (auditStatus === "paid" || auditStatus === "succeeded" || auditStatus === "complete")
      );
    case "avg_ticket":
      return isPaidApplication(app) && inThisMonth;
    case "pending":
      // Current outstanding — who still owes (not limited to this month)
      return !isPaidApplication(app) && pending.amountPence > 0;
    default:
      return true;
  }
}

const KPI_LABELS: Record<Exclude<DashboardKpiKey, "all" | "alerts">, string> = {
  leads: "Total Leads (this month)",
  today: "Today's Leads",
  converted: "Converted (this month)",
  revenue: "Revenue (this month)",
  audit: "Audit ₹ (this month)",
  avg_ticket: "Avg ticket (this month)",
  pending: "Pending pay (current)",
};

const KPI_DETAIL_LINKS: Record<Exclude<DashboardKpiKey, "all" | "alerts">, { href: string; label: string }> = {
  leads: { href: "/admin/reports?type=leads", label: "Leads report" },
  today: { href: "/admin/workload", label: "Open workload" },
  converted: { href: "/admin/reports?type=leads", label: "Conversion report" },
  revenue: { href: "/admin/reports?type=revenue", label: "Revenue report" },
  audit: { href: "/admin/reports?type=audit", label: "Audit report" },
  avg_ticket: { href: "/admin/revenue", label: "Revenue page" },
  pending: { href: "/admin/reports?type=pending_payments", label: "Pending report" },
};

type DashTab = "overview" | "cases" | "money" | "ops" | "workload" | "pipeline";

const DASH_TABS: Array<{ id: DashTab; label: string }> = [
  { id: "overview", label: "Overview" },
  { id: "cases", label: "Cases" },
  { id: "workload", label: "Workload" },
  { id: "pipeline", label: "Pipeline" },
  { id: "money", label: "Money" },
  { id: "ops", label: "Ops & setup" },
];

const CONSOLE_LINKS: Array<{
  group: string;
  items: Array<{ href: string; label: string; icon: typeof Workflow; hint: string }>;
}> = [
  {
    group: "Work",
    items: [
      { href: "/admin/kanban", label: "Pipeline", icon: Workflow, hint: "Kanban stages" },
      { href: "/admin/workload", label: "Workload", icon: UserCog, hint: "Staff load" },
      { href: "/admin/my-cases", label: "My cases", icon: ClipboardList, hint: "Assigned work" },
      { href: "/admin/alerts", label: "Alerts", icon: AlertTriangle, hint: "Open issues" },
    ],
  },
  {
    group: "Money",
    items: [
      { href: "/admin/revenue", label: "Revenue", icon: Landmark, hint: "Collections & outstanding" },
      { href: "/admin/reports", label: "Reports", icon: PieChartIcon, hint: "All reports" },
      { href: "/admin/easyfly", label: "EasyFly", icon: Plane, hint: "Bookings" },
    ],
  },
  {
    group: "Team & catalog",
    items: [
      { href: "/admin/team-performance", label: "Performance", icon: Activity, hint: "Accuracy" },
      { href: "/admin/staff", label: "Staff", icon: Briefcase, hint: "People" },
      { href: "/admin/services", label: "Services & Categories", icon: Layers, hint: "Catalog" },
      { href: "/admin/blog", label: "Blog", icon: Newspaper, hint: "Content" },
    ],
  },
  {
    group: "System",
    items: [
      { href: "/admin/docs", label: "Documents", icon: FolderArchive, hint: "Files" },
      { href: "/admin/logs", label: "Logs", icon: Logs, hint: "Audit trail" },
      { href: "/admin/notifications", label: "Notifications", icon: Bell, hint: "Inbox" },
      { href: "/admin/settings", label: "Settings", icon: Settings, hint: "Config" },
    ],
  },
];

export default function ConsoleDashboard() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const openHref = searchParams.get("open");
  const { adminUser, isBootstrapped } = useAdminAuth();
  const [activeKpi, setActiveKpi] = useState<DashboardKpiKey>("all");
  const [pendingServiceFilter, setPendingServiceFilter] = useState<string | null>(null);
  const [dashTab, setDashTab] = useState<DashTab>("overview");
  const [caseStatusFilter, setCaseStatusFilter] = useState<string | null>(null);
  const [staffTaskKpi, setStaffTaskKpi] = useState<"all" | "pending" | "assigned" | "completed">("all");
  const [embeddedPage, setEmbeddedPage] = useState<{ href: string; label: string } | null>(null);
  const [embedChrome, setEmbedChrome] = useState<AdminPageChromeConfig | null>(null);
  const [dashboardData, setDashboardData] = useState<AdminDashboardOverview | null>(null);
  const [adminAlerts, setAdminAlerts] = useState<AdminAlert[]>([]);
  const [alertSeverityFilter, setAlertSeverityFilter] = useState<AlertSeverityFilter>("critical_plus");
  const [alertStatusFilter, setAlertStatusFilter] = useState<AlertStatusFilter>("open");
  const [workloadFocusTab, setWorkloadFocusTab] = useState<string | null>(null);
  const [workloadFocusNonce, setWorkloadFocusNonce] = useState(0);
  const [needHelpTask, setNeedHelpTask] = useState<{
    id: number;
    applicationId: number;
    reference: string;
    notes: string;
  } | null>(null);
  const [needHelpBusy, setNeedHelpBusy] = useState(false);
  const [needHelpMessage, setNeedHelpMessage] = useState("");
  const [sortKey, setSortKey] = useState<"due" | "case" | "customer" | "service" | "task" | "status" | "completedBy" | null>(null);
  const [sortDirection, setSortDirection] = useState<"asc" | "desc">("asc");

  const handleSort = (key: "due" | "case" | "customer" | "service" | "task" | "status" | "completedBy") => {
    if (sortKey === key) {
      setSortDirection(sortDirection === "asc" ? "desc" : "asc");
    } else {
      setSortKey(key);
      setSortDirection("asc");
    }
  };

  const handleEmbedChrome = useCallback((next: AdminPageChromeConfig | null) => {
    setEmbedChrome(next);
  }, []);

  const nativeChildChromeTab = !embeddedPage && (dashTab === "workload" || dashTab === "pipeline");
  const useLiftedChildChrome = Boolean(embeddedPage) || nativeChildChromeTab;

  const openDashTab = useCallback((tab: DashTab) => {
    setActiveKpi("all");
    setPendingServiceFilter(null);
    setEmbeddedPage(null);
    setWorkloadFocusTab(null);
    setDashTab(tab);
    if (tab !== "cases") setCaseStatusFilter(null);
    if (searchParams.get("open")) router.replace("/admin", { scroll: false });
  }, [router, searchParams]);

  // Workload / Pipeline tabs: prefer native in-page views (not generic embed).
  const openNativeDashTab = useCallback((tab: "workload" | "pipeline") => {
    setActiveKpi("all");
    setPendingServiceFilter(null);
    setCaseStatusFilter(null);
    setEmbeddedPage(null);
    setWorkloadFocusTab(null);
    setDashTab(tab);
    if (searchParams.get("open")) router.replace("/admin", { scroll: false });
  }, [router, searchParams]);

  const openAdminInDash = useCallback((href: string, label: string) => {
    setActiveKpi("all");
    setPendingServiceFilter(null);
    setCaseStatusFilter(null);

    const path = href.split("?")[0] || href;
    const query = href.includes("?") ? href.slice(href.indexOf("?") + 1) : "";
    const tabFromQuery = new URLSearchParams(query).get("tab");
    const ownRevenue = isStaffOwnRevenueDashboard(dashboardData, adminUser?.role);

    // Workload / Pipeline: stay on dashboard (native tabs for admins, embed for staff home).
    if (path === "/admin/workload" || path === "/admin/kanban") {
      if (ownRevenue) {
        router.replace(adminDashboardOpenHref(href), { scroll: false });
        return;
      }
      setEmbeddedPage(null);
      if (path === "/admin/workload") {
        setWorkloadFocusTab(tabFromQuery);
        setWorkloadFocusNonce((n) => n + 1);
      } else {
        setWorkloadFocusTab(null);
      }
      setDashTab(path === "/admin/workload" ? "workload" : "pipeline");
      if (searchParams.get("open")) router.replace("/admin", { scroll: false });
      return;
    }
    if (canEmbedAdminHref(href)) {
      router.replace(adminDashboardOpenHref(href), { scroll: false });
      return;
    }
    router.push(adminDashboardOpenHref(href));
  }, [adminUser?.role, dashboardData, router, searchParams]);

  const {
    selectedCase,
    selectedCaseDetails,
    selectedCaseDocuments,
    detailsLoading,
    detailsError,
    documentsLoading,
    documentsError,
    openCaseByApplicationId,
    closeCase,
    handleStageResolved,
    isOpen,
  } = useAdminCaseSlideOver();

  useEffect(() => {
    if (embeddedPage?.href?.split("?")[0] === "/admin/my-cases") return;
    return subscribeOpenAdminCase((detail) => {
      void openCaseByApplicationId(detail.applicationId, {
        reference: detail.reference,
        customer: detail.customer,
      });
    });
  }, [openCaseByApplicationId, embeddedPage?.href]);

  useEffect(() => {
    if (!openHref) {
      setEmbeddedPage(null);
      return;
    }
    setActiveKpi("all");
    setPendingServiceFilter(null);
    setCaseStatusFilter(null);
    setEmbeddedPage({ href: openHref, label: labelForAdminHref(openHref) });
  }, [openHref]);

  useEffect(() => {
    if (!embeddedPage) return;
    document.getElementById("admin-main-scroll")?.scrollTo({ top: 0, behavior: "auto" });
  }, [embeddedPage?.href]);

  const [applications, setApplications] = useState<AdminApplication[]>([]);
  const [taskItems, setTaskItems] = useState<AdminTaskItem[]>([]);
  const [staffBadge, setStaffBadge] = useState<string | null>(null);
  const userRole = adminUser?.role;
  const roleLabelMap: Record<string, string> = {
    admin: "Admin",
    ops_manager: "Operations Manager",
    case_processor: "Case Processor",
    reviewer: "Reviewer",
    support_agent: "Support Agent",
  };
  const roleLabel = userRole ? roleLabelMap[userRole] || userRole : "Staff";
  const isFounderView = userRole === "admin";
  const isOpsView = userRole === "ops_manager";
  const isStaffConsoleRole =
    userRole === "case_processor" || userRole === "reviewer" || userRole === "support_agent";
  const isOwnRevenueDashboard = isStaffOwnRevenueDashboard(dashboardData, userRole);
  const accessScope = adminUser?.access_scope ?? "all";
  const chartColors = ["#009877", "#33A1FD", "#B87333", "#DCE7F3"];
  const [loading, setLoading] = useState(false);
  const [authReady, setAuthReady] = useState(false);
  const loadRequestIdRef = useRef(0);

  const loadDashboard = useCallback(async (options?: { background?: boolean }) => {
    const requestId = ++loadRequestIdRef.current;
    if (!options?.background) {
      setLoading(true);
    }

    try {
      const shouldLoadTasks = isFounderView || isOpsView;
      const shouldLoadAlerts = isFounderView || isOpsView;
      const [payload, appPayload, taskPayload, alertsPayload] = await Promise.all([
        getAdminDashboardOverview(),
        isStaffConsoleRole ? Promise.resolve([] as AdminApplication[]) : listAdminApplications(),
        shouldLoadTasks
          ? listAdminTasks({ limit: 500 })
          : isStaffConsoleRole && adminUser?.id
            ? listAdminTasks({ limit: 100, assignedStaffId: adminUser.id, view: "my_cases" })
            : Promise.resolve([] as AdminTaskItem[]),
        shouldLoadAlerts
          ? getAdminAlerts().catch(() => ({ alerts: [] as AdminAlert[], notifications: [], summary: { open: 0, acknowledged: 0, critical: 0 } }))
          : Promise.resolve(null),
      ]);

      if (requestId !== loadRequestIdRef.current) {
        return;
      }

      setDashboardData(payload);
      setApplications(appPayload);
      if (shouldLoadAlerts && alertsPayload) {
        setAdminAlerts(alertsPayload.alerts ?? []);
      }
      if (shouldLoadTasks || isStaffConsoleRole) {
        setTaskItems(taskPayload);
      }
      if (isStaffConsoleRole) {
        try {
          const badgePayload = await getStaffPerformanceBadge();
          if (requestId === loadRequestIdRef.current) {
            setStaffBadge(badgePayload.badge);
          }
        } catch {
          if (requestId === loadRequestIdRef.current) {
            setStaffBadge(null);
          }
        }
      }
    } catch (error) {
      if (requestId === loadRequestIdRef.current) {
        toast.error(error instanceof Error ? error.message : "Failed to load dashboard overview.");
      }
    } finally {
      if (requestId === loadRequestIdRef.current) {
        setLoading(false);
      }
    }
  }, [adminUser?.id, isFounderView, isOpsView, isStaffConsoleRole]);

  useEffect(() => {
    if (!isBootstrapped || !adminUser) {
      return;
    }

    if (!hasFlyOciConsoleAccess(accessScope)) {
      router.replace("/admin/easyfly");
      return;
    }

    setAuthReady(true);
    void loadDashboard();

    return () => {
      loadRequestIdRef.current += 1;
    };
  }, [isBootstrapped, adminUser?.id, adminUser?.role, accessScope, loadDashboard]);

  const kpiSnapshot = {
    total_leads: dashboardData?.kpi_snapshot?.total_leads ?? 0,
    todays_leads: dashboardData?.kpi_snapshot?.todays_leads ?? 0,
    converted: dashboardData?.kpi_snapshot?.converted ?? 0,
    conversion: dashboardData?.kpi_snapshot?.conversion ?? "0%",
    revenue_today: dashboardData?.kpi_snapshot?.revenue_today ?? 0,
    order_revenue_today: dashboardData?.kpi_snapshot?.order_revenue_today ?? 0,
    audit_revenue_today: dashboardData?.kpi_snapshot?.audit_revenue_today ?? 0,
    full_payment_revenue_today: dashboardData?.kpi_snapshot?.full_payment_revenue_today ?? 0,
    pending_payments: dashboardData?.kpi_snapshot?.pending_payments ?? 0,
    avg_ticket_size: dashboardData?.kpi_snapshot?.avg_ticket_size ?? 0,
  };
  const dailyRevenue = dashboardData?.daily_revenue ?? [];
  const monthlyRevenue = dashboardData?.monthly_revenue ?? [];
  const thisMonthRevenue =
    monthlyRevenue.length > 0 ? Number(monthlyRevenue[monthlyRevenue.length - 1]?.revenue || 0) : 0;
  const serviceRevenueBreakdown = dashboardData?.service_revenue_breakdown ?? [];
  const pipelineOverview = dashboardData?.pipeline_overview ?? [];
  const failedLogins = dashboardData?.failed_logins ?? 0;

  const pendingTaskStatuses = useMemo(() => new Set(["new", "in_progress", "blocked"]), []);

  const formatTaskDeadline = (deadline?: string | null) => {
    if (!deadline) return "No deadline";
    const parsed = new Date(deadline);
    if (Number.isNaN(parsed.getTime())) return "No deadline";
    return parsed.toLocaleString();
  };

  const formatTaskDueShort = (deadline?: string | null) => {
    if (!deadline) return "No due";
    const parsed = new Date(deadline);
    if (Number.isNaN(parsed.getTime())) return "No due";
    const now = new Date();
    const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
    const startDue = new Date(parsed.getFullYear(), parsed.getMonth(), parsed.getDate()).getTime();
    const days = Math.round((startDue - startToday) / 86400000);
    if (days < 0) return `${Math.abs(days)}d overdue`;
    if (days === 0) return "Due today";
    if (days === 1) return "Tomorrow";
    if (days <= 3) return `${days}d left`;
    return parsed.toLocaleDateString(undefined, { day: "2-digit", month: "short" });
  };

  const formatTaskDueTone = (deadline?: string | null) => {
    if (!deadline) return "border-[#D9E1EA] bg-[#F5F7FA] text-[#627D98]";
    const parsed = new Date(deadline);
    if (Number.isNaN(parsed.getTime())) return "border-[#D9E1EA] bg-[#F5F7FA] text-[#627D98]";
    const now = new Date();
    const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
    const startDue = new Date(parsed.getFullYear(), parsed.getMonth(), parsed.getDate()).getTime();
    const days = Math.round((startDue - startToday) / 86400000);
    if (days < 0) return "border-[#F1A7A0] bg-[#FDECEC] text-[#B42318]";
    if (days === 0) return "border-[#F4D89A] bg-[#FFF8E8] text-[#8D5E12]";
    if (days <= 3) return "border-[#FCD34D]/70 bg-[#FEF9C3]/70 text-[#854D0E]";
    return "border-[#D9E1EA] bg-white text-[#486581]";
  };

 

  const healthExtras = useMemo(
    () => ({
      auditSuccess: dashboardData?.health_metrics?.audit_success_ratio ?? "0%",
      avgProcessing: dashboardData?.health_metrics?.avg_processing_time ?? "0h",
      csat: dashboardData?.health_metrics?.customer_satisfaction ?? "0 / 5",
    }),
    [dashboardData],
  );

 const staffWorklist = useMemo(() => {
  return taskItems.map((task) => {
    const app = applications.find((a) => a.reference_number === task.application_reference);
    return {
      id: task.id,
      applicationId: task.application,  // ← confirmed field name from API
      reference: task.application_reference,
      notes: app?.notes || "",
      title: `${task.task_type.replace(/_/g, " ")} - ${task.customer_name || "Customer"}`,
      subtitle: `Status: ${formatTaskStatusLabel(task.status)} • Priority: ${task.priority} • ${task.application_reference}`,
    };
  });
}, [taskItems, applications]);

  const appendTimestampedNote = (base: string, note: string) => {
    const now = new Date().toLocaleString();
    const current = (base || "").trim();
    return current ? `${current}\n[${now}] ${note}` : `[${now}] ${note}`;
  };

const CASE_PANEL_TASK_TYPES = new Set([
  "audit",
  "document_review",
  "form_filling",
  "form_review",
  "submission",
  "delivery_follow_up",
]);

const handleOpenCase = (taskId: number) => {
  const task = taskItems.find((t) => t.id === taskId);
  if (!task?.application) {
    toast.error("Application not found for this task.");
    return;
  }
  void openCaseByApplicationId(task.application, {
    reference: task.application_reference,
    customer: task.customer_name,
  });
};


const handleEscalate = async (task: { id: number; applicationId: number; reference: string; notes: string }) => {
  const helpMessage = needHelpMessage.trim();
  if (!helpMessage) {
    toast.error("Please write what you need help with.");
    return;
  }
  setNeedHelpBusy(true);
  try {
    await patchAdminTask(task.id, {
      status: "blocked",
      completion_notes: helpMessage,
      need_help: true,
      help_message: helpMessage,
    });
    try {
      await patchAdminApplication(task.applicationId, {
        notes: appendTimestampedNote(task.notes, `Staff needs help: ${helpMessage}`),
      });
    } catch {
      // Case notes are optional; help alert + internal note come from the task patch.
    }
    await loadDashboard({ background: true });
    toast.success(`Help request sent for ${task.reference}. Admin sees it in the bell and Internal notes.`);
    setNeedHelpTask(null);
    setNeedHelpMessage("");
  } catch (error) {
    toast.error(error instanceof Error ? error.message : "Failed to escalate case.");
  } finally {
    setNeedHelpBusy(false);
  }
};

const handleMarkComplete = async (task: { id: number; applicationId: number; reference: string; notes: string }) => {
  try {
    await patchAdminTask(task.id, { status: "completed" });
    await patchAdminApplication(task.applicationId, {
      notes: appendTimestampedNote(task.notes, `Task completed by staff for ${task.reference}`),
    });
    await loadDashboard({ background: true });
    toast.success(`Task marked complete for ${task.reference}`);
  } catch (error) {
    toast.error(error instanceof Error ? error.message : "Failed to mark task complete.");
  }
};

 
  const accountabilityFeed = useMemo(() => {
    return [...applications]
      .sort((left, right) => {
        const leftTs = new Date(left.updated_at || left.created_at).getTime();
        const rightTs = new Date(right.updated_at || right.created_at).getTime();
        return rightTs - leftTs;
      })
      .slice(0, 3)
      .map((app) => {
        const status = String(app.application_status || "").replace(/_/g, " ");
        const updatedTime = new Date(app.updated_at || app.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
        return {
          id: app.id,
          text: `${status.charAt(0).toUpperCase()}${status.slice(1)} | ${app.reference_number} | ${updatedTime}`,
        };
      });
  }, [applications]);

  const staffTaskSummary = useMemo(() => {
    const myTasks = taskItems.filter((task) => staffIdsMatch(task.assigned_staff, adminUser?.id));
    const pending = myTasks.filter((task) =>
      (isOpenCustomerWaitTask(task) || !task.application_step_complete)
      && pendingTaskStatuses.has(String(task.status || "").toLowerCase()),
    );
    const completed = collapseCompletedTasksByCase(myTasks, adminUser?.id);

    const completionTs = (task: AdminTaskItem) => {
      const raw = task.completed_at || task.updated_at || task.created_at;
      if (!raw) return 0;
      const t = new Date(raw).getTime();
      return Number.isNaN(t) ? 0 : t;
    };

    const recentCompletions = [...completed]
      .sort((a, b) => completionTs(b) - completionTs(a))
      .slice(0, 5);

    return {
      assigned: myTasks.length,
      pending: pending.length,
      completed: completed.length,
      recentCompletions,
      myTasks,
      pendingTasks: pending,
      completedTasks: completed,
    };
  }, [adminUser?.id, pendingTaskStatuses, taskItems]);

  const staffDashboardPreviewTasks = useMemo(() => {
    const completionTs = (task: AdminTaskItem) => {
      const raw = task.completed_at || task.updated_at || task.created_at;
      if (!raw) return 0;
      const t = new Date(raw).getTime();
      return Number.isNaN(t) ? 0 : t;
    };

    const { pendingTasks, completedTasks } = staffTaskSummary;

    if (staffTaskKpi === "completed") {
      return [...completedTasks]
        .sort((a, b) => completionTs(b) - completionTs(a))
        .slice(0, 8);
    }

    const pendingSorted = [...pendingTasks].sort(compareExpressFirst);
    if (staffTaskKpi === "pending") {
      return pendingSorted.slice(0, 8);
    }

    return pendingSorted.slice(0, 8);
  }, [staffTaskKpi, staffTaskSummary]);

  const filteredApplications = useMemo(() => {
    if (activeKpi === "all") return [];
    const rows = applications.filter((app) => matchesDashboardKpi(app, activeKpi));
    return [...rows].sort((a, b) => {
      const aExpress = isExpressOrUrgentPlan(a.fee_plan_code, a.is_express) ? 1 : 0;
      const bExpress = isExpressOrUrgentPlan(b.fee_plan_code, b.is_express) ? 1 : 0;
      if (aExpress !== bExpress) return bExpress - aExpress;
      if (activeKpi === "pending") {
        return getPendingPaymentDetail(b).amountPence - getPendingPaymentDetail(a).amountPence;
      }
      return (
        new Date(b.created_at || b.application_date || 0).getTime() -
        new Date(a.created_at || a.application_date || 0).getTime()
      );
    });
  }, [activeKpi, applications]);

  const pendingByService = useMemo(() => {
    if (activeKpi !== "pending") return [];
    const map = new Map<string, { name: string; count: number; duePence: number }>();
    for (const app of filteredApplications) {
      const name = app.service_name?.trim() || "Other";
      const pending = getPendingPaymentDetail(app);
      const row = map.get(name) || { name, count: 0, duePence: 0 };
      row.count += 1;
      row.duePence += pending.amountPence;
      map.set(name, row);
    }
    return [...map.values()].sort((a, b) => b.duePence - a.duePence);
  }, [activeKpi, filteredApplications]);

  const displayedApplications = useMemo(() => {
    if (activeKpi !== "pending" || !pendingServiceFilter) return filteredApplications;
    return filteredApplications.filter(
      (app) => (app.service_name?.trim() || "Other") === pendingServiceFilter,
    );
  }, [activeKpi, filteredApplications, pendingServiceFilter]);

  const pendingFilterTotal = useMemo(() => {
    if (activeKpi !== "pending") return 0;
    return displayedApplications.reduce((sum, app) => sum + getPendingPaymentDetail(app).amountPence, 0);
  }, [activeKpi, displayedApplications]);

  const thisMonthApps = useMemo(
    () => applications.filter((app) => {
      const created = appCreatedAt(app);
      return Boolean(created && created >= startOfThisMonth());
    }),
    [applications],
  );
  const thisMonthLeads = thisMonthApps.length;
  const thisMonthConverted = thisMonthApps.filter(isPaidApplication).length;
  const thisMonthConversion =
    thisMonthLeads > 0 ? `${((thisMonthConverted / thisMonthLeads) * 100).toFixed(1)}%` : "0%";
  const thisMonthAvgTicket =
    thisMonthConverted > 0 && thisMonthRevenue > 0 ? thisMonthRevenue / thisMonthConverted : kpiSnapshot.avg_ticket_size;

  const recentApplications = useMemo(
    () =>
      [...applications]
        .sort(
          (a, b) =>
            new Date(b.created_at || b.application_date || 0).getTime() -
            new Date(a.created_at || a.application_date || 0).getTime(),
        )
        .slice(0, 8),
    [applications],
  );

  const pipelineOpenTotal = useMemo(
    () => pipelineOverview.reduce((sum, row) => sum + Number(row.openCases || 0), 0),
    [pipelineOverview],
  );

  const pipelineBreachedTotal = useMemo(
    () => pipelineOverview.reduce((sum, row) => sum + Number(row.breached || 0), 0),
    [pipelineOverview],
  );

  const alertsSummary = dashboardData?.alerts_summary;

  const superCriticalAlertCount = useMemo(() => {
    return adminAlerts.filter(
      (alert) => alert.severity === "super_critical" && isActiveAlertStatus(alert.status),
    ).length;
  }, [adminAlerts]);

  const criticalOnlyAlertCount = useMemo(() => {
    return adminAlerts.filter(
      (alert) => alert.severity === "critical" && isActiveAlertStatus(alert.status),
    ).length;
  }, [adminAlerts]);

  const criticalSuperCriticalCount = superCriticalAlertCount + criticalOnlyAlertCount;

  const criticalAlertsTrendLabel = useMemo(() => {
    if (criticalSuperCriticalCount === 0) {
      return Number(alertsSummary?.open || 0) > 0 ? `${alertsSummary?.open} other open` : "All clear";
    }
    const parts: string[] = [];
    if (superCriticalAlertCount > 0) {
      parts.push(`${superCriticalAlertCount} super`);
    }
    if (criticalOnlyAlertCount > 0) {
      parts.push(`${criticalOnlyAlertCount} critical`);
    }
    return parts.join(" · ");
  }, [
    alertsSummary?.open,
    criticalOnlyAlertCount,
    criticalSuperCriticalCount,
    superCriticalAlertCount,
  ]);

  const dashboardAlertPreview = useMemo(() => {
    return sortAlertsBySeverity(
      adminAlerts.filter(
        (alert) =>
          ["super_critical", "critical"].includes(alert.severity) && isActiveAlertStatus(alert.status),
      ),
    ).slice(0, 4);
  }, [adminAlerts]);

  const filteredDashboardAlerts = useMemo(() => {
    let rows = [...adminAlerts];

    if (alertStatusFilter === "open") {
      rows = rows.filter((alert) => alert.status === "open");
    } else if (alertStatusFilter === "acknowledged") {
      rows = rows.filter((alert) => alert.status === "acknowledged");
    }

    if (alertSeverityFilter === "critical_plus") {
      rows = rows.filter((alert) => ["super_critical", "critical"].includes(alert.severity));
    } else if (alertSeverityFilter === "priority") {
      rows = rows.filter((alert) => ["super_critical", "critical", "high"].includes(alert.severity));
    } else if (alertSeverityFilter === "super_critical") {
      rows = rows.filter((alert) => alert.severity === "super_critical");
    } else if (alertSeverityFilter === "critical") {
      rows = rows.filter((alert) => alert.severity === "critical");
    } else if (alertSeverityFilter === "high") {
      rows = rows.filter((alert) => alert.severity === "high");
    }

    return sortAlertsBySeverity(rows);
  }, [adminAlerts, alertSeverityFilter, alertStatusFilter]);

  const serviceRevenueRows = useMemo(
    () =>
      [...serviceRevenueBreakdown]
        .map((row) => ({
          name: row.name,
          share: Number(row.value || 0),
          amount: Number(row.amount ?? row.value ?? 0),
        }))
        .sort((a, b) => b.amount - a.amount)
        .slice(0, 6),
    [serviceRevenueBreakdown],
  );

  const applicationStatusBreakdown = useMemo(() => {
    const map = new Map<string, number>();
    for (const app of applications) {
      const key = String(app.application_status || "unknown").replace(/_/g, " ");
      map.set(key, (map.get(key) || 0) + 1);
    }
    return [...map.entries()]
      .map(([name, count]) => ({ name, count }))
      .sort((a, b) => b.count - a.count);
  }, [applications]);

  const casesTabRows = useMemo(() => {
    const rows = caseStatusFilter
      ? applications.filter(
          (app) => String(app.application_status || "unknown").replace(/_/g, " ") === caseStatusFilter,
        )
      : applications;
    return [...rows]
      .sort((a, b) => {
        const aExpress = isExpressOrUrgentPlan(a.fee_plan_code, a.is_express) ? 1 : 0;
        const bExpress = isExpressOrUrgentPlan(b.fee_plan_code, b.is_express) ? 1 : 0;
        if (aExpress !== bExpress) return bExpress - aExpress;
        return (
          new Date(b.created_at || b.application_date || 0).getTime() -
          new Date(a.created_at || a.application_date || 0).getTime()
        );
      })
      .slice(0, 20);
  }, [applications, caseStatusFilter]);

  const toggleKpi = (key: Exclude<DashboardKpiKey, "all">) => {
    setPendingServiceFilter(null);
    if (searchParams.get("open")) router.replace("/admin", { scroll: false });
    else setEmbeddedPage(null);
    setActiveKpi((current) => {
      const next = current === key ? "all" : key;
      if (next === "alerts") {
        setAlertSeverityFilter("critical_plus");
        setAlertStatusFilter("open");
        setDashTab("overview");
      }
      return next;
    });
  };

  const togglePendingService = (serviceName: string) => {
    setPendingServiceFilter((current) => (current === serviceName ? null : serviceName));
  };

  useSetAdminPageChrome({
    title: isOwnRevenueDashboard
      ? "My Dashboard"
      : embeddedPage
        ? embedChrome?.title || embeddedPage.label
        : nativeChildChromeTab && embedChrome?.title
          ? embedChrome.title
          : "FlyOCI Console",
    subtitle: isOwnRevenueDashboard
      ? "Your assigned cases"
      : embeddedPage
        ? embedChrome?.subtitle || "Opened on this dashboard"
        : nativeChildChromeTab && embedChrome?.subtitle
          ? embedChrome.subtitle
          : dashTab !== "overview"
            ? DASH_TABS.find((t) => t.id === dashTab)?.label
            : `${roleLabel} · site overview`,
    icon: useLiftedChildChrome
      ? embedChrome?.icon || LayoutDashboard
      : LayoutDashboard,
    search: useLiftedChildChrome ? embedChrome?.search : undefined,
    filtersContent: useLiftedChildChrome ? embedChrome?.filtersContent : undefined,
    activeFilterCount: useLiftedChildChrome ? embedChrome?.activeFilterCount : undefined,
    onClearFilters: useLiftedChildChrome ? embedChrome?.onClearFilters : undefined,
    syncKey: `${isOwnRevenueDashboard}|${loading}|${authReady}|${isBootstrapped}|${activeKpi}|${pendingServiceFilter}|${dashTab}|${caseStatusFilter}|${embeddedPage?.href || ""}|${embedChrome?.syncKey || ""}|${applications.length}|${adminAlerts.length}|${alertSeverityFilter}|${alertStatusFilter}`,
    meta: useLiftedChildChrome
      ? embedChrome?.meta
      : loading
        ? "Loading…"
        : activeKpi === "alerts"
          ? `${filteredDashboardAlerts.length} alerts`
          : activeKpi !== "all"
          ? `${displayedApplications.length} matches`
          : dashTab !== "overview"
            ? DASH_TABS.find((t) => t.id === dashTab)?.label
            : undefined,
    actions: useLiftedChildChrome ? (
      embedChrome?.actions || null
    ) : (
      <>
        {!isOwnRevenueDashboard ? (
          <>
            <button
              type="button"
              onClick={() => openNativeDashTab("pipeline")}
              className="inline-flex items-center gap-1.5 rounded-[8px] bg-[#009877] px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-[#007B61]"
            >
              Open pipeline
            </button>
            {(isOpsView || isStaffConsoleRole) && (
              <button
                type="button"
                onClick={() => openAdminInDash("/admin/my-cases", "My cases")}
                className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#D9E1EA] bg-white px-2.5 py-1.5 text-xs font-semibold text-[#102A43] hover:bg-[#F5F7FA]"
              >
                My cases
              </button>
            )}
            {isFounderView ? (
              <button
                type="button"
                onClick={() => openAdminInDash("/admin/workload?tab=reassigns", "Workload")}
                className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#F0D2A8] bg-[#FFF8F1] px-2.5 py-1.5 text-xs font-semibold text-[#9C4F17] hover:bg-[#FFF1E0]"
              >
                <UserCog className="h-3.5 w-3.5" />
                Reassigns {Number(dashboardData?.pending_reassign_count || 0)}
              </button>
            ) : null}
            <button
              type="button"
              onClick={() => openNativeDashTab("workload")}
              className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#D9E1EA] bg-white px-2.5 py-1.5 text-xs font-semibold text-[#102A43] hover:bg-[#F5F7FA]"
            >
              Workload
            </button>
            <button
              type="button"
              onClick={() => openAdminInDash("/admin/alerts", "Alerts")}
              className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#D9E1EA] bg-white px-2.5 py-1.5 text-xs font-semibold text-[#102A43] hover:bg-[#F5F7FA]"
            >
              Alerts
            </button>
            <button
              type="button"
              onClick={() => openAdminInDash("/admin/reports", "Reports")}
              className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#D9E1EA] bg-white px-2.5 py-1.5 text-xs font-semibold text-[#102A43] hover:bg-[#F5F7FA]"
            >
              Reports
            </button>
            <button
              type="button"
              onClick={() => openAdminInDash("/admin/revenue?tab=pending", "Revenue")}
              className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#D9E1EA] bg-white px-2.5 py-1.5 text-xs font-semibold text-[#102A43] hover:bg-[#F5F7FA]"
            >
              Revenue
            </button>
          </>
        ) : null}
        <button
          type="button"
          onClick={() => void loadDashboard()}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#D9E1EA] bg-white px-2.5 py-1.5 text-xs font-semibold text-[#102A43] hover:bg-[#F5F7FA] disabled:opacity-60"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </>
    ),
  });

  const renderStaffTaskTable = (tasks: AdminTaskItem[], showActions = true) => {
    if (tasks.length === 0) {
      return <p className="px-3 py-6 text-sm text-[#627D98]">No cases for this filter.</p>;
    }

    return (
      <div className="overflow-x-auto">
        <table className="w-full min-w-[880px] border-collapse text-left text-sm">
          <thead className="bg-[#F8FAFC] text-[11px] uppercase tracking-wide text-[#627D98]">
            <tr className="border-b border-[#E5EAF0]">
              {[
                { key: "due", label: "Due" },
                { key: "case", label: "Case" },
                { key: "customer", label: "Customer" },
                { key: "service", label: "Service" },
                { key: "task", label: "Task" },
                { key: "status", label: "Status" },
                { key: "completedBy", label: "Completed by" },
              ].map((col) => (
                <th
                  key={col.key}
                  className="px-3 py-2 font-semibold cursor-pointer select-none group hover:text-[#102A43]"
                  onClick={() => handleSort(col.key as any)}
                >
                  <div className="flex items-center gap-1.5">
                    {col.label}
                    {sortKey === col.key ? (
                      sortDirection === "asc" ? (
                        <ArrowUp className="w-3 h-3 text-[#0B69B7]" />
                      ) : (
                        <ArrowDown className="w-3 h-3 text-[#0B69B7]" />
                      )
                    ) : (
                      <ArrowUpDown className="w-3 h-3 opacity-0 group-hover:opacity-100 transition-opacity" />
                    )}
                  </div>
                </th>
              ))}
              <th className="px-3 py-2 font-semibold text-right">Action</th>
            </tr>
          </thead>
          <tbody>
            {tasks.slice().sort((a, b) => {
              if (!sortKey) return compareExpressFirst(a, b);
              let valA: any = "";
              let valB: any = "";
              switch (sortKey) {
                case "due":
                  valA = new Date(a.deadline || 0).getTime();
                  valB = new Date(b.deadline || 0).getTime();
                  break;
                case "case":
                  valA = a.application_reference || "";
                  valB = b.application_reference || "";
                  break;
                case "customer":
                  valA = (a.customer_name || "").toLowerCase();
                  valB = (b.customer_name || "").toLowerCase();
                  break;
                case "service":
                  valA = (a.service_name || "").toLowerCase();
                  valB = (b.service_name || "").toLowerCase();
                  break;
                case "task":
                  valA = formatTaskTypeLabel(a).toLowerCase();
                  valB = formatTaskTypeLabel(b).toLowerCase();
                  break;
                case "status":
                  valA = formatTaskDisplayStatus(a).toLowerCase();
                  valB = formatTaskDisplayStatus(b).toLowerCase();
                  break;
                case "completedBy":
                  valA = (a.completed_by_name || "").toLowerCase();
                  valB = (b.completed_by_name || "").toLowerCase();
                  break;
              }
              if (valA < valB) return sortDirection === "asc" ? -1 : 1;
              if (valA > valB) return sortDirection === "asc" ? 1 : -1;
              return 0;
            }).map((task) => {
              const status = String(task.status || "").toLowerCase();
              const isCompleted = status === "completed";
              const isCancelled = status === "cancelled";
              const isClosedOut = isCompleted || isCancelled;
              const actionNote = `${task.application_reference} • ${String(task.task_type || "").replace(/_/g, " ")} • staff worklist action`;
              const taskLabel = formatTaskTypeLabel(task);
              const taskTypeKey = String(task.task_type || "").toLowerCase();
              const usesCasePanel = CASE_PANEL_TASK_TYPES.has(taskTypeKey);
              return (
                <tr
                  key={task.id}
                  className={`border-b border-[#EEF2F6] hover:bg-[#F8FAFC] ${isClosedOut ? "opacity-70" : ""} ${
                    taskIsExpress(task) && !isClosedOut ? "bg-[#FFF7ED]" : ""
                  }`}
                >
                  <td className="whitespace-nowrap px-3 py-1.5">
                    <span className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-semibold ${formatTaskDueTone(task.deadline)}`}>
                      {formatTaskDueShort(task.deadline)}
                    </span>
                  </td>
                  <td className="max-w-[130px] truncate px-3 py-1.5 font-medium text-[#0B69B7]">
                    <button type="button" onClick={() => handleOpenCase(task.id)} className="inline-flex max-w-full items-center gap-1.5 truncate hover:underline">
                      {taskIsExpress(task) ? <ExpressBadge compact /> : null}
                      <span className="truncate">{task.application_reference || `Task #${task.id}`}</span>
                    </button>
                  </td>
                  <td className="max-w-[130px] truncate px-3 py-1.5 text-[#102A43]" title={task.customer_name || ""}>
                    {task.customer_name || "—"}
                  </td>
                  <td className="max-w-[150px] truncate px-3 py-1.5 text-[#486581]" title={task.service_name || ""}>
                    {task.service_name || "—"}
                  </td>
                  <td className="whitespace-nowrap px-3 py-1.5 font-medium text-[#102A43]">{taskLabel || "Task"}</td>
                  <td className="whitespace-nowrap px-3 py-1.5">
                    <span className="text-[11px] font-semibold text-[#486581]">
                      {formatTaskDisplayStatus(task)}
                      <span className="ml-1 font-normal capitalize text-[#829AB1]">{task.priority || "medium"}</span>
                    </span>
                  </td>
                  <td className="whitespace-nowrap px-3 py-1.5 text-[11px] text-[#334E68]">
                    {isCompleted
                      ? formatTaskCompletionAttribution(task, adminUser?.id)
                      : isCancelled
                        ? "Cancelled"
                        : "—"}
                  </td>
                  <td className="px-3 py-1.5">
                    {isClosedOut || !showActions ? (
                      <div className="text-right text-[11px] text-[#829AB1]">
                        {isCompleted ? "View" : isCancelled ? "—" : "—"}
                      </div>
                    ) : (
                      <div className="flex flex-wrap items-center justify-end gap-1">
                        <button
                          type="button"
                          className="rounded-[6px] border border-[#D9E1EA] px-2 py-1 text-[11px] font-semibold text-[#0B69B7] hover:bg-white"
                          onClick={() => handleOpenCase(task.id)}
                        >
                          Open
                        </button>
                        <button
                          type="button"
                          title="Marks this task as Waiting and notes that you need admin/ops help. Does not change case stage."
                          className="rounded-[6px] border border-[#B87333]/40 bg-[#B87333]/10 px-2 py-1 text-[11px] font-semibold text-[#9C4F17]"
                          onClick={() => {
                            setNeedHelpMessage("");
                            setNeedHelpTask({
                              id: task.id,
                              applicationId: task.application,
                              reference: task.application_reference,
                              notes: actionNote,
                            });
                          }}
                        >
                          Need help
                        </button>
                        {usesCasePanel ? (
                          <span
                            className="rounded-[6px] border border-dashed border-[#D9E1EA] px-2 py-1 text-[10px] font-medium text-[#627D98]"
                            title="Open the case and click the Mark done button when finished."
                          >
                            Finish in case
                          </span>
                        ) : (
                        <button
                          type="button"
                          className="rounded-[6px] border border-[#009877]/35 bg-[#009877]/10 px-2 py-1 text-[11px] font-semibold text-[#006F57]"
                          onClick={() =>
                            void handleMarkComplete({
                              id: task.id,
                              applicationId: task.application,
                              reference: task.application_reference,
                              notes: actionNote,
                            })
                          }
                        >
                          Complete
                        </button>
                        )}
                      </div>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    );
  };

  if (!isBootstrapped || !authReady || loading) {
    return (
      <div className="flex items-center justify-center min-h-[50vh] text-[#627D98] text-sm">
        <div className="flex flex-col items-center gap-3">
          <RefreshCw className="w-5 h-5 animate-spin text-[#009877]" />
          <span>Loading dashboard...</span>
        </div>
      </div>
    );
  }

  if (isOwnRevenueDashboard) {
    return (
      <div className="animate-in fade-in zoom-in-95 duration-500 max-w-[1300px] mx-auto space-y-4 font-body">
        <SlideOverPanel
          isOpen={isOpen}
          onClose={closeCase}
          caseData={selectedCase}
          details={selectedCaseDetails}
          documents={selectedCaseDocuments}
          detailsLoading={detailsLoading}
          detailsError={detailsError}
          documentsLoading={documentsLoading}
          documentsError={documentsError}
          onStageResolved={handleStageResolved}
        />
        {needHelpTask ? (
          <div
            className="fixed inset-0 z-[300] flex items-end justify-center bg-black/40 p-0 sm:items-center sm:p-4"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget && !needHelpBusy) {
                setNeedHelpTask(null);
                setNeedHelpMessage("");
              }
            }}
          >
            <div
              role="dialog"
              aria-modal="true"
              aria-labelledby="need-help-title"
              className="w-full rounded-t-[16px] border border-[#D9E1EA] bg-white shadow-[0_24px_48px_rgba(15,42,67,0.2)] sm:max-w-md sm:rounded-[14px]"
            >
              <div className="border-b border-[#E5EAF0] px-4 py-3">
                <h2 id="need-help-title" className="text-base font-heading font-semibold text-[#102A43]">
                  Need help on {needHelpTask.reference}?
                </h2>
                <p className="mt-1 text-sm text-[#627D98]">
                  Task becomes Waiting. Admin gets a notification and your message appears in Internal notes so they can reply.
                </p>
              </div>
              <div className="px-4 py-3">
                <label className="block text-xs font-semibold text-[#486581]" htmlFor="need-help-message">
                  What do you need help with?
                </label>
                <textarea
                  id="need-help-message"
                  value={needHelpMessage}
                  onChange={(e) => setNeedHelpMessage(e.target.value)}
                  rows={4}
                  disabled={needHelpBusy}
                  placeholder="Write the issue or question for admin…"
                  className="mt-1.5 w-full rounded-[10px] border border-[#D9E1EA] px-3 py-2 text-sm text-[#102A43] outline-none focus:border-[#009877]"
                />
              </div>
              <div className="flex items-center justify-end gap-2 px-4 py-3">
                <button
                  type="button"
                  disabled={needHelpBusy}
                  onClick={() => {
                    setNeedHelpTask(null);
                    setNeedHelpMessage("");
                  }}
                  className="rounded-[8px] border border-[#D9E1EA] bg-white px-3 py-1.5 text-xs font-semibold text-[#486581] hover:bg-[#F5F7FA] disabled:opacity-60"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={needHelpBusy || !needHelpMessage.trim()}
                  onClick={() => void handleEscalate(needHelpTask)}
                  className="rounded-[8px] bg-[#009877] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#007B61] disabled:opacity-60"
                >
                  {needHelpBusy ? "Sending…" : "Send to admin"}
                </button>
              </div>
            </div>
          </div>
        ) : null}
        {embeddedPage ? (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-1 rounded-[10px] border border-[#D9E1EA] bg-white p-1">
              <button
                type="button"
                onClick={() => router.replace("/admin", { scroll: false })}
                className="rounded-[8px] px-3 py-1.5 text-xs font-semibold text-[#486581] hover:bg-[#F5F7FA]"
              >
                My dashboard
              </button>
              <button
                type="button"
                onClick={() => openAdminInDash("/admin/my-cases", "My cases")}
                className={`rounded-[8px] px-3 py-1.5 text-xs font-semibold ${
                  embeddedPage.href.startsWith("/admin/my-cases")
                    ? "bg-[#009877] text-white shadow-sm"
                    : "text-[#486581] hover:bg-[#F5F7FA]"
                }`}
              >
                My cases
              </button>
              <button
                type="button"
                onClick={() => openAdminInDash("/admin/kanban", "Pipeline")}
                className={`rounded-[8px] px-3 py-1.5 text-xs font-semibold ${
                  embeddedPage.href.startsWith("/admin/kanban")
                    ? "bg-[#009877] text-white shadow-sm"
                    : "text-[#486581] hover:bg-[#F5F7FA]"
                }`}
              >
                Pipeline
              </button>
              <p className="ml-auto hidden px-2 text-[11px] text-[#829AB1] sm:block">
                Tabs open here — no page redirect
              </p>
            </div>
            <DashboardEmbedPanel href={embeddedPage.href} onChrome={handleEmbedChrome} />
          </div>
        ) : null}
        {!embeddedPage ? (
        <>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-[#486581] text-sm">{roleLabel} · your cases only</p>
          <div className="flex flex-wrap items-center gap-1 rounded-[10px] border border-[#D9E1EA] bg-white p-1">
            <button
              type="button"
              className="rounded-[8px] bg-[#009877] px-3 py-1.5 text-xs font-semibold text-white shadow-sm"
            >
              My dashboard
            </button>
            <button
              type="button"
              onClick={() => openAdminInDash("/admin/my-cases", "My cases")}
              className="rounded-[8px] px-3 py-1.5 text-xs font-semibold text-[#486581] hover:bg-[#F5F7FA]"
            >
              My cases
            </button>
            <button
              type="button"
              onClick={() => openAdminInDash("/admin/kanban", "Pipeline")}
              className="rounded-[8px] px-3 py-1.5 text-xs font-semibold text-[#486581] hover:bg-[#F5F7FA]"
            >
              Pipeline
            </button>
          </div>
        </div>

        <div className="grid grid-cols-2 lg:grid-cols-4 gap-2">
          <button type="button" onClick={() => setStaffTaskKpi((c) => (c === "pending" ? "all" : "pending"))} className={`rounded-[10px] border bg-white px-3 py-2.5 text-left ${staffTaskKpi === "pending" ? "border-[#009877] ring-1 ring-[#009877]/25" : "border-[#D9E1EA]"}`}>
            <p className="text-[11px] text-[#627D98]">Pending</p>
            <p className="mt-0.5 text-xl font-heading font-semibold text-[#9C4F17]">{staffTaskSummary.pending}</p>
          </button>
          <button type="button" onClick={() => setStaffTaskKpi((c) => (c === "assigned" ? "all" : "assigned"))} className={`rounded-[10px] border bg-white px-3 py-2.5 text-left ${staffTaskKpi === "assigned" ? "border-[#009877] ring-1 ring-[#009877]/25" : "border-[#D9E1EA]"}`}>
            <p className="text-[11px] text-[#627D98]">Assigned</p>
            <p className="mt-0.5 text-xl font-heading font-semibold text-[#102A43]">{staffTaskSummary.assigned}</p>
          </button>
          <button type="button" onClick={() => setStaffTaskKpi((c) => (c === "completed" ? "all" : "completed"))} className={`rounded-[10px] border bg-white px-3 py-2.5 text-left ${staffTaskKpi === "completed" ? "border-[#009877] ring-1 ring-[#009877]/25" : "border-[#D9E1EA]"}`}>
            <p className="text-[11px] text-[#627D98]">Completed</p>
            <p className="mt-0.5 text-xl font-heading font-semibold text-[#006F57]">{staffTaskSummary.completed}</p>
          </button>
          <div className="rounded-[10px] border border-[#D9E1EA] bg-[#F8FCFF] px-3 py-2.5">
            <p className="text-[11px] text-[#627D98]">Performance</p>
            <p className="mt-0.5 text-base font-heading font-semibold text-[#102A43]">{staffBadge || "—"}</p>
          </div>
        </div>

        <div className="overflow-hidden rounded-[10px] border border-[#D9E1EA] bg-white">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#EEF2F6] px-3 py-2.5">
            <h2 className="text-sm font-heading font-semibold text-[#102A43] flex items-center gap-2">
              <ClipboardList className="w-4 h-4 text-[#0B69B7]" />
              {staffTaskKpi === "completed" ? "Completed cases" : "My active cases"}
            </h2>
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                onClick={() => router.push("/admin/all-cases")}
                className="text-xs font-semibold text-[#627D98] hover:text-[#0B69B7] hover:underline"
              >
                Browse all cases
              </button>
              <button
                type="button"
                onClick={() =>
                  openAdminInDash(
                    staffTaskKpi === "completed"
                      ? "/admin/my-cases?kpi=completed"
                      : "/admin/my-cases",
                    staffTaskKpi === "completed" ? "Completed cases" : "My cases",
                  )
                }
                className="text-xs font-semibold text-[#0B69B7] hover:underline"
              >
                {staffTaskKpi === "completed" ? "View all completed" : "Open My cases"}
              </button>
            </div>
          </div>
          {staffDashboardPreviewTasks.length === 0 ? (
            <p className="px-3 py-6 text-sm text-[#627D98]">
              {staffTaskKpi === "completed"
                ? "No completed tasks yet."
                : "No pending tasks assigned to you right now."}
            </p>
          ) : (
            renderStaffTaskTable(staffDashboardPreviewTasks, staffTaskKpi !== "completed")
          )}
        </div>

        {staffTaskKpi !== "completed" ? (
        <div className="overflow-hidden rounded-[10px] border border-[#D9E1EA] bg-white">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#EEF2F6] px-3 py-2.5">
            <h2 className="text-sm font-heading font-semibold text-[#102A43] flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 text-[#006F57]" />
              Recently completed
            </h2>
            <button
              type="button"
              onClick={() => openAdminInDash("/admin/my-cases?kpi=completed", "Completed cases")}
              className="text-xs font-semibold text-[#0B69B7] hover:underline"
            >
              View all completed
            </button>
          </div>
          {staffTaskSummary.recentCompletions.length === 0 ? (
            <p className="px-3 py-6 text-sm text-[#627D98]">No completed tasks yet.</p>
          ) : (
            renderStaffTaskTable(staffTaskSummary.recentCompletions, false)
          )}
        </div>
        ) : null}
        </>
        ) : null}
      </div>
    );
  }

  return (
    <div className="animate-in fade-in zoom-in-95 duration-500 max-w-[1500px] mx-auto space-y-4 font-body">
      <SlideOverPanel
        isOpen={isOpen}
        onClose={closeCase}
        caseData={selectedCase}
        details={selectedCaseDetails}
        documents={selectedCaseDocuments}
        detailsLoading={detailsLoading}
        detailsError={detailsError}
        documentsLoading={documentsLoading}
        documentsError={documentsError}
        onStageResolved={handleStageResolved}
      />
      {embeddedPage ? (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => router.replace("/admin", { scroll: false })}
              className="rounded-[8px] border border-[#D9E1EA] bg-white px-3 py-1.5 text-xs font-semibold text-[#486581] hover:bg-[#F5F7FA]"
            >
              ← Dashboard
            </button>
            <span className="rounded-[8px] bg-[#009877] px-3 py-1.5 text-xs font-semibold text-white">
              {embeddedPage.label}
            </span>
          </div>
          <DashboardEmbedPanel href={embeddedPage.href} onChrome={handleEmbedChrome} />
        </div>
      ) : null}
      {isFounderView && !embeddedPage ? (
        <button
          type="button"
          onClick={() => openAdminInDash("/admin/workload?tab=reassigns", "Workload")}
          className={`w-full text-left rounded-[12px] border px-4 py-3.5 transition-colors ${
            Number(dashboardData?.pending_reassign_count || 0) > 0
              ? "border-[#F0D2A8] bg-[#FFF8F1] hover:bg-[#FFF1E0]"
              : "border-[#D9E1EA] bg-white hover:bg-[#F8FAFC]"
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0">
              <p className="text-sm font-heading font-semibold text-[#102A43]">
                Pending staff reassign requests
              </p>
              <p className="text-xs text-[#627D98] mt-0.5">
                {Number(dashboardData?.pending_reassign_count || 0) > 0
                  ? `${Number(dashboardData?.pending_reassign_count || 0)} request(s) waiting for your approval. Opens Workload → Reassigns.`
                  : "No pending reassign requests right now. New ones also appear in the top notification bell."}
              </p>
            </div>
            <span
              className={`inline-flex items-center gap-1.5 rounded-[8px] px-3 py-1.5 text-xs font-semibold ${
                Number(dashboardData?.pending_reassign_count || 0) > 0
                  ? "bg-[#9C4F17] text-white"
                  : "bg-[#F0F4F8] text-[#486581]"
              }`}
            >
              <UserCog className="h-3.5 w-3.5" />
              {Number(dashboardData?.pending_reassign_count || 0)} pending →
            </span>
          </div>
        </button>
      ) : null}
      {!isOwnRevenueDashboard && !embeddedPage && (
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 2xl:grid-cols-8 gap-2">
          <StatCard
            title="Total Leads"
            value={thisMonthLeads}
            trend="This month"
            isPositive={true}
            icon={Users}
            colorClass="text-[#009877]"
            bgClass="bg-[#009877]/10"
            active={activeKpi === "leads"}
            onClick={() => toggleKpi("leads")}
          />
          <StatCard
            title="Today's Leads"
            value={kpiSnapshot.todays_leads}
            trend="Today"
            isPositive={true}
            icon={Briefcase}
            colorClass="text-[#33A1FD]"
            bgClass="bg-[#33A1FD]/10"
            active={activeKpi === "today"}
            onClick={() => toggleKpi("today")}
          />
          <StatCard
            title="Converted"
            value={thisMonthConverted}
            trend={thisMonthConversion}
            isPositive={true}
            icon={SearchCheck}
            colorClass="text-[#009877]"
            bgClass="bg-[#009877]/10"
            active={activeKpi === "converted"}
            onClick={() => toggleKpi("converted")}
          />
          <StatCard
            title="Revenue ₹"
            value={`₹${thisMonthRevenue.toLocaleString("en-IN")}`}
            trend="This month"
            isPositive={true}
            icon={IndianRupee}
            colorClass="text-[#B87333]"
            bgClass="bg-[#B87333]/10"
            active={activeKpi === "revenue"}
            onClick={() => toggleKpi("revenue")}
          />
          <StatCard
            title="Audit ₹"
            value={`₹${(kpiSnapshot.audit_revenue_today ?? 0).toLocaleString("en-IN")}`}
            trend="Today"
            isPositive={true}
            icon={ShieldCheck}
            colorClass="text-[#0F766E]"
            bgClass="bg-[#0F766E]/10"
            active={activeKpi === "audit"}
            onClick={() => toggleKpi("audit")}
          />
          <StatCard
            title="Avg ticket"
            value={`₹${Math.round(thisMonthAvgTicket).toLocaleString("en-IN")}`}
            trend="This month"
            isPositive={true}
            icon={Banknote}
            colorClass="text-[#33A1FD]"
            bgClass="bg-[#33A1FD]/10"
            active={activeKpi === "avg_ticket"}
            onClick={() => toggleKpi("avg_ticket")}
          />
          <StatCard
            title="Pending pay"
            value={`₹${kpiSnapshot.pending_payments.toLocaleString("en-IN")}`}
            trend="Current · click list"
            isPositive={false}
            icon={Clock}
            colorClass="text-[#DC2626]"
            bgClass="bg-[#DC2626]/10"
            active={activeKpi === "pending"}
            onClick={() => toggleKpi("pending")}
          />
          <StatCard
            title="Critical alerts"
            value={criticalSuperCriticalCount}
            trend={criticalAlertsTrendLabel}
            isPositive={criticalSuperCriticalCount === 0}
            icon={AlertTriangle}
            colorClass="text-[#9C4F17]"
            bgClass="bg-[#FFF8F1]"
            active={activeKpi === "alerts"}
            onClick={() => toggleKpi("alerts")}
          />
        </div>
      )}

      {!isOwnRevenueDashboard && !embeddedPage && activeKpi === "all" ? (
        <p className="-mt-2 text-[11px] text-[#829AB1]">
          Default metrics = this calendar month · click Pending pay to list who still owes · Last 30 days is in Reports filters
        </p>
      ) : null}

      {!isOwnRevenueDashboard && !embeddedPage && activeKpi === "all" ? (
        <div className="rounded-[10px] border border-[#F0D2A8] bg-[#FFFBF5] p-3.5">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-heading font-semibold text-[#102A43]">Critical & super-critical alerts</h2>
              <p className="text-[11px] text-[#627D98]">
                {criticalSuperCriticalCount > 0
                  ? `${criticalSuperCriticalCount} active · click Alerts KPI for filters and full list`
                  : "No critical alerts right now · click Alerts KPI to browse all alerts"}
              </p>
            </div>
            <button
              type="button"
              onClick={() => toggleKpi("alerts")}
              className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#9C4F17] hover:underline"
            >
              {criticalSuperCriticalCount > 0 ? "View all alerts" : "Open alerts"}
              <ExternalLink className="h-3 w-3" />
            </button>
          </div>
          {dashboardAlertPreview.length > 0 ? (
            <div className="space-y-2">
              {dashboardAlertPreview.map((alert) => (
                <button
                  key={alert.id}
                  type="button"
                  onClick={() => toggleKpi("alerts")}
                  className="flex w-full flex-wrap items-start gap-2 rounded-[8px] border border-[#F0D2A8] bg-white px-3 py-2 text-left transition hover:border-[#E8B86D] hover:bg-[#FFF8F1]"
                >
                  <span
                    className={`inline-flex shrink-0 rounded-[6px] border px-1.5 py-0.5 text-[10px] font-semibold ${alertSeverityTone(alert.severity)}`}
                  >
                    {alertSeverityLabel(alert.severity)}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-xs font-semibold text-[#102A43]">{alert.title}</span>
                    <span className="mt-0.5 block text-[11px] text-[#627D98] line-clamp-1">
                      {alert.formatted_message || alert.message}
                    </span>
                  </span>
                  <span className="shrink-0 text-[10px] text-[#829AB1]">
                    {new Date(alert.last_seen_at || alert.first_seen_at).toLocaleString(undefined, {
                      day: "2-digit",
                      month: "short",
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                  </span>
                </button>
              ))}
            </div>
          ) : (
            <p className="rounded-[8px] border border-dashed border-[#F0D2A8] bg-white px-3 py-4 text-center text-xs text-[#627D98]">
              Super-critical and critical alerts will appear here automatically.
            </p>
          )}
        </div>
      ) : null}

      {!isOwnRevenueDashboard && !embeddedPage && activeKpi !== "all" && activeKpi !== "alerts" ? (
        <section className="rounded-[12px] border border-[#D9E1EA] bg-white overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E5EAF0] px-4 py-3">
            <div>
              <h2 className="text-sm font-heading font-semibold text-[#102A43]">
                {activeKpi === "pending"
                  ? "Customers with payment pending"
                  : `${KPI_LABELS[activeKpi]} · filtered applications`}
              </h2>
              <p className="text-xs text-[#627D98] mt-0.5">
                {activeKpi === "pending"
                  ? `Who still owes · ${displayedApplications.length} cases · total due ${formatInr(pendingFilterTotal / 100)}`
                  : `Showing ${displayedApplications.length} of ${applications.length}`}
                {pendingServiceFilter ? ` · ${pendingServiceFilter}` : ""}
                {" · "}
                {pendingServiceFilter
                  ? "click the service card again to clear"
                  : "click the same KPI again to clear"}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() =>
                  openAdminInDash(KPI_DETAIL_LINKS[activeKpi].href, KPI_DETAIL_LINKS[activeKpi].label)
                }
                className="inline-flex items-center gap-1 text-xs font-semibold text-[#0B69B7] hover:underline"
              >
                {KPI_DETAIL_LINKS[activeKpi].label}
                <ExternalLink className="h-3 w-3" />
              </button>
              {activeKpi === "pending" ? (
                <button
                  type="button"
                  onClick={() => openAdminInDash("/admin/revenue?tab=pending", "Revenue")}
                  className="text-xs font-semibold text-[#0B69B7] hover:underline"
                >
                  Open outstanding →
                </button>
              ) : null}
              <button
                type="button"
                onClick={() => {
                  setPendingServiceFilter(null);
                  setActiveKpi("all");
                }}
                className="inline-flex items-center gap-1 rounded-[8px] border border-[#D9E1EA] bg-white px-2.5 py-1.5 text-xs font-semibold text-[#486581] hover:bg-[#F5F7FA]"
              >
                <X className="h-3.5 w-3.5" />
                Clear filter
              </button>
            </div>
          </div>

          {activeKpi === "pending" && pendingByService.length > 0 ? (
            <div className="flex flex-wrap gap-2 border-b border-[#E5EAF0] bg-[#FFF8F1] px-4 py-3">
              {pendingByService.map((row) => {
                const active = pendingServiceFilter === row.name;
                return (
                  <button
                    key={row.name}
                    type="button"
                    onClick={() => togglePendingService(row.name)}
                    aria-pressed={active}
                    className={`inline-flex items-center gap-2 rounded-[8px] border px-2.5 py-1.5 text-xs transition ${
                      active
                        ? "border-[#F0A04B] bg-[#FFE8CC] shadow-sm ring-1 ring-[#F0A04B]/40"
                        : "border-[#F0D2A8] bg-white hover:border-[#E8B86D] hover:bg-[#FFFBF5]"
                    }`}
                  >
                    <span className="font-semibold text-[#102A43]">{row.name}</span>
                    <span className="text-[#627D98]">
                      {row.count} case{row.count === 1 ? "" : "s"}
                    </span>
                    <span className="font-semibold text-[#9C4F17]">{formatInr(row.duePence / 100)}</span>
                  </button>
                );
              })}
            </div>
          ) : null}

          {displayedApplications.length === 0 ? (
            <div className="px-4 py-8 text-center text-sm text-[#627D98]">
              {activeKpi === "pending"
                ? pendingServiceFilter
                  ? `No pending payments for ${pendingServiceFilter}.`
                  : "No applications with a pending payment amount."
                : "No applications match this KPI filter."}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[820px] text-sm">
                <thead className="bg-[#F5F7FA] text-[#486581]">
                  <tr>
                    <th className="px-3 py-2 text-left font-semibold">Reference</th>
                    <th className="px-3 py-2 text-left font-semibold">Customer</th>
                    <th className="px-3 py-2 text-left font-semibold">Service</th>
                    {activeKpi === "pending" ? (
                      <>
                        <th className="px-3 py-2 text-left font-semibold">Pending for</th>
                        <th className="px-3 py-2 text-right font-semibold">Amount due</th>
                      </>
                    ) : null}
                    <th className="px-3 py-2 text-left font-semibold">Status</th>
                    <th className="px-3 py-2 text-left font-semibold">Created</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E5EAF0] text-[#334E68]">
                  {displayedApplications.slice(0, 40).map((app) => {
                    const pending = activeKpi === "pending" ? getPendingPaymentDetail(app) : null;
                    const express = isExpressOrUrgentPlan(app.fee_plan_code, app.is_express);
                    return (
                      <tr
                        key={app.id}
                        className={`cursor-pointer hover:bg-[#F8FCFF] ${express ? "bg-[#FFF7ED]" : ""}`}
                        onClick={() =>
                          openAdminInDash(
                            `/admin/my-cases?applicationId=${encodeURIComponent(String(app.id))}`,
                            "My cases",
                          )
                        }
                      >
                        <td className="px-3 py-2.5 font-medium text-[#102A43]">
                          <span className="inline-flex items-center gap-1.5">
                            {app.reference_number}
                            {express ? <ExpressBadge compact /> : null}
                          </span>
                        </td>
                        <td className="px-3 py-2.5">{app.customer_name || "—"}</td>
                        <td className="px-3 py-2.5">{app.service_name || "—"}</td>
                        {pending ? (
                          <>
                            <td className="px-3 py-2.5">
                              <span className="rounded-full bg-[#FFF1E0] px-2 py-0.5 text-[11px] font-semibold text-[#9C4F17]">
                                {pending.kind}
                              </span>
                            </td>
                            <td className="px-3 py-2.5 text-right font-semibold text-[#B42318]">
                              {formatInr(pending.amountPence / 100)}
                            </td>
                          </>
                        ) : null}
                        <td className="px-3 py-2.5 capitalize">
                          {String(app.application_status || "—").replace(/_/g, " ")}
                        </td>
                        <td className="px-3 py-2.5 text-xs text-[#627D98]">
                          {app.created_at
                            ? new Date(app.created_at).toLocaleDateString("en-GB", {
                                day: "2-digit",
                                month: "short",
                                year: "numeric",
                              })
                            : "—"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {displayedApplications.length > 40 ? (
                <p className="px-4 py-2 text-xs text-[#627D98] border-t border-[#E5EAF0]">
                  Showing first 40 of {displayedApplications.length} matches.
                </p>
              ) : null}
            </div>
          )}
        </section>
      ) : null}

      {!isOwnRevenueDashboard && !embeddedPage && activeKpi === "alerts" ? (
        <section className="rounded-[12px] border border-[#D9E1EA] bg-white overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E5EAF0] px-4 py-3">
            <div>
              <h2 className="text-sm font-heading font-semibold text-[#102A43]">Alerts · dashboard view</h2>
              <p className="text-xs text-[#627D98] mt-0.5">
                Showing {filteredDashboardAlerts.length} of {adminAlerts.length}
                {" · "}
                click the Alerts KPI again to return to overview
              </p>
            </div>
            <button
              type="button"
              onClick={() => {
                setActiveKpi("all");
                setAlertSeverityFilter("critical_plus");
                setAlertStatusFilter("open");
              }}
              className="inline-flex items-center gap-1 rounded-[8px] border border-[#D9E1EA] bg-white px-2.5 py-1.5 text-xs font-semibold text-[#486581] hover:bg-[#F5F7FA]"
            >
              <X className="h-3.5 w-3.5" />
              Clear filter
            </button>
          </div>

          <div className="space-y-2 border-b border-[#E5EAF0] bg-[#FFFBF5] px-4 py-3">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-[#829AB1]">Severity</p>
            <div className="flex flex-wrap gap-2">
              {(
                [
                  { id: "critical_plus" as const, label: "Critical & super critical" },
                  { id: "super_critical" as const, label: "Super critical" },
                  { id: "critical" as const, label: "Critical" },
                  { id: "priority" as const, label: "Critical & above" },
                  { id: "high" as const, label: "High" },
                  { id: "all" as const, label: "All severities" },
                ] as const
              ).map((option) => {
                const active = alertSeverityFilter === option.id;
                return (
                  <button
                    key={option.id}
                    type="button"
                    onClick={() => setAlertSeverityFilter(option.id)}
                    aria-pressed={active}
                    className={`rounded-[8px] border px-2.5 py-1.5 text-xs font-semibold transition ${
                      active
                        ? "border-[#F0A04B] bg-[#FFE8CC] text-[#9C4F17] shadow-sm ring-1 ring-[#F0A04B]/40"
                        : "border-[#F0D2A8] bg-white text-[#486581] hover:border-[#E8B86D] hover:bg-[#FFFBF5]"
                    }`}
                  >
                    {option.label}
                  </button>
                );
              })}
            </div>
            <p className="text-[11px] font-semibold uppercase tracking-wide text-[#829AB1] pt-1">Status</p>
            <div className="flex flex-wrap gap-2">
              {(
                [
                  { id: "open" as const, label: "Open" },
                  { id: "acknowledged" as const, label: "Acknowledged" },
                  { id: "all" as const, label: "All statuses" },
                ] as const
              ).map((option) => {
                const active = alertStatusFilter === option.id;
                return (
                  <button
                    key={option.id}
                    type="button"
                    onClick={() => setAlertStatusFilter(option.id)}
                    aria-pressed={active}
                    className={`rounded-[8px] border px-2.5 py-1.5 text-xs font-semibold transition ${
                      active
                        ? "border-[#009877] bg-[#ECFDF5] text-[#047857] shadow-sm ring-1 ring-[#009877]/30"
                        : "border-[#D9E1EA] bg-white text-[#486581] hover:border-[#009877]/40 hover:bg-[#F5F7FA]"
                    }`}
                  >
                    {option.label}
                  </button>
                );
              })}
            </div>
          </div>

          {filteredDashboardAlerts.length === 0 ? (
            <div className="px-4 py-8 text-center text-sm text-[#627D98]">No alerts match the selected filters.</div>
          ) : (
            <div className="divide-y divide-[#E5EAF0]">
              {filteredDashboardAlerts.map((alert) => (
                <div key={alert.id} className="flex flex-wrap items-start gap-3 px-4 py-3">
                  <span
                    className={`inline-flex shrink-0 rounded-[8px] border px-2 py-0.5 text-[11px] font-semibold ${alertSeverityTone(alert.severity)}`}
                  >
                    {alertSeverityLabel(alert.severity)}
                  </span>
                  <span
                    className={`inline-flex shrink-0 rounded-[8px] border px-2 py-0.5 text-[11px] font-semibold capitalize ${alertStatusTone(alert.status)}`}
                  >
                    {alert.status.replace(/_/g, " ")}
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-semibold text-[#102A43]">{alert.title}</p>
                    <p className="mt-0.5 text-xs text-[#627D98] line-clamp-2">
                      {alert.formatted_message || alert.message}
                    </p>
                    <p className="mt-1 text-[11px] text-[#829AB1]">
                      {alert.alert_type_label || alert.alert_type.replace(/_/g, " ")}
                      {alert.source_reference ? ` · ${alert.source_reference}` : ""}
                      {alert.occurrences > 1 ? ` · ${alert.occurrences}×` : ""}
                    </p>
                  </div>
                  <div className="shrink-0 text-right text-[11px] text-[#829AB1]">
                    <p>Last seen</p>
                    <p className="font-semibold text-[#486581]">
                      {new Date(alert.last_seen_at || alert.first_seen_at).toLocaleString()}
                    </p>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      ) : null}

      {!isOwnRevenueDashboard && !embeddedPage && activeKpi === "all" ? (
        <section className="space-y-3">
          <div className="flex flex-wrap items-center gap-1 rounded-[10px] border border-[#D9E1EA] bg-white p-1">
            {DASH_TABS.map((tab) => {
              const active = dashTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => {
                    openDashTab(tab.id);
                  }}
                  className={`rounded-[8px] px-3 py-1.5 text-xs font-semibold transition ${
                    active
                      ? "bg-[#009877] text-white shadow-sm"
                      : "text-[#486581] hover:bg-[#F5F7FA] hover:text-[#102A43]"
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
            <p className="ml-auto hidden px-2 text-[11px] text-[#829AB1] sm:block">
              Tabs and shortcuts open here — no page redirect
            </p>
          </div>

          {dashTab === "overview" ? (
            <>
              <div className="grid grid-cols-1 gap-3 lg:grid-cols-12">
                <div className="rounded-[10px] border border-[#D9E1EA] bg-white p-3.5 lg:col-span-8">
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <h2 className="text-sm font-heading font-semibold text-[#102A43]">Revenue · 7 days</h2>
                    <button
                      type="button"
                      onClick={() => openAdminInDash("/admin/reports?type=revenue", "Reports")}
                      className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#0B69B7] hover:underline"
                    >
                      Full report <ExternalLink className="h-3 w-3" />
                    </button>
                  </div>
                  <div className="h-[220px]">
                    <ResponsiveContainer width="100%" height="100%">
                      <ComposedChart data={dailyRevenue} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#E5EAF0" />
                        <XAxis dataKey="day" tick={{ fill: "#486581", fontSize: 11 }} axisLine={false} tickLine={false} />
                        <YAxis tick={{ fill: "#486581", fontSize: 11 }} axisLine={false} tickLine={false} width={40} />
                        <Tooltip
                          contentStyle={{
                            background: "#FFFFFF",
                            border: "0.5px solid #D9E1EA",
                            borderRadius: "10px",
                            fontSize: 12,
                          }}
                        />
                        <Bar
                          dataKey="expected"
                          fill="#BFD9F5"
                          radius={[4, 4, 0, 0]}
                          name="3-day avg"
                          cursor="pointer"
                          onClick={() => openAdminInDash("/admin/reports?type=revenue", "Reports")}
                        />
                        <Line
                          type="monotone"
                          dataKey="actual"
                          stroke="#009877"
                          strokeWidth={2.5}
                          name="Actual"
                          dot={{ r: 3, cursor: "pointer", onClick: () => openAdminInDash("/admin/reports?type=revenue", "Reports") }}
                          activeDot={{
                            r: 5,
                            cursor: "pointer",
                            onClick: () => openAdminInDash("/admin/reports?type=revenue", "Reports"),
                          }}
                        />
                      </ComposedChart>
                    </ResponsiveContainer>
                  </div>
                </div>

                <div className="rounded-[10px] border border-[#D9E1EA] bg-white p-3.5 lg:col-span-4">
                  <div className="mb-3 flex items-center justify-between gap-2">
                    <h2 className="text-sm font-heading font-semibold text-[#102A43]">Revenue by service</h2>
                    <button
                      type="button"
                      onClick={() => openAdminInDash("/admin/reports?type=service_mix", "Reports")}
                      className="text-[11px] font-semibold text-[#0B69B7] hover:underline"
                    >
                      Mix →
                    </button>
                  </div>
                  {serviceRevenueRows.length === 0 ? (
                    <p className="py-8 text-center text-sm text-[#627D98]">No revenue yet.</p>
                  ) : (
                    <ul className="space-y-2.5">
                      {serviceRevenueRows.map((row, index) => {
                        const max = serviceRevenueRows[0]?.amount || 1;
                        const pct = Math.max(6, Math.round((row.amount / max) * 100));
                        return (
                          <li key={row.name}>
                            <button
                              type="button"
                              onClick={() => openAdminInDash("/admin/reports?type=service_mix", "Reports")}
                              className="w-full text-left"
                            >
                              <div className="mb-1 flex items-center justify-between gap-2 text-xs">
                                <span className="truncate font-semibold text-[#102A43] hover:text-[#0B69B7]">
                                  {row.name}
                                </span>
                                <span className="shrink-0 font-semibold text-[#486581]">
                                  {formatInr(row.amount)}
                                </span>
                              </div>
                              <div className="h-1.5 overflow-hidden rounded-full bg-[#F0F4F8]">
                                <div
                                  className="h-full rounded-full"
                                  style={{
                                    width: `${pct}%`,
                                    background: chartColors[index % chartColors.length],
                                  }}
                                />
                              </div>
                            </button>
                          </li>
                        );
                      })}
                    </ul>
                  )}
                </div>
              </div>

              <div className="grid grid-cols-1 gap-3 xl:grid-cols-12">
                <div className="rounded-[10px] border border-[#D9E1EA] bg-white p-3.5 xl:col-span-7">
                  <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h2 className="text-sm font-heading font-semibold text-[#102A43]">Pipeline</h2>
                      <p className="mt-0.5 text-xs text-[#627D98]">
                        {pipelineOpenTotal} open · {pipelineBreachedTotal} SLA breach
                        {pipelineBreachedTotal === 1 ? "" : "es"}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        onClick={() => openAdminInDash("/admin/reports?type=pipeline_sla", "Reports")}
                        className="text-xs font-semibold text-[#0B69B7] hover:underline"
                      >
                        SLA report
                      </button>
                      <button
                        type="button"
                      onClick={() => openNativeDashTab("pipeline")}
                      className="text-xs font-semibold text-[#0B69B7] hover:underline"
                    >
                      Kanban →
                    </button>
                    </div>
                  </div>
                  {pipelineOverview.length === 0 ? (
                    <p className="py-6 text-center text-sm text-[#627D98]">No pipeline data.</p>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full min-w-[520px] text-sm">
                        <thead className="bg-[#F5F7FA] text-[#486581]">
                          <tr>
                            <th className="px-2.5 py-2 text-left text-xs font-semibold">Stage</th>
                            <th className="px-2.5 py-2 text-right text-xs font-semibold">Open</th>
                            <th className="px-2.5 py-2 text-right text-xs font-semibold">Avg age</th>
                            <th className="px-2.5 py-2 text-right text-xs font-semibold">Breach</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-[#E5EAF0]">
                          {pipelineOverview.map((item) => (
                            <tr
                              key={item.stage}
                              className="cursor-pointer hover:bg-[#F8FCFF]"
                              onClick={() => openNativeDashTab("pipeline")}
                            >
                              <td className="px-2.5 py-2 font-medium text-[#102A43]">{item.stage}</td>
                              <td className="px-2.5 py-2 text-right text-[#334E68]">{item.openCases}</td>
                              <td className="px-2.5 py-2 text-right text-[#627D98]">{item.avgAge}</td>
                              <td className="px-2.5 py-2 text-right">
                                <span
                                  className={`font-semibold ${
                                    item.breached > 0 ? "text-[#B42318]" : "text-[#006F57]"
                                  }`}
                                >
                                  {item.breached}
                                </span>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>

                <div className="overflow-hidden rounded-[10px] border border-[#D9E1EA] bg-white xl:col-span-5">
                  <div className="flex items-center justify-between gap-2 border-b border-[#E5EAF0] px-3.5 py-3">
                    <h2 className="text-sm font-heading font-semibold text-[#102A43]">Recent cases</h2>
                    <button
                      type="button"
                      onClick={() => openDashTab("cases")}
                      className="text-xs font-semibold text-[#0B69B7] hover:underline"
                    >
                      All cases →
                    </button>
                  </div>
                  {recentApplications.length === 0 ? (
                    <p className="px-3.5 py-8 text-center text-sm text-[#627D98]">No applications yet.</p>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full text-sm">
                        <tbody className="divide-y divide-[#E5EAF0]">
                          {recentApplications.map((app) => {
                            const express = isExpressOrUrgentPlan(app.fee_plan_code, app.is_express);
                            return (
                            <tr
                              key={app.id}
                              className={`cursor-pointer hover:bg-[#F8FCFF] ${express ? "bg-[#FFF7ED]" : ""}`}
                              onClick={() =>
                                openAdminInDash(
                                  `/admin/my-cases?applicationId=${encodeURIComponent(String(app.id))}`,
                                  "My cases",
                                )
                              }
                            >
                              <td className="px-3.5 py-2.5">
                                <p className="inline-flex items-center gap-1.5 font-medium text-[#102A43]">
                                  {app.reference_number}
                                  {express ? <ExpressBadge compact /> : null}
                                </p>
                                <p className="text-[11px] text-[#627D98]">
                                  {(app.service_name || "—") + " · " + (app.customer_name || "—")}
                                </p>
                              </td>
                              <td className="px-3.5 py-2.5 text-right">
                                <span className="rounded-full bg-[#F0F4F8] px-2 py-0.5 text-[11px] font-semibold capitalize text-[#486581]">
                                  {String(app.application_status || "—").replace(/_/g, " ")}
                                </span>
                              </td>
                            </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2 rounded-[10px] border border-[#D9E1EA] bg-white px-3 py-2.5 text-xs">
                {isFounderView ? (
                  <button
                    type="button"
                    onClick={() => openAdminInDash("/admin/workload?tab=reassigns", "Workload")}
                    className={`inline-flex items-center gap-1.5 rounded-[8px] border px-2.5 py-1.5 font-semibold ${
                      Number(dashboardData?.pending_reassign_count || 0) > 0
                        ? "border-[#F0D2A8] bg-[#FFF8F1] text-[#9C4F17] hover:bg-[#FFF1E0]"
                        : "border-[#B6E3D8] bg-[#F0FDFA] text-[#0F766E] hover:bg-[#CCFBF1]"
                    }`}
                  >
                    <UserCog className="h-3.5 w-3.5" />
                    Pending reassigns {Number(dashboardData?.pending_reassign_count || 0)}
                  </button>
                ) : null}
                <button
                  type="button"
                  onClick={() => toggleKpi("alerts")}
                  className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#F0D2A8] bg-[#FFF8F1] px-2.5 py-1.5 font-semibold text-[#9C4F17] hover:bg-[#FFF1E0]"
                >
                  <AlertTriangle className="h-3.5 w-3.5" />
                  Critical {criticalSuperCriticalCount}
                  {superCriticalAlertCount > 0 ? ` · ${superCriticalAlertCount} super` : ""}
                </button>
                <button
                  type="button"
                  onClick={() => openAdminInDash("/admin/reports?type=audit", "Reports")}
                  className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#D9E1EA] bg-[#F8FAFC] px-2.5 py-1.5 font-semibold text-[#486581] hover:border-[#009877]/40 hover:text-[#102A43]"
                >
                  Audit success {healthExtras.auditSuccess}
                </button>
                <button
                  type="button"
                  onClick={() => openAdminInDash("/admin/reports?type=pipeline_sla", "Reports")}
                  className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#D9E1EA] bg-[#F8FAFC] px-2.5 py-1.5 font-semibold text-[#486581] hover:border-[#009877]/40 hover:text-[#102A43]"
                >
                  Avg process {healthExtras.avgProcessing}
                </button>
                <button
                  type="button"
                  onClick={() => openAdminInDash("/admin/team-performance", "Performance")}
                  className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#D9E1EA] bg-[#F8FAFC] px-2.5 py-1.5 font-semibold text-[#486581] hover:border-[#009877]/40 hover:text-[#102A43]"
                >
                  CSAT {healthExtras.csat}
                </button>
                {isFounderView ? (
                  <button
                    type="button"
                    onClick={() => openAdminInDash("/admin/security", "Security")}
                    className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#F2C7C3] bg-[#FFF1F0] px-2.5 py-1.5 font-semibold text-[#B42318] hover:bg-[#FFE8E6]"
                  >
                    Failed logins {failedLogins}
                  </button>
                ) : null}
                <div className="ml-auto flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => openDashTab("money")}
                    className="font-semibold text-[#0B69B7] hover:underline"
                  >
                    Money tab →
                  </button>
                  <button
                    type="button"
                    onClick={() => openDashTab("ops")}
                    className="font-semibold text-[#0B69B7] hover:underline"
                  >
                    Ops & setup →
                  </button>
                </div>
              </div>
            </>
          ) : null}

          {!embeddedPage && dashTab === "cases" ? (
            <div className="space-y-3">
              <div className="rounded-[10px] border border-[#D9E1EA] bg-white p-3.5">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="text-sm font-heading font-semibold text-[#102A43]">Cases by status</h2>
                    <p className="mt-0.5 text-xs text-[#627D98]">
                      Click a status to filter · click a row to open the case
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => openNativeDashTab("pipeline")}
                      className="text-xs font-semibold text-[#0B69B7] hover:underline"
                    >
                      Pipeline →
                    </button>
                    <button
                      type="button"
                      onClick={() => openNativeDashTab("workload")}
                      className="text-xs font-semibold text-[#0B69B7] hover:underline"
                    >
                      Workload →
                    </button>
                    <button
                      type="button"
                      onClick={() => openAdminInDash("/admin/reports?type=leads", "Reports")}
                      className="text-xs font-semibold text-[#0B69B7] hover:underline"
                    >
                      Leads report →
                    </button>
                  </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => setCaseStatusFilter(null)}
                    className={`rounded-[8px] border px-2.5 py-1.5 text-xs font-semibold ${
                      !caseStatusFilter
                        ? "border-[#009877] bg-[#009877]/10 text-[#006F57]"
                        : "border-[#D9E1EA] bg-white text-[#486581] hover:bg-[#F5F7FA]"
                    }`}
                  >
                    All ({applications.length})
                  </button>
                  {applicationStatusBreakdown.map((row) => {
                    const active = caseStatusFilter === row.name;
                    return (
                      <button
                        key={row.name}
                        type="button"
                        onClick={() => setCaseStatusFilter(active ? null : row.name)}
                        className={`rounded-[8px] border px-2.5 py-1.5 text-xs capitalize ${
                          active
                            ? "border-[#009877] bg-[#009877]/10 font-semibold text-[#006F57]"
                            : "border-[#D9E1EA] bg-white text-[#486581] hover:bg-[#F5F7FA]"
                        }`}
                      >
                        {row.name} · {row.count}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="overflow-hidden rounded-[10px] border border-[#D9E1EA] bg-white">
                {casesTabRows.length === 0 ? (
                  <p className="px-4 py-8 text-center text-sm text-[#627D98]">No cases for this filter.</p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[720px] text-sm">
                      <thead className="bg-[#F5F7FA] text-[#486581]">
                        <tr>
                          <th className="px-3 py-2 text-left font-semibold">Reference</th>
                          <th className="px-3 py-2 text-left font-semibold">Customer</th>
                          <th className="px-3 py-2 text-left font-semibold">Service</th>
                          <th className="px-3 py-2 text-left font-semibold">Status</th>
                          <th className="px-3 py-2 text-left font-semibold">Created</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E5EAF0] text-[#334E68]">
                        {casesTabRows.map((app) => {
                          const express = isExpressOrUrgentPlan(app.fee_plan_code, app.is_express);
                          return (
                          <tr
                            key={app.id}
                            className={`cursor-pointer hover:bg-[#F8FCFF] ${express ? "bg-[#FFF7ED]" : ""}`}
                            onClick={() =>
                              openAdminInDash(
                                `/admin/my-cases?applicationId=${encodeURIComponent(String(app.id))}`,
                                "My cases",
                              )
                            }
                          >
                            <td className="px-3 py-2.5 font-medium text-[#102A43]">
                              <span className="inline-flex items-center gap-1.5">
                                {app.reference_number}
                                {express ? <ExpressBadge compact /> : null}
                              </span>
                            </td>
                            <td className="px-3 py-2.5">{app.customer_name || "—"}</td>
                            <td className="px-3 py-2.5">{app.service_name || "—"}</td>
                            <td className="px-3 py-2.5 capitalize">
                              {String(app.application_status || "—").replace(/_/g, " ")}
                            </td>
                            <td className="px-3 py-2.5 text-xs text-[#627D98]">
                              {app.created_at
                                ? new Date(app.created_at).toLocaleDateString("en-GB", {
                                    day: "2-digit",
                                    month: "short",
                                    year: "numeric",
                                  })
                                : "—"}
                            </td>
                          </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>
          ) : null}

          {!embeddedPage && dashTab === "workload" ? (
            <DashboardChromeBridge onChrome={handleEmbedChrome}>
              <WorkloadView
                key={`workload-${workloadFocusNonce}-${workloadFocusTab || "default"}`}
                embedded
                ownChrome
                focusTab={workloadFocusTab}
              />
            </DashboardChromeBridge>
          ) : null}

          {!embeddedPage && dashTab === "pipeline" ? (
            <DashboardChromeBridge onChrome={handleEmbedChrome}>
              <KanbanView embedded ownChrome />
            </DashboardChromeBridge>
          ) : null}

          {!embeddedPage && dashTab === "money" ? (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
                {[
                  {
                    label: "Pending pay (current)",
                    value: formatInr(kpiSnapshot.pending_payments),
                    href: "/admin/reports?type=pending_payments",
                    action: () => toggleKpi("pending"),
                  },
                  {
                    label: "Revenue (this month)",
                    value: formatInr(thisMonthRevenue),
                    href: "/admin/reports?type=revenue",
                    action: () => toggleKpi("revenue"),
                  },
                  {
                    label: "Audit today",
                    value: formatInr(kpiSnapshot.audit_revenue_today ?? 0),
                    href: "/admin/reports?type=audit",
                    action: () => toggleKpi("audit"),
                  },
                  {
                    label: "Avg ticket (this month)",
                    value: formatInr(thisMonthAvgTicket),
                    href: "/admin/revenue",
                    action: () => toggleKpi("avg_ticket"),
                  },
                ].map((card) => (
                  <div
                    key={card.label}
                    className="rounded-[10px] border border-[#D9E1EA] bg-white px-3 py-2.5"
                  >
                    <p className="text-[11px] text-[#627D98]">{card.label}</p>
                    <p className="mt-0.5 text-lg font-heading font-semibold text-[#102A43]">{card.value}</p>
                    <div className="mt-2 flex flex-wrap gap-2 text-[11px]">
                      <button
                        type="button"
                        onClick={card.action}
                        className="font-semibold text-[#006F57] hover:underline"
                      >
                        Filter KPI
                      </button>
                      <button
                        type="button"
                        onClick={() => openAdminInDash(card.href, card.label.includes("ticket") ? "Revenue" : "Reports")}
                        className="font-semibold text-[#0B69B7] hover:underline"
                      >
                        Detail →
                      </button>
                    </div>
                  </div>
                ))}
              </div>

              <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
                <div className="rounded-[10px] border border-[#D9E1EA] bg-white p-3.5">
                  <div className="mb-3 flex items-center justify-between gap-2">
                    <h2 className="text-sm font-heading font-semibold text-[#102A43]">Pending by service</h2>
                    <button
                      type="button"
                      onClick={() => openAdminInDash("/admin/revenue?tab=pending", "Revenue")}
                      className="text-xs font-semibold text-[#0B69B7] hover:underline"
                    >
                      Outstanding →
                    </button>
                  </div>
                  {pendingByService.length === 0 ? (
                    <p className="py-6 text-center text-sm text-[#627D98]">Nothing pending.</p>
                  ) : (
                    <ul className="space-y-2">
                      {pendingByService.map((row) => (
                        <li key={row.name}>
                          <button
                            type="button"
                            onClick={() => {
                              setActiveKpi("pending");
                              setPendingServiceFilter(row.name);
                            }}
                            className="flex w-full items-center justify-between gap-2 rounded-[8px] border border-[#F0D2A8] bg-[#FFF8F1] px-3 py-2 text-left text-xs hover:bg-[#FFF1E0]"
                          >
                            <span className="font-semibold text-[#102A43]">{row.name}</span>
                            <span className="text-[#627D98]">
                              {row.count} · {formatInr(row.duePence / 100)}
                            </span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div className="rounded-[10px] border border-[#D9E1EA] bg-white p-3.5">
                  <div className="mb-3 flex items-center justify-between gap-2">
                    <h2 className="text-sm font-heading font-semibold text-[#102A43]">Top services</h2>
                    <button
                      type="button"
                      onClick={() => openAdminInDash("/admin/reports?type=service_mix", "Reports")}
                      className="text-xs font-semibold text-[#0B69B7] hover:underline"
                    >
                      Service mix →
                    </button>
                  </div>
                  {serviceRevenueRows.length === 0 ? (
                    <p className="py-6 text-center text-sm text-[#627D98]">No revenue yet.</p>
                  ) : (
                    <ul className="space-y-2">
                      {serviceRevenueRows.map((row) => (
                        <li key={row.name}>
                          <button
                            type="button"
                            onClick={() => openAdminInDash("/admin/reports?type=service_mix", "Reports")}
                            className="flex w-full items-center justify-between gap-2 rounded-[8px] border border-[#D9E1EA] px-3 py-2 text-left text-xs hover:bg-[#F8FCFF]"
                          >
                            <span className="font-semibold text-[#102A43]">{row.name}</span>
                            <span className="font-semibold text-[#486581]">{formatInr(row.amount)}</span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>

              <div className="flex flex-wrap gap-2">
                <button type="button" onClick={() => openAdminInDash("/admin/revenue?tab=pending", "Revenue")} className="inline-flex items-center gap-1.5 rounded-[8px] bg-[#009877] px-3 py-2 text-xs font-semibold text-white hover:bg-[#007B61]">
                  <Landmark className="h-3.5 w-3.5" /> Outstanding
                </button>
                <button type="button" onClick={() => openAdminInDash("/admin/revenue", "Revenue")} className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#D9E1EA] bg-white px-3 py-2 text-xs font-semibold text-[#102A43] hover:bg-[#F5F7FA]">
                  <Landmark className="h-3.5 w-3.5" /> Revenue
                </button>
                <button type="button" onClick={() => openAdminInDash("/admin/reports", "Reports")} className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#D9E1EA] bg-white px-3 py-2 text-xs font-semibold text-[#102A43] hover:bg-[#F5F7FA]">
                  <PieChartIcon className="h-3.5 w-3.5" /> All reports
                </button>
                <button type="button" onClick={() => openAdminInDash("/admin/easyfly/revenue", "EasyFly revenue")} className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#D9E1EA] bg-white px-3 py-2 text-xs font-semibold text-[#102A43] hover:bg-[#F5F7FA]">
                  <Plane className="h-3.5 w-3.5" /> EasyFly revenue
                </button>
              </div>
            </div>
          ) : null}

          {!embeddedPage && dashTab === "ops" ? (
            <div className="space-y-4">
              {CONSOLE_LINKS.map((group) => (
                <div key={group.group} className="rounded-[10px] border border-[#D9E1EA] bg-white p-3.5">
                  <h2 className="mb-3 text-sm font-heading font-semibold text-[#102A43]">{group.group}</h2>
                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
                    {group.items.map((item) => {
                      const Icon = item.icon;
                      return (
                        <button
                          key={item.href}
                          type="button"
                          onClick={() => openAdminInDash(item.href, item.label)}
                          className="flex items-start gap-2.5 rounded-[10px] border border-[#D9E1EA] px-3 py-2.5 text-left transition hover:border-[#009877]/40 hover:bg-[#F8FCFF]"
                        >
                          <span className="mt-0.5 rounded-lg bg-[#009877]/10 p-1.5 text-[#009877]">
                            <Icon className="h-3.5 w-3.5" />
                          </span>
                          <span className="min-w-0">
                            <span className="block text-xs font-semibold text-[#102A43]">{item.label}</span>
                            <span className="block text-[11px] text-[#829AB1]">{item.hint}</span>
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          ) : null}
        </section>
      ) : null}

      {isOpsView && (
        <div className="bg-white rounded-[10px] border-[0.5px] border-[#D9E1EA] p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <h2 className="text-base font-heading font-semibold text-[#102A43]">My Assigned Tasks</h2>
            <button type="button" onClick={() => openAdminInDash("/admin/my-cases", "My cases")} className="text-sm font-semibold text-[#0B69B7] hover:underline">
              My cases →
            </button>
          </div>
          <div className="space-y-2">
            {taskItems.filter(
              (t) =>
                staffIdsMatch(t.assigned_staff, adminUser?.id) &&
                pendingTaskStatuses.has(String(t.status || "").toLowerCase()),
            ).length === 0 ? (
              <p className="text-sm text-[#627D98]">
                No pending tasks assigned to you. Check My Active Cases for completed work.
              </p>
            ) : (
              taskItems
                .filter(
                  (t) =>
                    staffIdsMatch(t.assigned_staff, adminUser?.id) &&
                    pendingTaskStatuses.has(String(t.status || "").toLowerCase()),
                )
                .slice()
                .sort(compareExpressFirst)
                .map((task) => (
                  <div
                    key={task.id}
                    className={`border-[0.5px] rounded-[10px] px-3 py-2.5 flex items-center justify-between gap-3 ${
                      taskIsExpress(task)
                        ? "bg-[#FFF7ED] border-[#C2410C]/40"
                        : "bg-[#F8FAFC] border-[#D9E1EA]"
                    }`}
                  >
                    <div>
                      <p className="text-[#102A43] text-sm font-medium inline-flex items-center gap-1.5">
                        {taskIsExpress(task) ? <ExpressBadge compact /> : null}
                        {task.application_reference}
                      </p>
                      <p className="text-xs text-[#627D98] capitalize">
                        {task.task_type.replace(/_/g, " ")} • {task.customer_name || "—"}
                      </p>
                      <p className="text-xs text-[#627D98]">Due: {formatTaskDeadline(task.deadline)}</p>
                    </div>
                    <div className="flex gap-2 flex-wrap justify-end">
                      <span className="rounded-full bg-[#009877]/12 px-2.5 py-1 text-[11px] text-[#006F57]">
                        {formatTaskStatusLabel(task.status)}
                      </span>
                      <span className="rounded-full bg-[#B87333]/12 px-2.5 py-1 text-[11px] text-[#9C4F17]">
                        {task.priority}
                      </span>
                      <button
                        className="text-xs bg-[#33A1FD]/12 text-[#0B69B7] border-[0.5px] border-[#33A1FD]/35 px-2 py-1 rounded-full"
                        onClick={() => handleOpenCase(task.id)}
                      >
                        Open Case
                      </button>
                    </div>
                  </div>
                ))
            )}
          </div>
        </div>
      )}

      {!isFounderView && !isOpsView && !isOwnRevenueDashboard && !embeddedPage && (
        <div className="bg-white rounded-[10px] border-[0.5px] border-[#D9E1EA] px-4 py-3">
          <p className="text-sm text-[#486581]">
            Read-only mode active for this role. Strategic reports remain restricted to Admin / CEO and
            Operations Manager.
          </p>
        </div>
      )}
    </div>
  );
}
