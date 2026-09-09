"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  getAdminDashboardOverview,
  getStaffAccuracyAll,
  listAdminApplications,
  getPaymentReminderLogs,
  sendPaymentReminder,
  sendBulkPaymentReminders,
  type AdminApplication,
  type AdminApplicationDocument,
  type AdminDashboardOverview,
  type PaymentReminderLog,
  type StaffAccuracyRow,
} from "@/lib/admin-auth";
import { SlideOverPanel } from "@/components/console/kanban/SlideOverPanel";
import { loadAdminCaseSlideOver, adminApplicationToKanbanCase } from "@/components/console/kanban/caseSlideOver";
import { type PipelineCase } from "@/lib/kanban";
import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  PieChart,
  Pie,
  Cell,
  BarChart,
  Bar,
  Legend,
} from "recharts";
import {
  Lock,
  BarChart3,
  IndianRupee,
  Users,
  Clock,
  Activity,
  Workflow,
  ShieldCheck,
  Layers,
  Send,
  ExternalLink,
  X,
  Bell,
  ChevronLeft,
  ChevronRight,
  Table2,
  PieChartIcon,
  Mail,
} from "lucide-react";
import toast from "react-hot-toast";
import { useAdminAuth } from "@/context/AdminAuthContext";
import { useAdminModuleAccess } from "@/hooks/useAdminModuleAccess";
import { useSetAdminPageChrome } from "@/components/console/AdminPageChromeContext";
import { useAdminEmbedQuery, useIsAdminEmbedded } from "@/lib/admin-embed-query";

type ReportPeriod = "today" | "week" | "month" | "last_30" | "last_month" | "last_year" | "custom" | "all";
type ReportType =
  | "revenue"
  | "leads"
  | "pending_payments"
  | "staff_performance"
  | "pipeline_sla"
  | "audit"
  | "service_mix";

const filterFieldClass =
  "mt-1 w-full rounded-[8px] border border-[#D9E1EA] bg-white px-2.5 py-1.5 text-sm text-[#102A43]";

const CHART_COLORS = ["#009877", "#33A1FD", "#B87333", "#0F766E", "#D9E1EA", "#5F3DC4"];

const REPORT_OPTIONS: { id: ReportType; label: string; description: string; icon: typeof IndianRupee }[] = [
  {
    id: "revenue",
    label: "Revenue summary",
    description: "Daily/monthly collections and earnings trend",
    icon: IndianRupee,
  },
  {
    id: "leads",
    label: "Leads & conversion",
    description: "Lead volume, converted cases, conversion rate",
    icon: Users,
  },
  {
    id: "pending_payments",
    label: "Pending payments",
    description: "Who still owes — assessment fee, service balance, or quoted fee",
    icon: Clock,
  },
  {
    id: "staff_performance",
    label: "Staff performance",
    description: "Accuracy, assigned, completed, pending workload",
    icon: Activity,
  },
  {
    id: "pipeline_sla",
    label: "Pipeline & SLA",
    description: "Open cases by stage and SLA breaches",
    icon: Workflow,
  },
  {
    id: "audit",
    label: "Assessment outcomes",
    description: "Document check success ratio and assessment fee revenue",
    icon: ShieldCheck,
  },
  {
    id: "service_mix",
    label: "Service mix",
    description: "Revenue and case count by service type",
    icon: Layers,
  },
];

const PENDING_PAY_STATUSES = new Set([
  "payment_pending",
  "pending_quote",
  "quoted",
  "final_submission_pending",
]);

const PAID_STATUSES = new Set([
  "paid",
  "payment_received",
  "completed",
  "dispatched",
  "approved",
  "submitted",
]);

function formatInr(amount: number) {
  return `₹${amount.toLocaleString("en-IN")}`;
}

function startOfToday() {
  const d = new Date();
  d.setHours(0, 0, 0, 0);
  return d;
}

function endOfToday() {
  const d = new Date();
  d.setHours(23, 59, 59, 999);
  return d;
}

function daysAgo(n: number) {
  const d = startOfToday();
  d.setDate(d.getDate() - n);
  return d;
}

function toDateInput(date: Date) {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function parseDateInput(value: string, atEnd = false) {
  if (!value) return null;
  const date = new Date(`${value}T${atEnd ? "23:59:59.999" : "00:00:00"}`);
  return Number.isNaN(date.getTime()) ? null : date;
}

function appCreatedAt(app: AdminApplication) {
  const raw = app.created_at || app.application_date;
  if (!raw) return null;
  const date = new Date(raw);
  return Number.isNaN(date.getTime()) ? null : date;
}

type PeriodBounds = { start: Date | null; end: Date | null };

function startOfThisMonth() {
  const d = new Date();
  d.setDate(1);
  d.setHours(0, 0, 0, 0);
  return d;
}

function getPeriodBounds(period: ReportPeriod, customFrom: string, customTo: string): PeriodBounds {
  const now = new Date();
  if (period === "all") return { start: null, end: null };
  if (period === "today") return { start: startOfToday(), end: endOfToday() };
  if (period === "week") return { start: daysAgo(6), end: endOfToday() };
  if (period === "month") return { start: startOfThisMonth(), end: endOfToday() };
  if (period === "last_30") return { start: daysAgo(29), end: endOfToday() };
  if (period === "last_month") {
    const firstThisMonth = new Date(now.getFullYear(), now.getMonth(), 1);
    const end = new Date(firstThisMonth.getTime() - 1);
    const start = new Date(end.getFullYear(), end.getMonth(), 1);
    start.setHours(0, 0, 0, 0);
    end.setHours(23, 59, 59, 999);
    return { start, end };
  }
  if (period === "last_year") {
    const year = now.getFullYear() - 1;
    return {
      start: new Date(year, 0, 1),
      end: new Date(year, 11, 31, 23, 59, 59, 999),
    };
  }
  let start = parseDateInput(customFrom, false);
  let end = parseDateInput(customTo, true);
  if (start && end && start > end) {
    const swap = start;
    start = parseDateInput(customTo, false);
    end = new Date(swap);
    end.setHours(23, 59, 59, 999);
  }
  return { start: start || startOfThisMonth(), end: end || endOfToday() };
}

function periodLabel(period: ReportPeriod, customFrom: string, customTo: string) {
  if (period === "today") return "Today";
  if (period === "week") return "Last 7 days";
  if (period === "month") return "This month";
  if (period === "last_30") return "Last 30 days";
  if (period === "last_month") return "Last month";
  if (period === "last_year") return "Last year";
  if (period === "all") return "All time";
  if (period === "custom") return customFrom && customTo ? `${customFrom} → ${customTo}` : "Custom dates";
  return "This month";
}

function inPeriod(date: Date | null, period: ReportPeriod, bounds: PeriodBounds) {
  if (!date) return period === "all";
  if (period === "all") return true;
  if (bounds.start && date < bounds.start) return false;
  if (bounds.end && date > bounds.end) return false;
  return true;
}

function inCalendarToday(date: Date | null) {
  return Boolean(date && date >= startOfToday());
}

function truncateTick(value: unknown, max = 10) {
  const text = String(value ?? "");
  return text.length > max ? `${text.slice(0, Math.max(1, max - 1))}…` : text;
}

function moneyTick(value: unknown) {
  const amount = Number(value || 0);
  if (Math.abs(amount) >= 100000) return `${Math.round(amount / 1000)}k`;
  if (Math.abs(amount) >= 1000) return `${(amount / 1000).toFixed(amount % 1000 === 0 ? 0 : 1)}k`;
  return String(Math.round(amount));
}

function isPaidApplication(app: AdminApplication) {
  const status = String(app.application_status || "").toLowerCase();
  return (
    Boolean(app.payment_confirmed) ||
    String(app.full_payment_status || "").toLowerCase() === "paid" ||
    PAID_STATUSES.has(status)
  );
}

function isAuditPaid(app: AdminApplication) {
  const payment = String(app.audit_payment_status || "").toLowerCase();
  return Boolean(app.audit_fee_paid) || payment === "paid" || payment === "succeeded";
}

/** What the customer still owes, and which payment type. */
function getPendingPaymentDetail(app: AdminApplication): {
  amountPence: number;
  kind: "Assessment fee" | "Service balance" | "Quoted fee" | "Full payment" | "Paid" | "No amount set";
  kindKey: "assessment" | "service" | "quote" | "full" | "none";
} {
  const amountDue = Math.max(0, Number(app.amount_due_pence || 0));
  const auditFee = Math.max(0, Number(app.audit_fee_pence || 0));
  const auditPaid = isAuditPaid(app);
  const fullPaid = isPaidApplication(app);
  const quotePence = Math.max(
    0,
    Number(app.quote_amount_pence || 0) || Math.round(Number(app.quoted_fee || 0) * 100),
  );
  const status = String(app.application_status || "").toLowerCase();
  const quoteStatus = String(app.quote_status || "").toLowerCase();
  const fullStatus = String(app.full_payment_status || "").toLowerCase();

  if (fullPaid) {
    return { amountPence: 0, kind: "Paid", kindKey: "none" };
  }
  if (amountDue > 0) {
    if (!auditPaid && auditFee > 0 && amountDue === auditFee) {
      return { amountPence: amountDue, kind: "Assessment fee", kindKey: "assessment" };
    }
    return { amountPence: amountDue, kind: "Service balance", kindKey: "service" };
  }
  if (!auditPaid && auditFee > 0) {
    return { amountPence: auditFee, kind: "Assessment fee", kindKey: "assessment" };
  }
  if (
    quotePence > 0 &&
    (PENDING_PAY_STATUSES.has(status) || ["quoted", "pending_quote"].includes(quoteStatus))
  ) {
    return { amountPence: quotePence, kind: "Quoted fee", kindKey: "quote" };
  }
  if (PENDING_PAY_STATUSES.has(status) || fullStatus === "pending" || fullStatus === "unpaid") {
    const fallback =
      Math.max(
        0,
        Number(app.service_total_pence || 0) ||
          Number(app.fee_plan_fee_pence || 0) ||
          Math.round(Number(app.quoted_fee || 0) * 100),
      ) || 0;
    return {
      amountPence: fallback,
      kind: "Full payment",
      kindKey: "full",
    };
  }
  return { amountPence: 0, kind: "No amount set", kindKey: "none" };
}

function isPendingPayment(app: AdminApplication) {
  if (isPaidApplication(app)) return false;
  const pending = getPendingPaymentDetail(app);
  const status = String(app.application_status || "").toLowerCase();
  return pending.amountPence > 0 || PENDING_PAY_STATUSES.has(status);
}

function pendingKindTone(kindKey: string) {
  switch (kindKey) {
    case "assessment":
      return "bg-[#E6F7F2] text-[#0F766E] border-[#B6E3D8]";
    case "service":
      return "bg-[#FFF1E0] text-[#9C4F17] border-[#F0D2A8]";
    case "quote":
      return "bg-[#EFF6FF] text-[#1A56DB] border-[#BFDBFE]";
    case "full":
      return "bg-[#FDECEC] text-[#B42318] border-[#F1A7A0]";
    default:
      return "bg-[#F5F7FA] text-[#627D98] border-[#D9E1EA]";
  }
}

/** Best available paid service amount in £. */
function appPaidGbp(app: AdminApplication) {
  if (!isPaidApplication(app)) return 0;
  const pence = Number(
    app.service_total_pence ||
      app.fee_plan_fee_pence ||
      app.quote_amount_pence ||
      (typeof app.quoted_fee === "number" ? app.quoted_fee * 100 : 0) ||
      0,
  );
  return Number.isFinite(pence) ? Math.max(0, pence) / 100 : 0;
}

function appAuditGbp(app: AdminApplication) {
  if (!isAuditPaid(app)) return 0;
  const pence = Number(app.audit_fee_pence || 0);
  return Number.isFinite(pence) ? Math.max(0, pence) / 100 : 0;
}

function dayKey(date: Date) {
  return date.toISOString().slice(0, 10);
}

function monthKey(date: Date) {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}`;
}

function eachDay(start: Date, end: Date) {
  const days: Date[] = [];
  const cursor = new Date(start);
  cursor.setHours(0, 0, 0, 0);
  const last = new Date(end);
  last.setHours(0, 0, 0, 0);
  const maxDays = 800;
  while (cursor <= last && days.length < maxDays) {
    days.push(new Date(cursor));
    cursor.setDate(cursor.getDate() + 1);
  }
  return days;
}

function weekStartKey(date: Date) {
  const week = new Date(date);
  week.setHours(0, 0, 0, 0);
  const weekday = week.getDay();
  week.setDate(week.getDate() - (weekday === 0 ? 6 : weekday - 1));
  return dayKey(week);
}

function monthLabel(key: string) {
  const [year, month] = key.split("-");
  return new Date(Number(year), Number(month) - 1, 1).toLocaleString(undefined, {
    month: "short",
    year: "2-digit",
  });
}

function buildDailyRevenueSeries(apps: AdminApplication[], bounds: PeriodBounds) {
  const end = bounds.end ? new Date(bounds.end) : new Date();
  const start = bounds.start ? new Date(bounds.start) : startOfThisMonth();
  const days = eachDay(start, end);
  const span = Math.max(days.length, 1);
  const bucket: "day" | "week" | "month" = span > 180 ? "month" : span > 45 ? "week" : "day";

  const bucketOf = (date: Date) => {
    if (bucket === "month") return monthKey(date);
    if (bucket === "week") return weekStartKey(date);
    return dayKey(date);
  };
  const labelOf = (key: string) => {
    if (bucket === "month") return monthLabel(key);
    return key.slice(5);
  };

  const map = new Map<string, number>();
  for (const day of days) {
    const key = bucketOf(day);
    if (!map.has(key)) map.set(key, 0);
  }
  for (const app of apps) {
    const created = appCreatedAt(app);
    if (!created || !isPaidApplication(app)) continue;
    const key = bucketOf(created);
    if (!map.has(key)) continue;
    map.set(key, (map.get(key) || 0) + appPaidGbp(app));
  }
  const keys = Array.from(map.keys());
  return keys.map((key, index) => {
    const windowKeys = keys.slice(Math.max(0, index - 2), index + 1);
    const expected =
      windowKeys.length > 0 ? windowKeys.reduce((sum, item) => sum + (map.get(item) || 0), 0) / windowKeys.length : 0;
    return {
      day: labelOf(key),
      fullDay: key,
      actual: Number((map.get(key) || 0).toFixed(2)),
      expected: Number(expected.toFixed(2)),
    };
  });
}

function buildMonthlyRevenueSeries(apps: AdminApplication[], bounds: PeriodBounds) {
  const map = new Map<string, number>();
  if (bounds.start && bounds.end) {
    const cursor = new Date(bounds.start.getFullYear(), bounds.start.getMonth(), 1);
    const last = new Date(bounds.end.getFullYear(), bounds.end.getMonth(), 1);
    while (cursor <= last) {
      map.set(monthKey(cursor), 0);
      cursor.setMonth(cursor.getMonth() + 1);
    }
  } else {
    for (let i = 11; i >= 0; i -= 1) {
      const month = new Date();
      month.setDate(1);
      month.setMonth(month.getMonth() - i);
      map.set(monthKey(month), 0);
    }
  }
  for (const app of apps) {
    const created = appCreatedAt(app);
    if (!created || !isPaidApplication(app)) continue;
    const key = monthKey(created);
    if (!map.has(key)) continue;
    map.set(key, (map.get(key) || 0) + appPaidGbp(app));
  }
  return Array.from(map.entries()).map(([month, revenue]) => ({
    month: monthLabel(month),
    revenue: Number(revenue.toFixed(2)),
    fullMonth: month,
  }));
}

function buildServiceRevenueSeries(apps: AdminApplication[]) {
  const map = new Map<string, number>();
  for (const app of apps) {
    if (!isPaidApplication(app)) continue;
    const name = app.service_name || "Other";
    map.set(name, (map.get(name) || 0) + appPaidGbp(app));
  }
  return Array.from(map.entries())
    .map(([name, value]) => ({
      name: name.length > 22 ? `${name.slice(0, 20)}…` : name,
      fullName: name,
      value: Number(value.toFixed(2)),
    }))
    .filter((row) => row.value > 0)
    .sort((a, b) => b.value - a.value)
    .slice(0, 8);
}

function MetricCard({
  label,
  value,
  hint,
  active = false,
  onClick,
}: {
  label: string;
  value: string;
  hint?: string;
  active?: boolean;
  onClick?: () => void;
}) {
  const interactive = Boolean(onClick);
  const className = `rounded-[12px] border bg-white p-4 text-left shadow-sm transition ${
    active
      ? "border-[#009877] ring-1 ring-[#009877]/30 bg-[#009877]/5"
      : "border-[#D9E1EA]"
  } ${interactive ? "cursor-pointer hover:border-[#009877]/40 hover:bg-[#F8FAFC]" : ""}`;

  if (!interactive) {
    return (
      <div className={className}>
        <p className="text-xs font-medium uppercase tracking-wide text-[#627D98]">{label}</p>
        <p className="mt-2 text-xl font-heading font-semibold text-[#102A43]">{value}</p>
        {hint ? <p className="mt-1 text-[11px] text-[#829AB1]">{hint}</p> : null}
      </div>
    );
  }

  return (
    <button type="button" onClick={onClick} aria-pressed={active} className={className}>
      <p className="text-xs font-medium uppercase tracking-wide text-[#627D98]">{label}</p>
      <p className="mt-2 text-xl font-heading font-semibold text-[#102A43]">{value}</p>
      <p className="mt-1 text-[11px] text-[#829AB1]">{active ? "Filtering table" : hint || "Click to filter"}</p>
    </button>
  );
}

function ChartBox({
  title,
  height = 280,
  className = "",
  children,
}: {
  title: string;
  height?: number;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div className={`rounded-[10px] border border-[#E5EAF0] bg-white p-3 ${className}`}>
      <p className="mb-2 truncate text-sm font-semibold text-[#102A43]">{title}</p>
      <div className="relative w-full min-w-0" style={{ height }}>
        {children}
      </div>
    </div>
  );
}

const CHART_MARGIN = { top: 12, right: 16, left: 8, bottom: 8 };
const CATEGORY_X_AXIS = {
  interval: 0 as const,
  angle: -35,
  textAnchor: "end" as const,
  height: 62,
  tick: { fill: "#486581", fontSize: 10 },
};
const TOOLTIP_STYLE = { background: "#FFFFFF", border: "0.5px solid #D9E1EA", borderRadius: "12px" };
const TICK_STYLE = { fill: "#486581", fontSize: 11 };

export default function ReportsPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const embedQuery = useAdminEmbedQuery();
  const isEmbedded = useIsAdminEmbedded();
  const embedParams = useMemo(() => new URLSearchParams(embedQuery), [embedQuery]);
  const { adminUser } = useAdminAuth();
  const { canAccess, accessReady } = useAdminModuleAccess("/admin/reports");
  const canViewReports = canAccess;
  const canViewStaffAccuracy = adminUser?.role === "admin" || adminUser?.role === "ops_manager";

  const initialType = (searchParams.get("type") || embedParams.get("type") || "revenue") as ReportType;
  const [reportType, setReportTypeState] = useState<ReportType>(
    REPORT_OPTIONS.some((o) => o.id === initialType) ? initialType : "revenue",
  );
  const [period, setPeriod] = useState<ReportPeriod>("month");
  const [customFrom, setCustomFrom] = useState(() => toDateInput(startOfThisMonth()));
  const [customTo, setCustomTo] = useState(() => toDateInput(new Date()));
  const [serviceFilter, setServiceFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [kpiFilter, setKpiFilter] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  // ── Pending payments overlay state ──
  const [pendingTab, setPendingTab] = useState<"table" | "chart">("table");
  const [pendingPage, setPendingPage] = useState(0);
  const [pendingPerPage, setPendingPerPage] = useState<25 | 50 | 100>(25);
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
  const [reminderModalAppId, setReminderModalAppId] = useState<number | null>(null);
  const [reminderModalBulk, setReminderModalBulk] = useState(false);
  const [reminderChannel, setReminderChannel] = useState<"email" | "sms" | "whatsapp">("email");
  const [reminderMessage, setReminderMessage] = useState("");
  const [reminderSending, setReminderSending] = useState(false);
  const [reminderLogs, setReminderLogs] = useState<Record<string, PaymentReminderLog>>({});
  const [reminderLogsLoading, setReminderLogsLoading] = useState(false);
  const [slideOverAppId, setSlideOverAppId] = useState<number | null>(null);
  const [slideOverCaseData, setSlideOverCaseData] = useState<PipelineCase | null>(null);
  const [slideOverDetails, setSlideOverDetails] = useState<AdminApplication | null>(null);
  const [slideOverDocuments, setSlideOverDocuments] = useState<AdminApplicationDocument[]>([]);
  const [slideOverLoading, setSlideOverLoading] = useState(false);
  const [slideOverDetailsError, setSlideOverDetailsError] = useState<string | null>(null);
  const [slideOverDocumentsError, setSlideOverDocumentsError] = useState<string | null>(null);

  const [dashboardData, setDashboardData] = useState<AdminDashboardOverview | null>(null);
  const [accuracyRows, setAccuracyRows] = useState<StaffAccuracyRow[]>([]);
  const [applications, setApplications] = useState<AdminApplication[]>([]);

  const setReportType = useCallback(
    (next: ReportType) => {
      setReportTypeState(next);
      setKpiFilter(null);
      if (isEmbedded) return;
      const params = new URLSearchParams(searchParams.toString());
      params.set("type", next);
      router.replace(`/admin/reports?${params.toString()}`, { scroll: false });
    },
    [isEmbedded, router, searchParams],
  );

  const toggleKpi = useCallback((key: string) => {
    setKpiFilter((current) => (current === key ? null : key));
  }, []);

  useEffect(() => {
    const next = (searchParams.get("type") || embedParams.get("type")) as ReportType | null;
    if (!next || !REPORT_OPTIONS.some((o) => o.id === next)) return;
    setReportTypeState(next);
  }, [embedParams, searchParams]);

  const loadReports = useCallback(async () => {
    if (!canViewReports) return;
    setLoading(true);
    try {
      const [overview, apps] = await Promise.all([
        getAdminDashboardOverview(),
        listAdminApplications(),
      ]);
      setDashboardData(overview);
      setApplications(apps);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to load reports data.");
    } finally {
      setLoading(false);
    }
  }, [canViewReports]);

  // Reset pending page when per-page changes
  useEffect(() => {
    setPendingPage(0);
  }, [pendingPerPage]);

  // Reset selection when data or filter changes
  useEffect(() => {
    setSelectedIds(new Set());
  }, [kpiFilter, reportType]);

  useEffect(() => {
    void loadReports();
  }, [loadReports]);

  const serviceOptions = useMemo(
    () =>
      Array.from(new Set(applications.map((app) => app.service_name).filter(Boolean) as string[])).sort(),
    [applications],
  );

  const statusOptions = useMemo(
    () =>
      Array.from(
        new Set(applications.map((app) => String(app.application_status || "").toLowerCase()).filter(Boolean)),
      ).sort(),
    [applications],
  );

  const periodBounds = useMemo(
    () => getPeriodBounds(period, customFrom, customTo),
    [period, customFrom, customTo],
  );

  useEffect(() => {
    if (!canViewStaffAccuracy) {
      setAccuracyRows([]);
      return;
    }
    const start = periodBounds.start || new Date("2020-01-01");
    const end = periodBounds.end || new Date();
    void getStaffAccuracyAll(toDateInput(start), toDateInput(end))
      .then((payload) => setAccuracyRows(payload.results || []))
      .catch(() => setAccuracyRows([]));
  }, [canViewStaffAccuracy, periodBounds]);

  const filteredApps = useMemo(() => {
    return applications.filter((app) => {
      const created = appCreatedAt(app);
      if (!inPeriod(created, period, periodBounds)) return false;
      if (serviceFilter !== "all" && app.service_name !== serviceFilter) return false;
      if (statusFilter !== "all" && String(app.application_status || "").toLowerCase() !== statusFilter) {
        return false;
      }
      return true;
    });
  }, [applications, period, periodBounds, serviceFilter, statusFilter]);

  const pipelineOverview = dashboardData?.pipeline_overview ?? [];
  const staffMembers = dashboardData?.staff_members ?? [];

  // ── Fetch reminder logs when pending apps change ──
  useEffect(() => {
    if (reportType !== "pending_payments" || !applications.length) return;
    const pendingFiltered = applications.filter(isPendingPayment).filter((app) => {
      const pending = getPendingPaymentDetail(app);
      return pending.amountPence > 0 || PENDING_PAY_STATUSES.has(String(app.application_status || "").toLowerCase());
    });
    if (!pendingFiltered.length) return;
    const ids = pendingFiltered.map((app) => app.id);
    setReminderLogsLoading(true);
    void getPaymentReminderLogs(ids)
      .then((logs) => setReminderLogs(logs))
      .catch(() => {})
      .finally(() => setReminderLogsLoading(false));
  }, [applications, reportType]);

  // ── Load SlideOverPanel details ──
  useEffect(() => {
    if (!slideOverAppId) {
      setSlideOverCaseData(null);
      setSlideOverDetails(null);
      setSlideOverDocuments([]);
      setSlideOverDetailsError(null);
      setSlideOverDocumentsError(null);
      return;
    }
    setSlideOverLoading(true);
    loadAdminCaseSlideOver(slideOverAppId)
      .then((payload) => {
        setSlideOverCaseData(payload.caseData);
        setSlideOverDetails(payload.details);
        setSlideOverDocuments(payload.documents);
        setSlideOverDetailsError(payload.detailsError);
        setSlideOverDocumentsError(payload.documentsError);
      })
      .catch((error) => {
        console.error("Failed to load case details:", error);
        toast.error(error instanceof Error ? error.message : "Failed to load case details.");
      })
      .finally(() => setSlideOverLoading(false));
  }, [slideOverAppId]);

  const openSlideOver = useCallback((app: AdminApplication) => {
    setSlideOverAppId(app.id);
    setSlideOverCaseData(adminApplicationToKanbanCase(app));
  }, []);

  // ── Reminder handlers ──
  const openReminderModal = useCallback((appId: number) => {
    const app = applications.find((a) => a.id === appId);
    const name = app?.customer_name || "Customer";
    setReminderModalAppId(appId);
    setReminderModalBulk(false);
    setReminderChannel("email");
    setReminderMessage(
      `Dear ${name},\n\nThis is a friendly reminder regarding your pending payment for your application. Please complete the payment at your earliest convenience.\n\nThank you.`,
    );
  }, [applications]);

  const openBulkReminderModal = useCallback(() => {
    setReminderModalAppId(null);
    setReminderModalBulk(true);
    setReminderChannel("email");
    setReminderMessage(
      "Dear Customer,\n\nThis is a friendly reminder regarding your pending payment. Please complete the payment at your earliest convenience.\n\nThank you.",
    );
  }, []);

  const handleSendReminder = useCallback(async () => {
    setReminderSending(true);
    try {
      if (reminderModalBulk) {
        const ids = Array.from(selectedIds);
        const result = await sendBulkPaymentReminders({
          application_ids: ids,
          channel: reminderChannel,
          message: reminderMessage,
        });
        toast.success(`Reminders sent: ${result?.sent_count ?? 0} succeeded, ${result?.failed_count ?? 0} failed.`);
        setSelectedIds(new Set());
        // Refresh logs
        const logs = await getPaymentReminderLogs(ids);
        setReminderLogs((prev) => ({ ...prev, ...logs }));
      } else if (reminderModalAppId) {
        const res = await sendPaymentReminder(reminderModalAppId, {
          channel: reminderChannel,
          message: reminderMessage,
        });
        if (res?.email_delivered === false) {
          toast(res.delivery_warning || "Payment reminder recorded, but email server is not configured.", { icon: "⚠️" });
        } else {
          toast.success("Payment reminder sent successfully.");
        }
        // Refresh log for this app
        const logs = await getPaymentReminderLogs([reminderModalAppId]);
        setReminderLogs((prev) => ({ ...prev, ...logs }));
      }
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to send reminder.");
    } finally {
      setReminderSending(false);
      setReminderModalAppId(null);
      setReminderModalBulk(false);
    }
  }, [reminderChannel, reminderMessage, reminderModalAppId, reminderModalBulk, selectedIds]);

  const toggleSelectApp = useCallback((appId: number) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(appId)) next.delete(appId);
      else next.add(appId);
      return next;
    });
  }, []);

  const formatRelativeTime = useCallback((iso: string | null | undefined) => {
    if (!iso) return null;
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return null;
    const diffMs = Date.now() - date.getTime();
    const diffMins = Math.floor(diffMs / 60000);
    if (diffMins < 1) return "Just now";
    if (diffMins < 60) return `${diffMins}m ago`;
    const diffHours = Math.floor(diffMins / 60);
    if (diffHours < 24) return `${diffHours}h ago`;
    const diffDays = Math.floor(diffHours / 24);
    if (diffDays < 30) return `${diffDays}d ago`;
    return `${Math.floor(diffDays / 30)}mo ago`;
  }, []);

  const paidApps = useMemo(() => filteredApps.filter(isPaidApplication), [filteredApps]);
  // Pending payments are a live snapshot of who still owes — not limited by created-at period.
  const pendingApps = useMemo(
    () =>
      applications
        .filter(isPendingPayment)
        .filter((app) => {
          const pending = getPendingPaymentDetail(app);
          return (
            pending.amountPence > 0 ||
            PENDING_PAY_STATUSES.has(String(app.application_status || "").toLowerCase())
          );
        })
        .sort(
          (a, b) => getPendingPaymentDetail(b).amountPence - getPendingPaymentDetail(a).amountPence,
        ),
    [applications],
  );
  const pendingAmount =
    pendingApps.reduce((sum, app) => sum + getPendingPaymentDetail(app).amountPence, 0) / 100;
  const pendingByKind = useMemo(() => {
    const buckets = {
      assessment: { count: 0, amountPence: 0 },
      service: { count: 0, amountPence: 0 },
      quote: { count: 0, amountPence: 0 },
      full: { count: 0, amountPence: 0 },
    };
    for (const app of pendingApps) {
      const pending = getPendingPaymentDetail(app);
      const key = pending.kindKey;
      if (key === "none") continue;
      buckets[key].count += 1;
      buckets[key].amountPence += pending.amountPence;
    }
    return buckets;
  }, [pendingApps]);
  const leadsInPeriod = filteredApps.length;
  const convertedInPeriod = paidApps.length;
  const conversionRate =
    leadsInPeriod > 0 ? `${((convertedInPeriod / leadsInPeriod) * 100).toFixed(1)}%` : "0%";
  const revenueInPeriod = paidApps.reduce((sum, app) => sum + appPaidGbp(app), 0);
  const auditRevenueInPeriod = filteredApps.reduce((sum, app) => sum + appAuditGbp(app), 0);
  const avgTicket = convertedInPeriod > 0 ? revenueInPeriod / convertedInPeriod : 0;
  const activePeriodLabel = periodLabel(period, customFrom, customTo);
  const todayLeads = filteredApps.filter((app) => inCalendarToday(appCreatedAt(app))).length;
  const auditPassCount = filteredApps.filter((app) => String(app.audit_result || "").toLowerCase() === "green").length;
  const auditFailCount = filteredApps.filter((app) => String(app.audit_result || "").toLowerCase() === "red").length;
  const auditRequestedCount = filteredApps.filter((app) => {
    const result = String(app.audit_result || "").toLowerCase();
    return Boolean(result) || isAuditPaid(app);
  }).length;
  const auditSuccessRatio =
    auditPassCount + auditFailCount > 0
      ? `${((auditPassCount / (auditPassCount + auditFailCount)) * 100).toFixed(1)}%`
      : "0%";

  const importantKpis = useMemo(
    () => [
      {
        key: "revenue",
        label: `Revenue (${activePeriodLabel})`,
        value: formatInr(revenueInPeriod),
        hint: "Paid cases in period",
        report: "revenue" as ReportType,
        kpi: "avg_ticket",
      },
      {
        key: "leads",
        label: `Leads (${activePeriodLabel})`,
        value: String(leadsInPeriod),
        hint: "Applications in period",
        report: "leads" as ReportType,
        kpi: "leads",
      },
      {
        key: "conversion",
        label: `Conversion (${activePeriodLabel})`,
        value: conversionRate,
        hint: "Paid / leads",
        report: "leads" as ReportType,
        kpi: "converted",
      },
      {
        key: "pending",
        label: "Pending pay (current)",
        value: formatInr(pendingAmount),
        hint: `${pendingApps.length} customers · by payment type`,
        report: "pending_payments" as ReportType,
        kpi: "cases",
      },
      {
        key: "audit_rev",
        label: `Assessment (${activePeriodLabel})`,
        value: formatInr(auditRevenueInPeriod),
        hint: "Assessment fees paid",
        report: "audit" as ReportType,
        kpi: "revenue",
      },
      {
        key: "avg_ticket",
        label: `Avg ticket (${activePeriodLabel})`,
        value: formatInr(avgTicket),
        hint: "Per paid case",
        report: "revenue" as ReportType,
        kpi: "avg_ticket",
      },
    ],
    [
      activePeriodLabel,
      auditRevenueInPeriod,
      avgTicket,
      conversionRate,
      leadsInPeriod,
      pendingAmount,
      pendingApps.length,
      revenueInPeriod,
    ],
  );

  const serviceMixFromApps = useMemo(() => {
    const map = new Map<string, { name: string; cases: number; paid: number }>();
    for (const app of filteredApps) {
      const name = app.service_name || "Other";
      const row = map.get(name) || { name, cases: 0, paid: 0 };
      row.cases += 1;
      if (isPaidApplication(app)) row.paid += 1;
      map.set(name, row);
    }
    return Array.from(map.values()).sort((a, b) => b.cases - a.cases);
  }, [filteredApps]);

  const staffRows = useMemo(() => {
    if (accuracyRows.length > 0) {
      return [...accuracyRows]
        .sort((a, b) => b.overall_accuracy - a.overall_accuracy)
        .map((row) => {
          const member = staffMembers.find((s) => s.id === row.staff_id);
          return {
            id: row.staff_id,
            name: row.staff_name,
            accuracy: row.overall_accuracy,
            badge: row.badge,
            assigned: member?.assigned ?? 0,
            completed: member?.completed ?? 0,
          };
        });
    }
    return [...staffMembers]
      .filter((s) => String(s.role || "").toLowerCase() !== "admin")
      .sort((a, b) => b.accuracy - a.accuracy)
      .map((s) => ({
        id: s.id,
        name: s.name,
        accuracy: s.accuracy,
        badge: "-",
        assigned: s.assigned,
        completed: s.completed,
      }));
  }, [accuracyRows, staffMembers]);

  const auditApps = useMemo(() => {
    return filteredApps.filter((app) => {
      const result = String(app.audit_result || "").toLowerCase();
      const payment = String(app.audit_payment_status || "").toLowerCase();
      return Boolean(result) || payment === "paid" || payment === "succeeded" || payment === "pending";
    });
  }, [filteredApps]);

  const staffAuditChart = useMemo(
    () =>
      staffMembers
        .filter((s) => String(s.role || "").toLowerCase() !== "admin")
        .map((s) => ({
          name: s.name.split(" ")[0] || s.name,
          fullName: s.name,
          passed: s.auditsPassed || 0,
          failed: s.auditsFailed || 0,
        }))
        .filter((s) => s.passed + s.failed > 0)
        .slice(0, 10),
    [staffMembers],
  );

  const kpiScopedApps = useMemo(() => {
    if (!kpiFilter) return filteredApps;
    if (reportType === "revenue") {
      if (kpiFilter === "revenue_today") {
        return filteredApps.filter((app) => inCalendarToday(appCreatedAt(app)) && isPaidApplication(app));
      }
      if (kpiFilter === "audit") {
        return filteredApps.filter((app) => isAuditPaid(app) || Boolean(app.audit_result));
      }
      if (kpiFilter === "avg_ticket") return filteredApps.filter(isPaidApplication);
      if (kpiFilter === "pending") return pendingApps;
    }
    if (reportType === "leads") {
      if (kpiFilter === "converted") return filteredApps.filter(isPaidApplication);
      if (kpiFilter === "today") return filteredApps.filter((app) => inCalendarToday(appCreatedAt(app)));
      if (kpiFilter === "conversion") return filteredApps.filter(isPaidApplication);
    }
    if (reportType === "pending_payments") {
      if (kpiFilter === "amount") {
        return pendingApps.filter((app) => getPendingPaymentDetail(app).amountPence > 0);
      }
      if (kpiFilter === "assessment") {
        return pendingApps.filter((app) => getPendingPaymentDetail(app).kindKey === "assessment");
      }
      if (kpiFilter === "service") {
        return pendingApps.filter((app) => getPendingPaymentDetail(app).kindKey === "service");
      }
      if (kpiFilter === "quote") {
        return pendingApps.filter((app) => getPendingPaymentDetail(app).kindKey === "quote");
      }
      if (kpiFilter === "full") {
        return pendingApps.filter((app) => getPendingPaymentDetail(app).kindKey === "full");
      }
      if (kpiFilter === "cases" || kpiFilter === "snapshot") return pendingApps;
    }
    if (reportType === "audit") {
      if (kpiFilter === "success") {
        return filteredApps.filter((app) => String(app.audit_result || "").toLowerCase() === "green");
      }
      if (kpiFilter === "failed") {
        return filteredApps.filter((app) => String(app.audit_result || "").toLowerCase() === "red");
      }
      if (kpiFilter === "revenue") {
        return filteredApps.filter((app) => isAuditPaid(app));
      }
      if (kpiFilter === "requested") return auditApps.length ? auditApps : filteredApps;
    }
    return filteredApps;
  }, [auditApps, filteredApps, kpiFilter, pendingApps, reportType]);

  const kpiScopedPendingApps = useMemo(() => {
    if (reportType !== "pending_payments") return pendingApps;
    if (!kpiFilter || kpiFilter === "cases" || kpiFilter === "snapshot") return pendingApps;
    if (kpiFilter === "amount") {
      return pendingApps.filter((app) => getPendingPaymentDetail(app).amountPence > 0);
    }
    if (kpiFilter === "assessment") {
      return pendingApps.filter((app) => getPendingPaymentDetail(app).kindKey === "assessment");
    }
    if (kpiFilter === "service") {
      return pendingApps.filter((app) => getPendingPaymentDetail(app).kindKey === "service");
    }
    if (kpiFilter === "quote") {
      return pendingApps.filter((app) => getPendingPaymentDetail(app).kindKey === "quote");
    }
    if (kpiFilter === "full") {
      return pendingApps.filter((app) => getPendingPaymentDetail(app).kindKey === "full");
    }
    return pendingApps;
  }, [kpiFilter, pendingApps, reportType]);

  const pendingKindChart = useMemo(() => {
    const rows = [
      {
        name: "Assessment",
        fullName: "Assessment fee",
        kindKey: "assessment",
        count: pendingByKind.assessment.count,
        due: pendingByKind.assessment.amountPence / 100,
      },
      {
        name: "Service",
        fullName: "Service balance",
        kindKey: "service",
        count: pendingByKind.service.count,
        due: pendingByKind.service.amountPence / 100,
      },
      {
        name: "Quote",
        fullName: "Quoted fee",
        kindKey: "quote",
        count: pendingByKind.quote.count,
        due: pendingByKind.quote.amountPence / 100,
      },
      {
        name: "Full pay",
        fullName: "Full payment",
        kindKey: "full",
        count: pendingByKind.full.count,
        due: pendingByKind.full.amountPence / 100,
      },
    ];
    return rows.filter((row) => row.count > 0 || row.due > 0);
  }, [pendingByKind]);

  const kpiScopedStaffRows = useMemo(() => {
    if (reportType !== "staff_performance" || !kpiFilter || kpiFilter === "staff") return staffRows;
    if (kpiFilter === "assigned") return staffRows.filter((row) => row.assigned > 0);
    if (kpiFilter === "completed") return staffRows.filter((row) => row.completed > 0);
    if (kpiFilter === "accuracy") {
      const avg =
        staffRows.length > 0
          ? staffRows.reduce((sum, row) => sum + Number(row.accuracy), 0) / staffRows.length
          : 0;
      return staffRows.filter((row) => Number(row.accuracy) >= avg);
    }
    return staffRows;
  }, [kpiFilter, reportType, staffRows]);

  const kpiScopedPipeline = useMemo(() => {
    if (reportType !== "pipeline_sla" || !kpiFilter || kpiFilter === "stages") return pipelineOverview;
    if (kpiFilter === "breached") return pipelineOverview.filter((row) => Number(row.breached || 0) > 0);
    if (kpiFilter === "open") return pipelineOverview.filter((row) => Number(row.openCases || 0) > 0);
    return pipelineOverview;
  }, [kpiFilter, pipelineOverview, reportType]);

  const kpiScopedServiceMix = useMemo(() => {
    if (reportType !== "service_mix" || !kpiFilter || kpiFilter === "services") return serviceMixFromApps;
    if (kpiFilter === "paid") return serviceMixFromApps.filter((row) => row.paid > 0);
    if (kpiFilter === "cases") return serviceMixFromApps.filter((row) => row.cases > 0);
    return serviceMixFromApps;
  }, [kpiFilter, reportType, serviceMixFromApps]);

  const chartApps = useMemo(() => {
    if (reportType === "pending_payments") return kpiScopedPendingApps;
    if (reportType === "audit") return kpiFilter ? kpiScopedApps : auditApps.length ? auditApps : filteredApps;
    if (reportType === "leads") return kpiFilter && kpiFilter !== "leads" ? kpiScopedApps : filteredApps;
    if (reportType === "revenue") return kpiScopedApps;
    return filteredApps;
  }, [
    auditApps,
    filteredApps,
    kpiFilter,
    kpiScopedApps,
    kpiScopedPendingApps,
    reportType,
  ]);

  const filteredDailyRevenue = useMemo(
    () => buildDailyRevenueSeries(chartApps, periodBounds),
    [chartApps, periodBounds],
  );
  const filteredMonthlyRevenue = useMemo(
    () => buildMonthlyRevenueSeries(chartApps, periodBounds),
    [chartApps, periodBounds],
  );
  const filteredServiceRevenue = useMemo(() => buildServiceRevenueSeries(chartApps), [chartApps]);

  const kpiStatusBreakdown = useMemo(() => {
    const source = chartApps;
    const map = new Map<string, number>();
    for (const app of source) {
      const status = String(app.application_status || "unknown").replace(/_/g, " ");
      map.set(status, (map.get(status) || 0) + 1);
    }
    return Array.from(map.entries())
      .map(([name, value]) => ({ name, value }))
      .sort((a, b) => b.value - a.value)
      .slice(0, 8);
  }, [chartApps]);

  const auditOutcomeBreakdown = useMemo(() => {
    const source = reportType === "audit" ? chartApps : filteredApps;
    const counts = { green: 0, amber: 0, red: 0, pending: 0, none: 0 };
    for (const app of source) {
      const result = String(app.audit_result || "").toLowerCase();
      if (result === "green") counts.green += 1;
      else if (result === "amber") counts.amber += 1;
      else if (result === "red") counts.red += 1;
      else if (result === "pending") counts.pending += 1;
      else counts.none += 1;
    }
    return [
      { name: "Pass (green)", value: counts.green, fill: "#009877" },
      { name: "Fix (amber)", value: counts.amber, fill: "#B87333" },
      { name: "Fail (red)", value: counts.red, fill: "#B42318" },
      { name: "Pending", value: counts.pending, fill: "#33A1FD" },
      { name: "No audit", value: counts.none, fill: "#D9E1EA" },
    ].filter((row) => row.value > 0);
  }, [chartApps, filteredApps, reportType]);

  useEffect(() => {
    setKpiFilter(null);
  }, [period, customFrom, customTo, serviceFilter, statusFilter]);

  const clearFilters = useCallback(() => {
    setPeriod("month");
    setCustomFrom(toDateInput(startOfThisMonth()));
    setCustomTo(toDateInput(new Date()));
    setServiceFilter("all");
    setStatusFilter("all");
    setKpiFilter(null);
    setReportType("revenue");
  }, [setReportType]);

  const activeFilterCount =
    (period !== "month" ? 1 : 0) +
    (serviceFilter !== "all" ? 1 : 0) +
    (statusFilter !== "all" ? 1 : 0) +
    (kpiFilter ? 1 : 0);

  useSetAdminPageChrome(
    canViewReports
      ? {
          title: "Reports",
          subtitle: "Mandatory operational & finance reports",
          icon: BarChart3,
          activeFilterCount,
          onClearFilters: clearFilters,
          syncKey: `${reportType}|${period}|${customFrom}|${customTo}|${serviceFilter}|${statusFilter}|${kpiFilter}|${loading}|${filteredApps.length}`,
          meta: loading
            ? "Loading…"
            : `${filteredApps.length} apps · ${activePeriodLabel}${kpiFilter ? " · KPI filter on" : ""}`,
          filtersContent: (
            <>
              <label className="block text-sm">
                <span className="text-xs font-semibold text-[#486581]">Report</span>
                <select
                  value={reportType}
                  onChange={(e) => setReportType(e.target.value as ReportType)}
                  className={filterFieldClass}
                >
                  {REPORT_OPTIONS.map((option) => (
                    <option key={option.id} value={option.id}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block text-sm">
                <span className="text-xs font-semibold text-[#486581]">Period</span>
                <select
                  value={period}
                  onChange={(e) => setPeriod(e.target.value as ReportPeriod)}
                  className={filterFieldClass}
                >
                  <option value="today">Today</option>
                  <option value="week">Last 7 days</option>
                  <option value="month">This month</option>
                  <option value="last_30">Last 30 days</option>
                  <option value="last_month">Last month</option>
                  <option value="last_year">Last year</option>
                  <option value="custom">Custom dates</option>
                  <option value="all">All time</option>
                </select>
              </label>
              {period === "custom" ? (
                <>
                  <label className="block text-sm">
                    <span className="text-xs font-semibold text-[#486581]">From</span>
                    <input
                      type="date"
                      value={customFrom}
                      max={customTo || undefined}
                      onChange={(e) => setCustomFrom(e.target.value)}
                      className={filterFieldClass}
                    />
                  </label>
                  <label className="block text-sm">
                    <span className="text-xs font-semibold text-[#486581]">To</span>
                    <input
                      type="date"
                      value={customTo}
                      min={customFrom || undefined}
                      onChange={(e) => setCustomTo(e.target.value)}
                      className={filterFieldClass}
                    />
                  </label>
                </>
              ) : null}
              <label className="block text-sm">
                <span className="text-xs font-semibold text-[#486581]">Service</span>
                <select
                  value={serviceFilter}
                  onChange={(e) => setServiceFilter(e.target.value)}
                  className={filterFieldClass}
                >
                  <option value="all">All services</option>
                  {serviceOptions.map((service) => (
                    <option key={service} value={service}>
                      {service}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block text-sm">
                <span className="text-xs font-semibold text-[#486581]">Status</span>
                <select
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}
                  className={filterFieldClass}
                >
                  <option value="all">All statuses</option>
                  {statusOptions.map((status) => (
                    <option key={status} value={status}>
                      {status.replace(/_/g, " ")}
                    </option>
                  ))}
                </select>
              </label>
            </>
          ),
        }
      : null,
  );

  if (!accessReady) {
    return (
      <div className="mx-auto max-w-[900px] font-body">
        <div className="inline-flex items-center gap-2 rounded-[12px] border border-[#D9E1EA] bg-white p-5 text-[#486581]">
          Checking access…
        </div>
      </div>
    );
  }

  if (!canViewReports) {
    return (
      <div className="mx-auto max-w-[900px] font-body">
        <div className="inline-flex items-center gap-2 rounded-[12px] border border-[#D9E1EA] bg-white p-5 text-[#486581]">
          <Lock className="h-4 w-4 text-[#9C4F17]" /> Access restricted. Ask an admin to grant the Reports
          module for your role.
        </div>
      </div>
    );
  }

  const activeReport = REPORT_OPTIONS.find((item) => item.id === reportType)!;

  const statusChartData = kpiStatusBreakdown.map((row) => ({
    ...row,
    name: row.name.length > 16 ? `${row.name.slice(0, 14)}…` : row.name,
    fullName: row.name,
  }));

  const pipelineChartScoped = kpiScopedPipeline.map((row) => ({
    stage: row.stage.length > 14 ? `${row.stage.slice(0, 12)}…` : row.stage,
    fullStage: row.stage,
    open: Number(row.openCases || 0),
    breached: Number(row.breached || 0),
  }));

  const servicePieData = filteredServiceRevenue;

  const activateImportantKpi = (item: (typeof importantKpis)[number]) => {
    setReportTypeState(item.report);
    setKpiFilter(item.kpi);
    if (isEmbedded) return;
    const params = new URLSearchParams(searchParams.toString());
    params.set("type", item.report);
    router.replace(`/admin/reports?${params.toString()}`, { scroll: false });
  };

  return (
    <div className="mx-auto max-w-[1500px] space-y-4 font-body">
      {reportType !== "pending_payments" ? (
        <section className="rounded-[12px] border border-[#D9E1EA] bg-white p-3 sm:p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-heading font-semibold text-[#102A43]">Important KPIs</h2>
              <p className="text-[11px] text-[#829AB1]">
                Default period: this month · click a KPI to open its report &amp; filter
                {kpiFilter ? " · KPI filter on" : ""}
              </p>
            </div>
            {loading ? <span className="text-xs text-[#627D98]">Loading…</span> : null}
          </div>
          <div className="grid grid-cols-2 gap-2 sm:gap-3 md:grid-cols-3 xl:grid-cols-6">
            {importantKpis.map((item) => {
              const active = reportType === item.report && kpiFilter === item.kpi;
              return (
                <MetricCard
                  key={item.key}
                  label={item.label}
                  value={item.value}
                  hint={item.hint}
                  active={active}
                  onClick={() => activateImportantKpi(item)}
                />
              );
            })}
          </div>
        </section>
      ) : null}

      {reportType !== "pending_payments" ? (
        <section className="rounded-[12px] border border-[#D9E1EA] bg-white p-2">
          <div className="flex flex-wrap gap-1.5">
            {REPORT_OPTIONS.map((option) => {
              const Icon = option.icon;
              const active = reportType === option.id;
              return (
                <button
                  key={option.id}
                  type="button"
                  onClick={() => setReportType(option.id)}
                  title={option.description}
                  className={`inline-flex items-center gap-1.5 rounded-[8px] border px-2.5 py-1.5 text-xs font-semibold transition-colors ${
                    active
                      ? "border-[#009877] bg-[#009877] text-white"
                      : "border-[#D9E1EA] bg-[#F8FAFC] text-[#486581] hover:border-[#33A1FD]/40 hover:bg-white"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5 shrink-0" />
                  <span className="whitespace-nowrap">{option.label}</span>
                </button>
              );
            })}
          </div>
        </section>
      ) : null}

      <section className="rounded-[12px] border border-[#D9E1EA] bg-white p-4">
        <div className="mb-4 flex flex-wrap items-end justify-between gap-2">
          <div className="min-w-0 flex items-center gap-3">
            {reportType === "pending_payments" ? (
              <button
                type="button"
                onClick={() => setReportType("revenue")}
                className="inline-flex items-center gap-1.5 rounded-lg border border-[#D9E1EA] bg-[#F8FAFC] px-3 py-1.5 text-xs font-semibold text-[#009877] hover:bg-white transition-colors"
              >
                <ChevronLeft className="h-4 w-4" /> Back to Reports
              </button>
            ) : null}
            <div>
              <h2 className="text-base font-heading font-semibold text-[#102A43]">{activeReport.label}</h2>
              <p className="text-xs text-[#627D98] mt-0.5">{activeReport.description}</p>
            </div>
          </div>
          {loading ? <span className="text-xs text-[#627D98]">Loading…</span> : null}
        </div>

        <div className="space-y-4">
        {reportType === "revenue" ? (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <MetricCard
                label={`Revenue (${activePeriodLabel})`}
                value={formatInr(revenueInPeriod)}
                hint={`${convertedInPeriod} paid cases`}
                active={kpiFilter === "avg_ticket"}
                onClick={() => toggleKpi("avg_ticket")}
              />
              <MetricCard
                label={`Assessment revenue (${activePeriodLabel})`}
                value={formatInr(auditRevenueInPeriod)}
                active={kpiFilter === "audit"}
                onClick={() => toggleKpi("audit")}
              />
              <MetricCard
                label={`Avg ticket (${activePeriodLabel})`}
                value={formatInr(avgTicket)}
                active={kpiFilter === "avg_ticket"}
                onClick={() => toggleKpi("avg_ticket")}
              />
              <MetricCard
                label="Pending payments (current)"
                value={formatInr(pendingAmount)}
                hint={`${pendingApps.length} customers · by type in Pending report`}
                active={kpiFilter === "pending"}
                onClick={() => toggleKpi("pending")}
              />
            </div>
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
              <ChartBox title="Daily revenue trend (filtered)" height={300} className="lg:col-span-2">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={filteredDailyRevenue} margin={{ ...CHART_MARGIN, top: 28, bottom: 18 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#E5EAF0" />
                    <XAxis
                      dataKey="day"
                      tick={TICK_STYLE}
                      interval="preserveStartEnd"
                      minTickGap={22}
                      tickFormatter={(value) => truncateTick(value, 8)}
                    />
                    <YAxis tick={TICK_STYLE} width={44} tickFormatter={moneyTick} />
                    <Tooltip contentStyle={TOOLTIP_STYLE} />
                    <Legend verticalAlign="top" height={24} wrapperStyle={{ fontSize: 12 }} />
                    <Line dataKey="actual" stroke="#009877" strokeWidth={3} name="Actual" dot={{ r: 3 }} />
                    <Line dataKey="expected" stroke="#33A1FD" strokeWidth={2} name="3-day avg" dot={{ r: 3 }} strokeDasharray="4 4" />
                  </LineChart>
                </ResponsiveContainer>
              </ChartBox>
              <ChartBox title="Monthly revenue (filtered)" height={300}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={filteredMonthlyRevenue} margin={{ ...CHART_MARGIN, bottom: 36 }} barCategoryGap="28%">
                    <CartesianGrid strokeDasharray="3 3" stroke="#E5EAF0" />
                    <XAxis
                      dataKey="month"
                      {...CATEGORY_X_AXIS}
                      tickFormatter={(value) => truncateTick(value, 8)}
                    />
                    <YAxis tick={TICK_STYLE} width={44} tickFormatter={moneyTick} />
                    <Tooltip contentStyle={TOOLTIP_STYLE} />
                    <Bar dataKey="revenue" fill="#009877" radius={[6, 6, 0, 0]} name="Revenue" maxBarSize={42} />
                  </BarChart>
                </ResponsiveContainer>
              </ChartBox>
            </div>
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <ChartBox title="Service revenue mix (filtered)" height={300}>
                {servicePieData.length === 0 ? (
                  <p className="flex h-full items-center justify-center text-sm text-[#627D98]">No paid service revenue in filters.</p>
                ) : (
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart margin={{ top: 4, right: 8, bottom: 4, left: 8 }}>
                      <Pie
                        data={servicePieData}
                        dataKey="value"
                        nameKey="name"
                        cx="50%"
                        cy="42%"
                        outerRadius={78}
                        paddingAngle={2}
                      >
                        {servicePieData.map((_, i) => (
                          <Cell key={i} fill={CHART_COLORS[i % CHART_COLORS.length]} />
                        ))}
                      </Pie>
                      <Legend
                        verticalAlign="bottom"
                        height={56}
                        wrapperStyle={{ fontSize: 11, paddingTop: 8 }}
                        formatter={(value) => truncateTick(value, 18)}
                      />
                      <Tooltip contentStyle={TOOLTIP_STYLE} />
                    </PieChart>
                  </ResponsiveContainer>
                )}
              </ChartBox>
              <ChartBox title="Status mix (filtered apps)" height={300}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={statusChartData}
                    layout="vertical"
                    margin={{ top: 8, right: 16, left: 8, bottom: 8 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="#E5EAF0" horizontal={false} />
                    <XAxis type="number" tick={TICK_STYLE} allowDecimals={false} />
                    <YAxis
                      type="category"
                      dataKey="name"
                      width={92}
                      tick={{ ...TICK_STYLE, fontSize: 10 }}
                      interval={0}
                      tickFormatter={(value) => truncateTick(value, 12)}
                    />
                    <Tooltip
                      contentStyle={TOOLTIP_STYLE}
                      formatter={(value) => [Number(value || 0), "Cases"]}
                      labelFormatter={(_, payload) => String(payload?.[0]?.payload?.fullName || "")}
                    />
                    <Bar dataKey="value" fill="#33A1FD" radius={[0, 6, 6, 0]} name="Cases" maxBarSize={22} />
                  </BarChart>
                </ResponsiveContainer>
              </ChartBox>
            </div>
            <div className="overflow-auto rounded-[10px] border border-[#E5EAF0] max-h-[380px]">
              <table className="w-full min-w-[760px] text-sm">
                <thead className="sticky top-0 bg-[#F5F7FA] text-[#486581]">
                  <tr>
                    <th className="px-3 py-2 text-left font-semibold">Reference</th>
                    <th className="px-3 py-2 text-left font-semibold">Customer</th>
                    <th className="px-3 py-2 text-left font-semibold">Service</th>
                    <th className="px-3 py-2 text-left font-semibold">Status</th>
                    {kpiFilter === "pending" ? (
                      <th className="px-3 py-2 text-left font-semibold">Pending for</th>
                    ) : null}
                    {kpiFilter === "pending" ? (
                      <th className="px-3 py-2 text-right font-semibold">Amount due</th>
                    ) : (
                      <th className="px-3 py-2 text-left font-semibold">Created</th>
                    )}
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E5EAF0] text-[#334E68]">
                  {kpiScopedApps.slice(0, 80).map((app) => {
                    const pending = kpiFilter === "pending" ? getPendingPaymentDetail(app) : null;
                    return (
                    <tr key={app.id} className="hover:bg-[#F8FCFF]">
                      <td className="px-3 py-2 font-medium text-[#102A43]">{app.reference_number}</td>
                      <td className="px-3 py-2">{app.customer_name || "—"}</td>
                      <td className="px-3 py-2">{app.service_name || "—"}</td>
                      <td className="px-3 py-2 capitalize">{String(app.application_status || "—").replace(/_/g, " ")}</td>
                      {pending ? (
                        <>
                          <td className="px-3 py-2">
                            <span
                              className={`inline-flex rounded-md border px-2 py-0.5 text-xs font-semibold ${pendingKindTone(pending.kindKey)}`}
                            >
                              {pending.kind}
                            </span>
                          </td>
                          <td className="px-3 py-2 text-right font-semibold text-[#8D5E12]">
                            {pending.amountPence > 0 ? formatInr(pending.amountPence / 100) : "—"}
                          </td>
                        </>
                      ) : (
                        <td className="px-3 py-2">{app.created_at ? new Date(app.created_at).toLocaleDateString() : "—"}</td>
                      )}
                    </tr>
                    );
                  })}
                </tbody>
              </table>
              {kpiScopedApps.length === 0 ? (
                <p className="px-3 py-6 text-center text-sm text-[#627D98]">No applications match this KPI filter.</p>
              ) : null}
            </div>
          </div>
        ) : null}

        {reportType === "leads" ? (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <MetricCard
                label="Leads in period"
                value={String(leadsInPeriod)}
                active={kpiFilter === "leads" || kpiFilter === null}
                onClick={() => toggleKpi("leads")}
              />
              <MetricCard
                label="Converted"
                value={String(convertedInPeriod)}
                active={kpiFilter === "converted"}
                onClick={() => toggleKpi("converted")}
              />
              <MetricCard
                label="Conversion"
                value={conversionRate}
                active={kpiFilter === "conversion"}
                onClick={() => toggleKpi("conversion")}
              />
              <MetricCard
                label="Today's leads"
                value={String(todayLeads)}
                active={kpiFilter === "today"}
                onClick={() => toggleKpi("today")}
              />
            </div>
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
              <ChartBox title="Status breakdown" height={280}>
                {statusChartData.length === 0 ? (
                  <p className="flex h-full items-center justify-center text-sm text-[#627D98]">No status data.</p>
                ) : (
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart margin={{ top: 4, right: 8, bottom: 4, left: 8 }}>
                      <Pie data={statusChartData} dataKey="value" nameKey="name" cx="50%" cy="42%" outerRadius={72} paddingAngle={2}>
                        {statusChartData.map((_, i) => (
                          <Cell key={i} fill={CHART_COLORS[i % CHART_COLORS.length]} />
                        ))}
                      </Pie>
                      <Legend verticalAlign="bottom" height={56} wrapperStyle={{ fontSize: 11 }} />
                      <Tooltip contentStyle={TOOLTIP_STYLE} />
                    </PieChart>
                  </ResponsiveContainer>
                )}
              </ChartBox>
              <div className="lg:col-span-2 overflow-auto rounded-[10px] border border-[#E5EAF0] max-h-[420px]">
                <table className="w-full min-w-[720px] text-sm">
                  <thead className="sticky top-0 bg-[#F5F7FA] text-[#486581]">
                    <tr>
                      <th className="px-3 py-2 text-left font-semibold">Reference</th>
                      <th className="px-3 py-2 text-left font-semibold">Customer</th>
                      <th className="px-3 py-2 text-left font-semibold">Service</th>
                      <th className="px-3 py-2 text-left font-semibold">Status</th>
                      <th className="px-3 py-2 text-left font-semibold">Converted</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E5EAF0] text-[#334E68]">
                    {(kpiFilter === "leads" || !kpiFilter ? filteredApps : kpiScopedApps).slice(0, 80).map((app) => (
                      <tr key={app.id} className="hover:bg-[#F8FCFF]">
                        <td className="px-3 py-2 font-medium text-[#102A43]">{app.reference_number}</td>
                        <td className="px-3 py-2">{app.customer_name || "—"}</td>
                        <td className="px-3 py-2">{app.service_name || "—"}</td>
                        <td className="px-3 py-2 capitalize">{String(app.application_status || "—").replace(/_/g, " ")}</td>
                        <td className="px-3 py-2">{isPaidApplication(app) ? "Yes" : "No"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {(kpiFilter === "leads" || !kpiFilter ? filteredApps : kpiScopedApps).length === 0 ? (
                  <p className="px-3 py-6 text-center text-sm text-[#627D98]">No leads match these filters.</p>
                ) : null}
              </div>
            </div>
          </div>
        ) : null}

        {reportType === "pending_payments" ? (() => {
          const pageApps = kpiScopedPendingApps;
          const totalPages = Math.max(1, Math.ceil(pageApps.length / pendingPerPage));
          const safePage = Math.min(pendingPage, totalPages - 1);
          const sliceStart = safePage * pendingPerPage;
          const sliceEnd = sliceStart + pendingPerPage;
          const visibleApps = pageApps.slice(sliceStart, sliceEnd);
          const allPageSelected = visibleApps.length > 0 && visibleApps.every((app) => selectedIds.has(app.id));
          const someSelected = selectedIds.size > 0;
          const toggleAllPage = () => {
            setSelectedIds((prev) => {
              const next = new Set(prev);
              if (allPageSelected) {
                for (const app of visibleApps) next.delete(app.id);
              } else {
                for (const app of visibleApps) next.add(app.id);
              }
              return next;
            });
          };
          const isReminderModalOpen = reminderModalAppId !== null || reminderModalBulk;
          const reminderAppName = reminderModalAppId
            ? applications.find((a) => a.id === reminderModalAppId)?.customer_name || "Customer"
            : `${selectedIds.size} customers`;

          return (
            <div className="space-y-4">
              <p className="text-xs text-[#627D98]">
                Current outstanding only — shows which payment is still due for each customer (not limited by
                the period filter). Click a KPI to filter the list.
              </p>
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
                <MetricCard
                  label="Total outstanding"
                  value={formatInr(pendingAmount)}
                  hint={`${pendingApps.length} customers`}
                  active={kpiFilter === "cases" || kpiFilter === null}
                  onClick={() => toggleKpi("cases")}
                />
                <MetricCard
                  label="Assessment fees"
                  value={formatInr(pendingByKind.assessment.amountPence / 100)}
                  hint={`${pendingByKind.assessment.count} waiting`}
                  active={kpiFilter === "assessment"}
                  onClick={() => toggleKpi("assessment")}
                />
                <MetricCard
                  label="Service balances"
                  value={formatInr(pendingByKind.service.amountPence / 100)}
                  hint={`${pendingByKind.service.count} waiting`}
                  active={kpiFilter === "service"}
                  onClick={() => toggleKpi("service")}
                />
                <MetricCard
                  label="Quoted fees"
                  value={formatInr(pendingByKind.quote.amountPence / 100)}
                  hint={`${pendingByKind.quote.count} waiting`}
                  active={kpiFilter === "quote"}
                  onClick={() => toggleKpi("quote")}
                />
                <MetricCard
                  label="Full payments"
                  value={formatInr(pendingByKind.full.amountPence / 100)}
                  hint={`${pendingByKind.full.count} waiting`}
                  active={kpiFilter === "full"}
                  onClick={() => toggleKpi("full")}
                />
                <MetricCard
                  label="Avg due / customer"
                  value={formatInr(pendingApps.length ? pendingAmount / pendingApps.length : 0)}
                  hint="Across all pending"
                  active={kpiFilter === "amount"}
                  onClick={() => toggleKpi("amount")}
                />
              </div>

              {/* ── Tab bar ── */}
              <div className="flex items-center gap-1 border-b border-[#E5EAF0] pb-0">
                <button
                  type="button"
                  onClick={() => setPendingTab("table")}
                  className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-semibold transition-colors ${
                    pendingTab === "table"
                      ? "border-[#009877] text-[#009877]"
                      : "border-transparent text-[#627D98] hover:text-[#334E68]"
                  }`}
                >
                  <Table2 className="h-3.5 w-3.5" /> Table
                </button>
                <button
                  type="button"
                  onClick={() => setPendingTab("chart")}
                  className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-semibold transition-colors ${
                    pendingTab === "chart"
                      ? "border-[#009877] text-[#009877]"
                      : "border-transparent text-[#627D98] hover:text-[#334E68]"
                  }`}
                >
                  <PieChartIcon className="h-3.5 w-3.5" /> Chart
                </button>
                <div className="flex-1" />
                {pendingTab === "table" ? (
                  <div className="flex items-center gap-2 text-xs text-[#627D98]">
                    <span>{pageApps.length} rows</span>
                    <select
                      value={pendingPerPage}
                      onChange={(e) => setPendingPerPage(Number(e.target.value) as 25 | 50 | 100)}
                      className="rounded border border-[#D9E1EA] bg-white px-1.5 py-0.5 text-xs text-[#334E68]"
                    >
                      <option value={25}>25 / page</option>
                      <option value={50}>50 / page</option>
                      <option value={100}>100 / page</option>
                    </select>
                  </div>
                ) : null}
              </div>

              {/* ── Chart tab ── */}
              {pendingTab === "chart" ? (
                <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                  <ChartBox title="Outstanding by payment type" height={280}>
                    {pendingKindChart.length === 0 ? (
                      <p className="flex h-full items-center justify-center text-sm text-[#627D98]">
                        No outstanding payments.
                      </p>
                    ) : (
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={pendingKindChart} margin={{ ...CHART_MARGIN, bottom: 28 }} barCategoryGap="28%">
                          <CartesianGrid strokeDasharray="3 3" stroke="#E5EAF0" />
                          <XAxis dataKey="name" {...CATEGORY_X_AXIS} />
                          <YAxis tick={TICK_STYLE} width={44} tickFormatter={moneyTick} />
                          <Tooltip
                            contentStyle={TOOLTIP_STYLE}
                            formatter={(value: any, _name: any, item: any) => [
                              `${formatInr(Number(value || 0))} · ${item?.payload?.count || 0} cases`,
                              String(item?.payload?.fullName || "Due"),
                            ]}
                          />
                          <Bar
                            dataKey="due"
                            name="Amount due"
                            radius={[6, 6, 0, 0]}
                            maxBarSize={40}
                            fill="#B87333"
                            cursor="pointer"
                            onClick={(data) => {
                              const key = String((data as { kindKey?: string })?.kindKey || "");
                              if (key) toggleKpi(key);
                            }}
                          />
                        </BarChart>
                      </ResponsiveContainer>
                    )}
                  </ChartBox>
                  <ChartBox title="Breakdown by kind (count)" height={280}>
                    {pendingKindChart.length === 0 ? (
                      <p className="flex h-full items-center justify-center text-sm text-[#627D98]">
                        No outstanding payments.
                      </p>
                    ) : (
                      <ResponsiveContainer width="100%" height="100%">
                        <PieChart margin={{ top: 4, right: 8, bottom: 4, left: 8 }}>
                          <Pie
                            data={pendingKindChart}
                            dataKey="count"
                            nameKey="fullName"
                            cx="50%"
                            cy="42%"
                            outerRadius={78}
                            paddingAngle={2}
                          >
                            {pendingKindChart.map((_, i) => (
                              <Cell key={i} fill={CHART_COLORS[i % CHART_COLORS.length]} />
                            ))}
                          </Pie>
                          <Legend verticalAlign="bottom" height={56} wrapperStyle={{ fontSize: 11 }} />
                          <Tooltip contentStyle={TOOLTIP_STYLE} />
                        </PieChart>
                      </ResponsiveContainer>
                    )}
                  </ChartBox>
                </div>
              ) : null}

              {/* ── Table tab ── */}
              {pendingTab === "table" ? (
                <>
                  <div className="overflow-auto rounded-[10px] border border-[#E5EAF0]">
                    <table className="w-full min-w-[1100px] text-sm">
                      <thead className="sticky top-0 z-10 bg-[#F5F7FA] text-[#486581]">
                        <tr>
                          <th className="w-10 px-2 py-2 text-center">
                            <input
                              type="checkbox"
                              checked={allPageSelected}
                              onChange={toggleAllPage}
                              className="h-3.5 w-3.5 rounded border-[#D9E1EA] accent-[#009877] cursor-pointer"
                              title="Select all on this page"
                            />
                          </th>
                          <th className="px-3 py-2 text-left font-semibold">File</th>
                          <th className="sticky left-0 z-20 bg-[#F5F7FA] px-3 py-2 text-left font-semibold shadow-[2px_0_4px_-2px_rgba(0,0,0,0.08)]">Customer</th>
                          <th className="px-3 py-2 text-left font-semibold">Service</th>
                          <th className="px-3 py-2 text-left font-semibold">Pending for</th>
                          <th className="px-3 py-2 text-left font-semibold">Status</th>
                          <th className="px-3 py-2 text-right font-semibold">Amount due</th>
                          <th className="px-3 py-2 text-left font-semibold">Last reminded</th>
                          <th className="px-3 py-2 text-center font-semibold">Actions</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E5EAF0] text-[#334E68]">
                        {visibleApps.map((app) => {
                          const pending = getPendingPaymentDetail(app);
                          const log = reminderLogs[String(app.id)];
                          const relTime = formatRelativeTime(log?.sent_at);
                          const fullDate = log?.sent_at ? new Date(log.sent_at).toLocaleString() : undefined;
                          const isSelected = selectedIds.has(app.id);
                          return (
                            <tr key={app.id} className={`transition-colors ${isSelected ? "bg-[#009877]/[0.04]" : "hover:bg-[#F8FCFF]"}`}>
                              <td className="w-10 px-2 py-2 text-center">
                                <input
                                  type="checkbox"
                                  checked={isSelected}
                                  onChange={() => toggleSelectApp(app.id)}
                                  className="h-3.5 w-3.5 rounded border-[#D9E1EA] accent-[#009877] cursor-pointer"
                                />
                              </td>
                              <td className="px-3 py-2 font-medium text-[#102A43] whitespace-nowrap">{app.reference_number}</td>
                              <td className="sticky left-0 z-10 bg-white px-3 py-2 font-medium text-[#102A43] shadow-[2px_0_4px_-2px_rgba(0,0,0,0.08)] whitespace-nowrap">
                                {app.customer_name || "—"}
                              </td>
                              <td className="px-3 py-2 whitespace-nowrap">{app.service_name || "—"}</td>
                              <td className="px-3 py-2">
                                <span
                                  className={`inline-flex rounded-md border px-2 py-0.5 text-xs font-semibold whitespace-nowrap ${pendingKindTone(pending.kindKey)}`}
                                >
                                  {pending.kind}
                                </span>
                              </td>
                              <td className="px-3 py-2 capitalize whitespace-nowrap">
                                {String(app.application_status || "—").replace(/_/g, " ")}
                              </td>
                              <td className="px-3 py-2 text-right font-semibold text-[#8D5E12] whitespace-nowrap">
                                {pending.amountPence > 0 ? formatInr(pending.amountPence / 100) : "—"}
                              </td>
                              <td className="px-3 py-2 whitespace-nowrap">
                                {reminderLogsLoading ? (
                                  <span className="text-xs text-[#829AB1]">…</span>
                                ) : relTime ? (
                                  <span
                                    title={`${fullDate}${log?.channel ? ` via ${log.channel}` : ""}${log?.sent_by ? ` by ${log.sent_by}` : ""}`}
                                    className="inline-flex items-center gap-1 text-xs text-[#486581] cursor-help"
                                  >
                                    <Bell className="h-3 w-3 text-[#009877]" />
                                    {relTime}
                                  </span>
                                ) : (
                                  <span className="text-xs text-[#829AB1]">—</span>
                                )}
                              </td>
                              <td className="px-3 py-2 text-center whitespace-nowrap">
                                <div className="inline-flex items-center gap-1">
                                  <button
                                    type="button"
                                    onClick={() => openReminderModal(app.id)}
                                    title="Send payment reminder"
                                    className="inline-flex items-center gap-1 rounded-md border border-[#D9E1EA] bg-white px-2 py-1 text-[11px] font-semibold text-[#334E68] hover:border-[#009877]/40 hover:text-[#009877] transition-colors"
                                  >
                                    <Send className="h-3 w-3" /> Remind
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => openSlideOver(app)}
                                    title="Open case details"
                                    className="inline-flex items-center gap-1 rounded-md border border-[#D9E1EA] bg-white px-2 py-1 text-[11px] font-semibold text-[#334E68] hover:border-[#33A1FD]/40 hover:text-[#33A1FD] transition-colors"
                                  >
                                    <ExternalLink className="h-3 w-3" /> Open
                                  </button>
                                </div>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                    {pageApps.length === 0 ? (
                      <p className="px-3 py-6 text-center text-sm text-[#627D98]">
                        No pending payments in this filter.
                      </p>
                    ) : null}
                  </div>

                  {/* ── Pagination ── */}
                  {totalPages > 1 ? (
                    <div className="flex items-center justify-between rounded-[10px] border border-[#E5EAF0] bg-[#F8FAFC] px-3 py-2">
                      <p className="text-xs text-[#627D98]">
                        Showing {sliceStart + 1}–{Math.min(sliceEnd, pageApps.length)} of {pageApps.length}
                      </p>
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          disabled={safePage === 0}
                          onClick={() => setPendingPage((p) => Math.max(0, p - 1))}
                          className="inline-flex items-center justify-center rounded border border-[#D9E1EA] bg-white p-1 text-[#486581] disabled:opacity-30 hover:bg-[#F5F7FA] transition-colors"
                        >
                          <ChevronLeft className="h-4 w-4" />
                        </button>
                        <span className="px-2 text-xs font-semibold text-[#334E68]">
                          {safePage + 1} / {totalPages}
                        </span>
                        <button
                          type="button"
                          disabled={safePage >= totalPages - 1}
                          onClick={() => setPendingPage((p) => Math.min(totalPages - 1, p + 1))}
                          className="inline-flex items-center justify-center rounded border border-[#D9E1EA] bg-white p-1 text-[#486581] disabled:opacity-30 hover:bg-[#F5F7FA] transition-colors"
                        >
                          <ChevronRight className="h-4 w-4" />
                        </button>
                      </div>
                    </div>
                  ) : null}

                  {/* ── Floating bulk action bar ── */}
                  {someSelected ? (
                    <div className="sticky bottom-0 z-30 flex items-center justify-between rounded-xl border border-[#009877]/30 bg-[#009877] px-4 py-2.5 shadow-[0_-4px_24px_rgba(0,152,119,0.18)]">
                      <p className="text-sm font-semibold text-white">
                        {selectedIds.size} selected
                      </p>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => setSelectedIds(new Set())}
                          className="rounded-lg border border-white/30 px-3 py-1.5 text-xs font-semibold text-white hover:bg-white/10 transition-colors"
                        >
                          Clear
                        </button>
                        <button
                          type="button"
                          onClick={openBulkReminderModal}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-white px-3 py-1.5 text-xs font-bold text-[#009877] hover:bg-[#F0FDF9] transition-colors"
                        >
                          <Send className="h-3.5 w-3.5" /> Send reminder to all
                        </button>
                      </div>
                    </div>
                  ) : null}
                </>
              ) : null}

              {/* ── Reminder modal ── */}
              {isReminderModalOpen ? (
                <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
                  <div className="w-full max-w-md rounded-2xl border border-[#D9E1EA] bg-white p-5 shadow-[0_20px_60px_rgba(16,42,67,0.2)]">
                    <div className="flex items-center justify-between mb-4">
                      <div>
                        <h3 className="text-sm font-heading font-semibold text-[#102A43]">
                          {reminderModalBulk ? "Bulk payment reminder" : "Send payment reminder"}
                        </h3>
                        <p className="text-xs text-[#627D98] mt-0.5">To: {reminderAppName}</p>
                      </div>
                      <button
                        type="button"
                        onClick={() => { setReminderModalAppId(null); setReminderModalBulk(false); }}
                        className="rounded-md p-1 text-[#627D98] hover:bg-[#F5F7FA] transition-colors"
                      >
                        <X className="h-4 w-4" />
                      </button>
                    </div>

                    <div className="space-y-3">
                      <div>
                        <label className="text-[10px] font-semibold text-[#9AA5B4] uppercase tracking-wide">Channel</label>
                        <div className="mt-1 flex items-center gap-1.5">
                          <div className="inline-flex items-center gap-1.5 rounded-lg border border-[#009877] bg-[#009877]/10 px-3 py-1.5 text-xs font-semibold text-[#009877]">
                            <Mail className="h-3.5 w-3.5" /> Email
                          </div>
                        </div>
                      </div>
                      <div>
                        <label className="text-[10px] font-semibold text-[#9AA5B4] uppercase tracking-wide">Message</label>
                        <textarea
                          value={reminderMessage}
                          onChange={(e) => setReminderMessage(e.target.value)}
                          rows={5}
                          className="mt-1 w-full rounded-lg border border-[#D9E1EA] bg-white px-3 py-2 text-sm text-[#102A43] focus:border-[#009877] focus:ring-1 focus:ring-[#009877]/30 outline-none resize-none"
                        />
                      </div>
                    </div>

                    <div className="mt-4 flex items-center justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => { setReminderModalAppId(null); setReminderModalBulk(false); }}
                        className="rounded-lg border border-[#D9E1EA] px-3 py-1.5 text-xs font-semibold text-[#486581] hover:bg-[#F5F7FA] transition-colors"
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        onClick={() => { void handleSendReminder(); }}
                        disabled={reminderSending}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-[#009877] px-4 py-1.5 text-xs font-bold text-white hover:bg-[#007F63] disabled:opacity-50 transition-colors"
                      >
                        <Send className="h-3.5 w-3.5" />
                        {reminderSending ? "Sending…" : reminderModalBulk ? `Send to ${selectedIds.size}` : "Send reminder"}
                      </button>
                    </div>
                  </div>
                </div>
              ) : null}

              {/* ── SlideOverPanel ── */}
              <SlideOverPanel
                isOpen={slideOverAppId !== null}
                onClose={() => setSlideOverAppId(null)}
                caseData={slideOverCaseData}
                details={slideOverDetails}
                documents={slideOverDocuments}
                detailsLoading={slideOverLoading}
                detailsError={slideOverDetailsError}
                documentsError={slideOverDocumentsError}
              />
            </div>
          );
        })() : null}

        {reportType === "staff_performance" ? (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <MetricCard
                label="Staff in report"
                value={String(staffRows.length)}
                active={kpiFilter === "staff" || kpiFilter === null}
                onClick={() => toggleKpi("staff")}
              />
              <MetricCard
                label="Avg accuracy"
                value={
                  staffRows.length
                    ? `${(staffRows.reduce((s, r) => s + Number(r.accuracy), 0) / staffRows.length).toFixed(1)}%`
                    : "0%"
                }
                active={kpiFilter === "accuracy"}
                onClick={() => toggleKpi("accuracy")}
              />
              <MetricCard
                label="Assigned total"
                value={String(staffRows.reduce((s, r) => s + r.assigned, 0))}
                active={kpiFilter === "assigned"}
                onClick={() => toggleKpi("assigned")}
              />
              <MetricCard
                label="Completed total"
                value={String(staffRows.reduce((s, r) => s + r.completed, 0))}
                active={kpiFilter === "completed"}
                onClick={() => toggleKpi("completed")}
              />
            </div>
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <ChartBox title="Accuracy by staff" height={300}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={kpiScopedStaffRows.slice(0, 10).map((r) => ({ name: r.name.split(" ")[0], accuracy: r.accuracy, fullName: r.name }))}
                    margin={{ ...CHART_MARGIN, bottom: 40 }}
                    barCategoryGap="24%"
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="#E5EAF0" />
                    <XAxis
                      dataKey="name"
                      {...CATEGORY_X_AXIS}
                      tickFormatter={(value) => truncateTick(value, 8)}
                    />
                    <YAxis domain={[0, 100]} tick={TICK_STYLE} width={36} />
                    <Tooltip
                      contentStyle={TOOLTIP_STYLE}
                      labelFormatter={(_, payload) => String(payload?.[0]?.payload?.fullName || "")}
                    />
                    <Bar dataKey="accuracy" fill="#009877" radius={[6, 6, 0, 0]} name="Accuracy %" maxBarSize={36} />
                  </BarChart>
                </ResponsiveContainer>
              </ChartBox>
              <div className="overflow-auto rounded-[10px] border border-[#E5EAF0] max-h-[360px]">
                <table className="w-full min-w-[640px] text-sm">
                  <thead className="sticky top-0 bg-[#F5F7FA] text-[#486581]">
                    <tr>
                      <th className="px-3 py-2 text-left font-semibold">Staff</th>
                      <th className="px-3 py-2 text-left font-semibold">Accuracy</th>
                      <th className="px-3 py-2 text-left font-semibold">Assigned</th>
                      <th className="px-3 py-2 text-left font-semibold">Completed</th>
                      <th className="px-3 py-2 text-left font-semibold">Badge</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E5EAF0] text-[#334E68]">
                    {kpiScopedStaffRows.map((row) => (
                      <tr key={row.id} className="hover:bg-[#F8FCFF]">
                        <td className="px-3 py-2 font-medium text-[#102A43]">{row.name}</td>
                        <td className="px-3 py-2">{Number(row.accuracy).toFixed(1)}%</td>
                        <td className="px-3 py-2">{row.assigned}</td>
                        <td className="px-3 py-2">{row.completed}</td>
                        <td className="px-3 py-2">{row.badge}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {kpiScopedStaffRows.length === 0 ? (
                  <p className="px-3 py-6 text-center text-sm text-[#627D98]">No staff performance rows available.</p>
                ) : null}
              </div>
            </div>
          </div>
        ) : null}

        {reportType === "pipeline_sla" ? (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
              <MetricCard
                label="Open stages"
                value={String(pipelineOverview.length)}
                active={kpiFilter === "stages" || kpiFilter === null}
                onClick={() => toggleKpi("stages")}
              />
              <MetricCard
                label="Total SLA breaches"
                value={String(pipelineOverview.reduce((sum, row) => sum + Number(row.breached || 0), 0))}
                active={kpiFilter === "breached"}
                onClick={() => toggleKpi("breached")}
              />
              <MetricCard
                label="Open cases"
                value={String(pipelineOverview.reduce((sum, row) => sum + Number(row.openCases || 0), 0))}
                active={kpiFilter === "open"}
                onClick={() => toggleKpi("open")}
              />
            </div>
            <ChartBox title="Open cases vs SLA breaches by stage" height={300}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={pipelineChartScoped} margin={{ ...CHART_MARGIN, top: 28, bottom: 40 }} barCategoryGap="22%" barGap={4}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E5EAF0" />
                  <XAxis
                    dataKey="stage"
                    {...CATEGORY_X_AXIS}
                    tickFormatter={(value) => truncateTick(value, 10)}
                  />
                  <YAxis tick={TICK_STYLE} width={40} allowDecimals={false} />
                  <Tooltip
                    contentStyle={TOOLTIP_STYLE}
                    labelFormatter={(_, payload) => String(payload?.[0]?.payload?.fullStage || "")}
                  />
                  <Legend verticalAlign="top" height={24} wrapperStyle={{ fontSize: 12 }} />
                  <Bar dataKey="open" fill="#33A1FD" name="Open" radius={[6, 6, 0, 0]} maxBarSize={28} />
                  <Bar dataKey="breached" fill="#B42318" name="SLA breach" radius={[6, 6, 0, 0]} maxBarSize={28} />
                </BarChart>
              </ResponsiveContainer>
            </ChartBox>
            <div className="grid grid-cols-1 gap-2 md:grid-cols-2 xl:grid-cols-3">
              {kpiScopedPipeline.map((row) => (
                <div key={row.stage} className="rounded-[10px] border border-[#E5EAF0] bg-[#F8FAFC] p-3">
                  <p className="text-sm font-semibold text-[#102A43]">{row.stage}</p>
                  <p className="mt-2 text-xs text-[#486581] flex justify-between gap-2">
                    <span>Open</span>
                    <span className="font-semibold text-[#102A43]">{row.openCases}</span>
                  </p>
                  <p className="mt-1 text-xs text-[#486581] flex justify-between gap-2">
                    <span>Avg age</span>
                    <span className="font-semibold text-[#102A43]">{row.avgAge}</span>
                  </p>
                  <p className="mt-1 text-xs text-[#486581] flex justify-between gap-2">
                    <span>SLA breach</span>
                    <span className={`font-semibold ${Number(row.breached) > 0 ? "text-[#B42318]" : "text-[#006F57]"}`}>
                      {row.breached}
                    </span>
                  </p>
                </div>
              ))}
            </div>
          </div>
        ) : null}

        {reportType === "audit" ? (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <MetricCard
                label="Checks requested"
                value={String(auditRequestedCount)}
                active={kpiFilter === "requested" || kpiFilter === null}
                onClick={() => toggleKpi("requested")}
              />
              <MetricCard
                label="Check success ratio"
                value={auditSuccessRatio}
                active={kpiFilter === "success"}
                onClick={() => toggleKpi("success")}
              />
              <MetricCard
                label="Assessment revenue"
                value={formatInr(auditRevenueInPeriod)}
                active={kpiFilter === "revenue"}
                onClick={() => toggleKpi("revenue")}
              />
              <MetricCard
                label="Failed checks"
                value={String(auditFailCount)}
                active={kpiFilter === "failed"}
                onClick={() => toggleKpi("failed")}
              />
            </div>
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <ChartBox title="Document check outcomes" height={300}>
                {auditOutcomeBreakdown.length === 0 ? (
                  <p className="flex h-full items-center justify-center text-sm text-[#627D98]">No outcomes in filter.</p>
                ) : (
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart margin={{ top: 4, right: 8, bottom: 4, left: 8 }}>
                      <Pie
                        data={auditOutcomeBreakdown}
                        dataKey="value"
                        nameKey="name"
                        cx="50%"
                        cy="42%"
                        outerRadius={78}
                        paddingAngle={2}
                      >
                        {auditOutcomeBreakdown.map((row, i) => (
                          <Cell key={row.name} fill={row.fill || CHART_COLORS[i % CHART_COLORS.length]} />
                        ))}
                      </Pie>
                      <Legend verticalAlign="bottom" height={56} wrapperStyle={{ fontSize: 11 }} />
                      <Tooltip contentStyle={TOOLTIP_STYLE} />
                    </PieChart>
                  </ResponsiveContainer>
                )}
              </ChartBox>
              <ChartBox title="Staff checks passed vs failed" height={300}>
                {staffAuditChart.length === 0 ? (
                  <p className="flex h-full items-center justify-center text-sm text-[#627D98]">No staff check totals yet.</p>
                ) : (
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={staffAuditChart} margin={{ ...CHART_MARGIN, top: 28, bottom: 40 }} barCategoryGap="22%" barGap={4}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#E5EAF0" />
                      <XAxis
                        dataKey="name"
                        {...CATEGORY_X_AXIS}
                        tickFormatter={(value) => truncateTick(value, 8)}
                      />
                      <YAxis tick={TICK_STYLE} width={36} allowDecimals={false} />
                      <Tooltip
                        contentStyle={TOOLTIP_STYLE}
                        labelFormatter={(_, payload) => String(payload?.[0]?.payload?.fullName || "")}
                      />
                      <Legend verticalAlign="top" height={24} wrapperStyle={{ fontSize: 12 }} />
                      <Bar dataKey="passed" fill="#009877" name="Passed" radius={[6, 6, 0, 0]} maxBarSize={28} />
                      <Bar dataKey="failed" fill="#B42318" name="Failed" radius={[6, 6, 0, 0]} maxBarSize={28} />
                    </BarChart>
                  </ResponsiveContainer>
                )}
              </ChartBox>
            </div>
            <div className="overflow-auto rounded-[10px] border border-[#E5EAF0] max-h-[380px]">
              <table className="w-full min-w-[800px] text-sm">
                <thead className="sticky top-0 bg-[#F5F7FA] text-[#486581]">
                  <tr>
                    <th className="px-3 py-2 text-left font-semibold">Reference</th>
                    <th className="px-3 py-2 text-left font-semibold">Customer</th>
                    <th className="px-3 py-2 text-left font-semibold">Service</th>
                    <th className="px-3 py-2 text-left font-semibold">Check result</th>
                    <th className="px-3 py-2 text-left font-semibold">Assessment payment</th>
                    <th className="px-3 py-2 text-left font-semibold">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E5EAF0] text-[#334E68]">
                  {(kpiFilter ? kpiScopedApps : auditApps.length ? auditApps : filteredApps).slice(0, 80).map((app) => {
                    const result = String(app.audit_result || "none");
                    return (
                      <tr key={app.id} className="hover:bg-[#F8FCFF]">
                        <td className="px-3 py-2 font-medium text-[#102A43]">{app.reference_number}</td>
                        <td className="px-3 py-2">{app.customer_name || "—"}</td>
                        <td className="px-3 py-2">{app.service_name || "—"}</td>
                        <td className="px-3 py-2 capitalize">
                          <span
                            className={
                              result === "green"
                                ? "text-[#006F57] font-semibold"
                                : result === "red"
                                  ? "text-[#B42318] font-semibold"
                                  : result === "amber"
                                    ? "text-[#8D5E12] font-semibold"
                                    : "text-[#627D98]"
                            }
                          >
                            {result.replace(/_/g, " ")}
                          </span>
                        </td>
                        <td className="px-3 py-2 capitalize">
                          {String(app.audit_payment_status || "—").replace(/_/g, " ")}
                        </td>
                        <td className="px-3 py-2 capitalize">
                          {String(app.application_status || "—").replace(/_/g, " ")}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {(kpiFilter ? kpiScopedApps : auditApps.length ? auditApps : filteredApps).length === 0 ? (
                <p className="px-3 py-6 text-center text-sm text-[#627D98]">No applications match these filters.</p>
              ) : null}
            </div>
          </div>
        ) : null}

        {reportType === "service_mix" ? (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
              <MetricCard
                label="Services"
                value={String(serviceMixFromApps.length)}
                active={kpiFilter === "services" || kpiFilter === null}
                onClick={() => toggleKpi("services")}
              />
              <MetricCard
                label="Cases in period"
                value={String(leadsInPeriod)}
                active={kpiFilter === "cases"}
                onClick={() => toggleKpi("cases")}
              />
              <MetricCard
                label="Paid cases"
                value={String(convertedInPeriod)}
                active={kpiFilter === "paid"}
                onClick={() => toggleKpi("paid")}
              />
            </div>
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <ChartBox title="Revenue by service (filtered)" height={300}>
                {servicePieData.length === 0 ? (
                  <p className="flex h-full items-center justify-center text-sm text-[#627D98]">No revenue mix in filters.</p>
                ) : (
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart margin={{ top: 4, right: 8, bottom: 4, left: 8 }}>
                      <Pie
                        data={servicePieData}
                        dataKey="value"
                        nameKey="name"
                        cx="50%"
                        cy="42%"
                        outerRadius={78}
                        paddingAngle={2}
                      >
                        {servicePieData.map((_, i) => (
                          <Cell key={i} fill={CHART_COLORS[i % CHART_COLORS.length]} />
                        ))}
                      </Pie>
                      <Legend verticalAlign="bottom" height={56} wrapperStyle={{ fontSize: 11 }} />
                      <Tooltip contentStyle={TOOLTIP_STYLE} />
                    </PieChart>
                  </ResponsiveContainer>
                )}
              </ChartBox>
              <ChartBox title="Cases by service (filtered)" height={300}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={kpiScopedServiceMix.map((row) => ({
                      ...row,
                      label: row.name.length > 12 ? `${row.name.slice(0, 10)}…` : row.name,
                    }))}
                    margin={{ ...CHART_MARGIN, top: 28, bottom: 40 }}
                    barCategoryGap="22%"
                    barGap={4}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="#E5EAF0" />
                    <XAxis
                      dataKey="label"
                      {...CATEGORY_X_AXIS}
                      tickFormatter={(value) => truncateTick(value, 10)}
                    />
                    <YAxis tick={TICK_STYLE} width={36} allowDecimals={false} />
                    <Tooltip
                      contentStyle={TOOLTIP_STYLE}
                      labelFormatter={(_, payload) => String(payload?.[0]?.payload?.name || "")}
                    />
                    <Legend verticalAlign="top" height={24} wrapperStyle={{ fontSize: 12 }} />
                    <Bar dataKey="cases" fill="#33A1FD" name="Cases" radius={[6, 6, 0, 0]} maxBarSize={28} />
                    <Bar dataKey="paid" fill="#009877" name="Paid" radius={[6, 6, 0, 0]} maxBarSize={28} />
                  </BarChart>
                </ResponsiveContainer>
              </ChartBox>
            </div>
            <div className="overflow-auto rounded-[10px] border border-[#E5EAF0] max-h-[280px]">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-[#F5F7FA] text-[#486581]">
                  <tr>
                    <th className="px-3 py-2 text-left font-semibold">Service</th>
                    <th className="px-3 py-2 text-left font-semibold">Cases</th>
                    <th className="px-3 py-2 text-left font-semibold">Paid</th>
                    <th className="px-3 py-2 text-left font-semibold">Conversion</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E5EAF0] text-[#334E68]">
                  {kpiScopedServiceMix.map((row) => (
                    <tr key={row.name} className="hover:bg-[#F8FCFF]">
                      <td className="px-3 py-2 font-medium text-[#102A43]">{row.name}</td>
                      <td className="px-3 py-2">{row.cases}</td>
                      <td className="px-3 py-2">{row.paid}</td>
                      <td className="px-3 py-2">
                        {row.cases ? `${((row.paid / row.cases) * 100).toFixed(1)}%` : "0%"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {kpiScopedServiceMix.length === 0 ? (
                <p className="px-3 py-6 text-center text-sm text-[#627D98]">No services match these filters.</p>
              ) : null}
            </div>
          </div>
        ) : null}
        </div>
      </section>
    </div>
  );
}
