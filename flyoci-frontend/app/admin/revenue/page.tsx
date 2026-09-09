"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useAdminAuth } from "@/context/AdminAuthContext";
import {
  getAdminDashboardOverview,
  isStaffOwnRevenueDashboard,
  listAdminApplications,
  sendPaymentReminder,
  type AdminApplication,
  type AdminApplicationDocument,
  type AdminDashboardOverview,
} from "@/lib/admin-auth";
import { SlideOverPanel } from "@/components/console/kanban/SlideOverPanel";
import { loadAdminCaseSlideOver, adminApplicationToKanbanCase } from "@/components/console/kanban/caseSlideOver";
import { type PipelineCase } from "@/lib/kanban";
import { ResponsiveContainer, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, LineChart, Line, Legend } from "recharts";
import { motion } from "framer-motion";
import { AlertCircle, BarChart3, Landmark, RefreshCw, TrendingUp, Users, Send, ExternalLink, Mail, X } from "lucide-react";
import toast from "react-hot-toast";
import { useSetAdminPageChrome } from "@/components/console/AdminPageChromeContext";
import { useAdminEmbedQuery, useIsAdminEmbedded } from "@/lib/admin-embed-query";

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

const filterFieldClass =
  "mt-1 w-full rounded-[8px] border border-[#D9E1EA] bg-white px-2.5 py-1.5 text-sm text-[#102A43]";

type PeriodKey = "today" | "week" | "month" | "last_30" | "custom" | "all";
type ViewTab = "overview" | "pending" | "services" | "staff";
type StatusFilter = "all" | "collected" | "pending" | "refunds";

const PERIOD_OPTIONS: Array<{ key: PeriodKey; label: string }> = [
  { key: "today", label: "Today" },
  { key: "week", label: "Last 7 days" },
  { key: "month", label: "This month" },
  { key: "last_30", label: "Last 30 days" },
  { key: "custom", label: "Custom dates" },
  { key: "all", label: "All time" },
];

const VIEW_TABS: Array<{ id: ViewTab; label: string }> = [
  { id: "overview", label: "Overview" },
  { id: "pending", label: "Outstanding" },
  { id: "services", label: "By service" },
  { id: "staff", label: "By staff" },
];

function formatInr(amount: number) {
  return `₹${amount.toLocaleString("en-IN")}`;
}

function formatDay(date: Date) {
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

function startOfDay(date: Date) {
  const next = new Date(date);
  next.setHours(0, 0, 0, 0);
  return next;
}

function endOfDay(date: Date) {
  const next = new Date(date);
  next.setHours(23, 59, 59, 999);
  return next;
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

function defaultCustomFrom() {
  const start = startOfDay(new Date());
  start.setDate(1);
  return toDateInput(start);
}

function defaultCustomTo() {
  return toDateInput(new Date());
}

function isPaidApplication(app: AdminApplication) {
  const status = String(app.application_status || "").toLowerCase();
  return (
    Boolean(app.payment_confirmed) ||
    String(app.full_payment_status || "").toLowerCase() === "paid" ||
    PAID_STATUSES.has(status)
  );
}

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

function appCreatedAt(app: AdminApplication) {
  const raw = app.created_at || app.application_date;
  if (!raw) return null;
  const date = new Date(raw);
  return Number.isNaN(date.getTime()) ? null : date;
}

function inDateRange(date: Date | null, start: Date | null, end: Date | null) {
  if (!date) return false;
  if (start && date < start) return false;
  if (end && date > end) return false;
  return true;
}

function periodWindow(key: PeriodKey, customFrom = "", customTo = "") {
  const end = new Date();
  const start = startOfDay(new Date());
  if (key === "today") {
    return { start, end, label: `Today · ${formatDay(start)}` };
  }
  if (key === "week") {
    start.setDate(start.getDate() - 6);
    return { start, end, label: `Last 7 days · ${formatDay(start)} – ${formatDay(end)}` };
  }
  if (key === "month") {
    start.setDate(1);
    return { start, end, label: `This month · ${formatDay(start)} – ${formatDay(end)}` };
  }
  if (key === "last_30") {
    start.setDate(start.getDate() - 29);
    return { start, end, label: `Last 30 days · ${formatDay(start)} – ${formatDay(end)}` };
  }
  if (key === "custom") {
    let from = parseDateInput(customFrom, false);
    let to = parseDateInput(customTo, true);
    if (from && to && from > to) {
      const swapped = from;
      from = parseDateInput(customTo, false);
      to = endOfDay(swapped);
    }
    const label =
      from && to
        ? `Custom · ${formatDay(from)} – ${formatDay(to)}`
        : from
          ? `From ${formatDay(from)}`
          : to
            ? `Until ${formatDay(to)}`
            : "Custom dates";
    return { start: from, end: to || end, label };
  }
  return { start: null as Date | null, end, label: "All time" };
}

function isPendingPayment(app: AdminApplication) {
  const status = String(app.application_status || "").toLowerCase();
  return Number(app.amount_due_pence || 0) > 0 || PENDING_PAY_STATUSES.has(status);
}

export default function RevenuePage() {
  const { adminUser } = useAdminAuth();
  const router = useRouter();
  const searchParams = useSearchParams();
  const embedQuery = useAdminEmbedQuery();
  const isEmbedded = useIsAdminEmbedded();
  const embedParams = useMemo(() => new URLSearchParams(embedQuery), [embedQuery]);
  const initialTab = searchParams.get("tab") || embedParams.get("tab");
  const initialPeriod = searchParams.get("period") || embedParams.get("period");
  const initialFrom = searchParams.get("from") || embedParams.get("from") || "";
  const initialTo = searchParams.get("to") || embedParams.get("to") || "";

  const [dashboardData, setDashboardData] = useState<AdminDashboardOverview | null>(null);
  const [applications, setApplications] = useState<AdminApplication[]>([]);
  const [loading, setLoading] = useState(true);
  const [period, setPeriod] = useState<PeriodKey>(() => {
    if (initialPeriod && PERIOD_OPTIONS.some((option) => option.key === initialPeriod)) {
      return initialPeriod as PeriodKey;
    }
    if (initialFrom || initialTo) return "custom";
    return "month";
  });
  const [customFrom, setCustomFrom] = useState(initialFrom || defaultCustomFrom());
  const [customTo, setCustomTo] = useState(initialTo || defaultCustomTo());
  const [viewTab, setViewTab] = useState<ViewTab>(
    initialTab === "pending" || initialTab === "services" || initialTab === "staff" ? initialTab : "overview",
  );
  const [statusFilter, setStatusFilter] = useState<StatusFilter>(
    initialTab === "pending" ? "pending" : "all",
  );
  const [serviceFilter, setServiceFilter] = useState("all");
  const [staffFilter, setStaffFilter] = useState("all");
  const [search, setSearch] = useState("");

  // ── SlideOver & Reminder states ──
  const [slideOverAppId, setSlideOverAppId] = useState<number | null>(null);
  const [slideOverCaseData, setSlideOverCaseData] = useState<PipelineCase | null>(null);
  const [slideOverDetails, setSlideOverDetails] = useState<AdminApplication | null>(null);
  const [slideOverDocuments, setSlideOverDocuments] = useState<AdminApplicationDocument[]>([]);
  const [slideOverLoading, setSlideOverLoading] = useState(false);
  const [slideOverDetailsError, setSlideOverDetailsError] = useState<string | null>(null);
  const [slideOverDocumentsError, setSlideOverDocumentsError] = useState<string | null>(null);

  const [reminderModalAppId, setReminderModalAppId] = useState<number | null>(null);
  const [reminderMessage, setReminderMessage] = useState("");
  const [reminderSending, setReminderSending] = useState(false);

  const openSlideOver = useCallback((app: AdminApplication) => {
    setSlideOverAppId(app.id);
    setSlideOverCaseData(adminApplicationToKanbanCase(app));
  }, []);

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
      .catch((err) => {
        console.error("Failed to load case details:", err);
        toast.error(err instanceof Error ? err.message : "Failed to load case details.");
      })
      .finally(() => setSlideOverLoading(false));
  }, [slideOverAppId]);

  const openReminderModal = useCallback((app: AdminApplication) => {
    const name = app.customer_name || "Customer";
    setReminderModalAppId(app.id);
    setReminderMessage(
      `Dear ${name},\n\nThis is a friendly reminder regarding your pending payment for your application. Please complete the payment at your earliest convenience.\n\nThank you.`,
    );
  }, []);

  const handleSendReminder = useCallback(async () => {
    if (!reminderModalAppId) return;
    setReminderSending(true);
    try {
      const res = await sendPaymentReminder(reminderModalAppId, {
        channel: "email",
        message: reminderMessage,
      });
      if (res?.email_delivered === false) {
        toast(res.delivery_warning || "Payment reminder recorded, but email server is not configured.", { icon: "⚠️" });
      } else {
        toast.success("Payment reminder sent successfully.");
      }
      setReminderModalAppId(null);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to send reminder.");
    } finally {
      setReminderSending(false);
    }
  }, [reminderMessage, reminderModalAppId]);

  const reminderAppName = useMemo(() => {
    if (!reminderModalAppId) return "Customer";
    const app = applications.find((a) => a.id === reminderModalAppId);
    return app?.customer_name || app?.reference_number || "Customer";
  }, [applications, reminderModalAppId]);

  const loadDashboard = useCallback(async () => {
    setLoading(true);
    try {
      const [payload, apps] = await Promise.all([
        getAdminDashboardOverview(
          period === "custom"
            ? { teamFrom: customFrom, teamTo: customTo, teamService: serviceFilter !== "all" ? serviceFilter : undefined }
            : {
                teamPeriod: period === "last_30" ? "last_30" : period === "all" ? "all" : period === "today" ? "day" : period === "week" ? "week" : "month",
                teamService: serviceFilter !== "all" ? serviceFilter : undefined,
              },
        ),
        listAdminApplications().catch(() => [] as AdminApplication[]),
      ]);
        setDashboardData(payload);
      setApplications(apps);
      } catch (error) {
        toast.error(error instanceof Error ? error.message : "Failed to load revenue data.");
    } finally {
      setLoading(false);
      }
  }, [customFrom, customTo, period, serviceFilter]);

  useEffect(() => {
    void loadDashboard();
  }, [loadDashboard]);

  const isOwnRevenue = isStaffOwnRevenueDashboard(dashboardData, adminUser?.role);
  const range = periodWindow(period, customFrom, customTo);
  const periodLabel = range.label;
  const periodShortLabel =
    period === "custom"
      ? periodLabel.replace(/^Custom · /, "")
      : PERIOD_OPTIONS.find((item) => item.key === period)?.label || "This month";

  const adminKpiSnapshot = dashboardData?.kpi_snapshot;
  const staffKpiSnapshot = dashboardData?.my_revenue?.kpi_snapshot ?? adminKpiSnapshot;
  const healthMetrics = dashboardData?.health_metrics;
  const dailyRevenue = dashboardData?.daily_revenue ?? [];
  const monthlyRevenue = dashboardData?.monthly_revenue ?? [];
  const serviceRevenueBreakdown = dashboardData?.service_revenue_breakdown ?? [];
  const weeklyCollected = useMemo(
    () => dailyRevenue.reduce((sum, item) => sum + Number(item.actual || 0), 0),
    [dailyRevenue],
  );
  const thisMonthRevenue =
    monthlyRevenue.length > 0 ? Number(monthlyRevenue[monthlyRevenue.length - 1]?.revenue || 0) : 0;

  const collectedForPeriod = useMemo(() => {
    if (period === "custom") {
      return applications.reduce((sum, app) => {
        if (!inDateRange(appCreatedAt(app), range.start, range.end)) return sum;
        return sum + appPaidGbp(app);
      }, 0);
    }
    if (period === "today") return Number(adminKpiSnapshot?.revenue_today || 0);
    if (period === "week") return weeklyCollected;
    if (period === "month") return thisMonthRevenue;
    if (period === "last_30") return Number(adminKpiSnapshot?.revenue_30d || thisMonthRevenue);
    return Number(adminKpiSnapshot?.revenue_total || 0);
  }, [adminKpiSnapshot, applications, period, range.end, range.start, thisMonthRevenue, weeklyCollected]);

  const pendingApps = useMemo(
    () =>
      applications
        .filter(isPendingPayment)
        .sort((a, b) => Number(b.amount_due_pence || 0) - Number(a.amount_due_pence || 0)),
    [applications],
  );
  const pendingAmountFromApps = useMemo(
    () => pendingApps.reduce((sum, app) => sum + Number(app.amount_due_pence || 0), 0) / 100,
    [pendingApps],
  );
  const pendingAmount = pendingApps.length
    ? pendingAmountFromApps
    : Number(healthMetrics?.pending_payments || adminKpiSnapshot?.pending_payments || 0);
  const refundsAmount = Number(healthMetrics?.refunds_disputes || 0);

  const serviceOptions = useMemo(() => {
    const names = new Set<string>();
    for (const app of applications) {
      if (app.service_name) names.add(app.service_name);
    }
    for (const row of serviceRevenueBreakdown) {
      if (row.name) names.add(row.name);
    }
    return [...names].sort((a, b) => a.localeCompare(b));
  }, [applications, serviceRevenueBreakdown]);

  const staffOptions = useMemo(
    () =>
      [...(dashboardData?.staff_members ?? [])]
        .filter((staff) => String(staff.role || "").toLowerCase() !== "admin")
        .sort((a, b) => a.name.localeCompare(b.name)),
    [dashboardData?.staff_members],
  );

  const matchesSearch = useCallback(
    (app: AdminApplication) => {
      const q = search.trim().toLowerCase();
      if (!q) return true;
      return (
        String(app.reference_number || "").toLowerCase().includes(q) ||
        String(app.customer_name || "").toLowerCase().includes(q) ||
        String(app.service_name || "").toLowerCase().includes(q)
      );
    },
    [search],
  );

  const filteredPendingApps = useMemo(() => {
    return pendingApps.filter((app) => {
      if (period === "custom" && !inDateRange(appCreatedAt(app), range.start, range.end)) return false;
      if (serviceFilter !== "all" && app.service_name !== serviceFilter) return false;
      if (staffFilter !== "all") {
        const assigned = String(app.assigned_staff_id || app.assigned_staff || "");
        if (assigned !== staffFilter && String(app.assigned_staff || "") !== staffFilter) return false;
      }
      return matchesSearch(app);
    });
  }, [matchesSearch, pendingApps, period, range.end, range.start, serviceFilter, staffFilter]);

  const filteredPendingAmount = useMemo(
    () => filteredPendingApps.reduce((sum, app) => sum + Number(app.amount_due_pence || 0), 0) / 100,
    [filteredPendingApps],
  );
  const outstandingAmount = period === "custom" ? filteredPendingAmount : pendingAmount;
  const outstandingCount = period === "custom" ? filteredPendingApps.length : pendingApps.length;

  const serviceRows = useMemo(() => {
    if (period === "custom") {
      const totals = new Map<string, number>();
      let overall = 0;
      for (const app of applications) {
        if (!inDateRange(appCreatedAt(app), range.start, range.end)) continue;
        const paid = appPaidGbp(app);
        if (!paid) continue;
        const name = app.service_name || "Other";
        if (serviceFilter !== "all" && name !== serviceFilter) continue;
        totals.set(name, (totals.get(name) || 0) + paid);
        overall += paid;
      }
      return [...totals.entries()]
        .map(([service, revenue]) => ({
          service,
          revenue,
          share: overall > 0 ? (revenue / overall) * 100 : 0,
        }))
        .sort((a, b) => b.revenue - a.revenue);
    }
    return serviceRevenueBreakdown
      .map((item) => ({
        service: item.name,
        share: Number(item.value || 0),
        revenue: Number(item.amount || 0),
      }))
      .filter((row) => serviceFilter === "all" || row.service === serviceFilter);
  }, [applications, period, range.end, range.start, serviceFilter, serviceRevenueBreakdown]);

  const staffRevenueRows = useMemo(() => {
    return staffOptions
      .filter((staff) => staffFilter === "all" || String(staff.id) === staffFilter)
      .sort((left, right) => Number(right.revenue_total || 0) - Number(left.revenue_total || 0));
  }, [staffFilter, staffOptions]);

  const conversion = adminKpiSnapshot?.conversion ?? healthMetrics?.conversion ?? "0%";
  const activeFilterCount =
    (period !== "month" ? 1 : 0) +
    (statusFilter !== "all" ? 1 : 0) +
    (serviceFilter !== "all" ? 1 : 0) +
    (staffFilter !== "all" ? 1 : 0);

  const clearFilters = useCallback(() => {
    setPeriod("month");
    setCustomFrom(defaultCustomFrom());
    setCustomTo(defaultCustomTo());
    setStatusFilter("all");
    setServiceFilter("all");
    setStaffFilter("all");
    setSearch("");
    setViewTab("overview");
  }, []);

  const applyPeriod = (next: PeriodKey) => {
    setPeriod(next);
    if (next === "custom") {
      setCustomFrom((current) => current || defaultCustomFrom());
      setCustomTo((current) => current || defaultCustomTo());
    }
  };

  const applyStatusFilter = (next: StatusFilter) => {
    setStatusFilter(next);
    if (next === "pending") setViewTab("pending");
    else if (next === "collected") setViewTab("overview");
    else if (next === "refunds") setViewTab("overview");
  };

  const applyViewTab = (next: ViewTab) => {
    setViewTab(next);
    if (next === "pending") setStatusFilter("pending");
    else if (statusFilter === "pending") setStatusFilter("all");
  };

  useEffect(() => {
    if (isEmbedded) return;
    const params = new URLSearchParams(searchParams.toString());
    if (viewTab === "overview") params.delete("tab");
    else params.set("tab", viewTab);
    if (period !== "month") params.set("period", period);
    else params.delete("period");
    if (period === "custom") {
      if (customFrom) params.set("from", customFrom);
      else params.delete("from");
      if (customTo) params.set("to", customTo);
      else params.delete("to");
    } else {
      params.delete("from");
      params.delete("to");
    }
    const qs = params.toString();
    const next = qs ? `/admin/revenue?${qs}` : "/admin/revenue";
    const current = `/admin/revenue${searchParams.toString() ? `?${searchParams.toString()}` : ""}`;
    if (current !== next) {
      router.replace(next, { scroll: false });
    }
  }, [customFrom, customTo, isEmbedded, period, router, searchParams, viewTab]);

  useSetAdminPageChrome({
    title: isOwnRevenue ? "My revenue" : "Revenue",
    subtitle: periodLabel,
    icon: TrendingUp,
    search: {
      value: search,
      onChange: setSearch,
      placeholder: "Search customer or case ref…",
    },
    activeFilterCount,
    onClearFilters: clearFilters,
    meta: loading ? "Loading…" : `${formatInr(collectedForPeriod)} collected`,
    syncKey: `${isOwnRevenue}|${loading}|${period}|${customFrom}|${customTo}|${viewTab}|${statusFilter}|${serviceFilter}|${staffFilter}|${search}|${applications.length}`,
    actions: (
      <button
        type="button"
        onClick={() => void loadDashboard()}
        disabled={loading}
        className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#D9E1EA] bg-white px-2.5 py-1.5 text-sm font-semibold text-[#102A43] hover:bg-[#F5F7FA] disabled:opacity-60"
      >
        <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
        Refresh
      </button>
    ),
    filtersContent: (
      <>
        <label className="block text-sm">
          <span className="text-xs font-semibold text-[#486581]">Period</span>
          <select
            value={period}
            onChange={(e) => applyPeriod(e.target.value as PeriodKey)}
            className={filterFieldClass}
          >
            {PERIOD_OPTIONS.map((option) => (
              <option key={option.key} value={option.key}>
                {option.label}
              </option>
            ))}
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
                onChange={(e) => {
                  setCustomFrom(e.target.value);
                  setPeriod("custom");
                }}
                className={filterFieldClass}
              />
            </label>
            <label className="block text-sm">
              <span className="text-xs font-semibold text-[#486581]">To</span>
              <input
                type="date"
                value={customTo}
                min={customFrom || undefined}
                onChange={(e) => {
                  setCustomTo(e.target.value);
                  setPeriod("custom");
                }}
                className={filterFieldClass}
              />
            </label>
          </>
        ) : null}
        <label className="block text-sm">
          <span className="text-xs font-semibold text-[#486581]">Status</span>
          <select
            value={statusFilter}
            onChange={(e) => applyStatusFilter(e.target.value as StatusFilter)}
            className={filterFieldClass}
          >
            <option value="all">All money</option>
            <option value="collected">Collected</option>
            <option value="pending">Outstanding</option>
            <option value="refunds">Refunds / disputes</option>
          </select>
        </label>
        <label className="block text-sm">
          <span className="text-xs font-semibold text-[#486581]">Service</span>
          <select
            value={serviceFilter}
            onChange={(e) => setServiceFilter(e.target.value)}
            className={filterFieldClass}
          >
            <option value="all">All services</option>
            {serviceOptions.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </label>
        {!isOwnRevenue ? (
          <label className="block text-sm">
            <span className="text-xs font-semibold text-[#486581]">Staff</span>
            <select
              value={staffFilter}
              onChange={(e) => setStaffFilter(e.target.value)}
              className={filterFieldClass}
            >
              <option value="all">All staff</option>
              {staffOptions.map((staff) => (
                <option key={staff.id} value={String(staff.id)}>
                  {staff.name}
                </option>
              ))}
            </select>
          </label>
        ) : null}
      </>
    ),
  });

  if (isOwnRevenue) {
    const staffRevenue = staffKpiSnapshot;
    const ownCollected =
      period === "custom"
        ? collectedForPeriod
        : period === "today"
          ? Number(staffRevenue?.revenue_today || 0)
          : period === "last_30" || period === "month" || period === "week"
            ? Number(staffRevenue?.revenue_30d || 0)
            : Number(staffRevenue?.revenue_total || 0);
    return (
      <motion.div
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        className="space-y-4 font-body max-w-[1100px] mx-auto"
      >
        <p className="text-sm text-[#627D98]">
          {dashboardData?.staff_revenue_summary?.attribution_note ||
            "Revenue from cases where you are on the latest assigned task."}
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div className="bg-white border border-[#D9E1EA] rounded-[12px] p-3">
            <p className="text-xs text-[#627D98]">Collected · {periodShortLabel}</p>
            <p className="mt-1 text-lg font-heading font-semibold text-[#102A43]">{formatInr(ownCollected)}</p>
          </div>
          <div className="bg-white border border-[#D9E1EA] rounded-[12px] p-3">
            <p className="text-xs text-[#627D98]">Today</p>
            <p className="mt-1 text-lg font-heading font-semibold text-[#102A43]">
              {formatInr(Number(staffRevenue?.revenue_today || 0))}
            </p>
          </div>
          <div className="bg-white border border-[#D9E1EA] rounded-[12px] p-3">
            <p className="text-xs text-[#627D98]">All time</p>
            <p className="mt-1 text-lg font-heading font-semibold text-[#102A43]">
              {formatInr(Number(staffRevenue?.revenue_total || 0))}
            </p>
          </div>
        </div>
          <div className="bg-white border border-[#D9E1EA] rounded-[12px] p-4 overflow-hidden">
            <h2 className="text-[#102A43] font-heading font-semibold mb-2">My revenue (last 7 days)</h2>
            <div className="h-[260px] w-full min-w-0">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={dailyRevenue} margin={{ top: 12, right: 16, left: 4, bottom: 8 }} barCategoryGap="28%">
                  <CartesianGrid strokeDasharray="3 3" stroke="#E5EAF0" />
                  <XAxis dataKey="day" tick={{ fill: "#486581", fontSize: 11 }} interval={0} />
                  <YAxis tick={{ fill: "#486581", fontSize: 11 }} width={48} />
                  <Tooltip contentStyle={{ background: "#FFFFFF", border: "0.5px solid #D9E1EA", borderRadius: "12px" }} />
                  <Bar dataKey="actual" fill="#009877" name="My revenue" radius={[6, 6, 0, 0]} maxBarSize={36} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
      </motion.div>
    );
  }

  const showOverview = viewTab === "overview";
  const showPending = viewTab === "pending" || statusFilter === "pending";
  const showServices = viewTab === "services" || (showOverview && statusFilter !== "pending");
  const showStaff = viewTab === "staff" || (showOverview && statusFilter === "all");

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35, ease: "easeOut" }}
      className="space-y-4 font-body max-w-[1300px] mx-auto"
    >
      <div className="inline-flex flex-wrap rounded-[10px] border border-[#D9E1EA] bg-white p-1 gap-0.5">
        {VIEW_TABS.map((tab) => {
          const active = viewTab === tab.id;
          return (
        <button
              key={tab.id}
          type="button"
              onClick={() => applyViewTab(tab.id)}
              className={`rounded-[8px] px-3.5 py-1.5 text-xs font-semibold transition ${
                active ? "bg-[#009877] text-white shadow-sm" : "text-[#486581] hover:bg-[#F5F7FA]"
              }`}
            >
              {tab.label}
        </button>
          );
        })}
      </div>

      {showOverview ? (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        <button
          type="button"
            onClick={() => applyStatusFilter(statusFilter === "collected" ? "all" : "collected")}
            className={`bg-white border rounded-[12px] p-3 text-left transition ${
              statusFilter === "collected" ? "border-[#009877] ring-1 ring-[#009877]/25 bg-[#009877]/5" : "border-[#D9E1EA] hover:bg-[#F8FAFC]"
            }`}
          >
            <p className="text-xs text-[#627D98]">Collected</p>
            <p className="mt-1 text-lg font-heading font-semibold text-[#102A43] inline-flex items-center gap-2">
              <BarChart3 className="w-4 h-4 text-[#0B69B7]" />
              {formatInr(collectedForPeriod)}
            </p>
            <p className="mt-1 text-[11px] text-[#627D98]">{periodShortLabel}</p>
        </button>
        <button
          type="button"
            onClick={() => applyViewTab("pending")}
            className={`bg-white border rounded-[12px] p-3 text-left transition ${
              viewTab === "pending" ? "border-[#009877] ring-1 ring-[#009877]/25 bg-[#009877]/5" : "border-[#D9E1EA] hover:bg-[#F8FAFC]"
            }`}
          >
            <p className="text-xs text-[#627D98]">Outstanding now</p>
            <p className="mt-1 text-lg font-heading font-semibold text-[#102A43] inline-flex items-center gap-2">
              <Landmark className="w-4 h-4 text-[#9C4F17]" />
              {formatInr(outstandingAmount)}
            </p>
            <p className="mt-1 text-[11px] text-[#627D98]">
              {outstandingCount} customers still to pay{period === "custom" ? " in this range" : ""}
            </p>
        </button>
          <div className="bg-white border border-[#D9E1EA] rounded-[12px] p-3">
            <p className="text-xs text-[#627D98]">Refunds / disputes</p>
            <p className="mt-1 text-lg font-heading font-semibold text-[#102A43] inline-flex items-center gap-2">
              <AlertCircle className="w-4 h-4 text-[#B42318]" />
              {formatInr(refundsAmount)}
            </p>
            <p className="mt-1 text-[11px] text-[#627D98]">Live total</p>
          </div>
          <div className="bg-white border border-[#D9E1EA] rounded-[12px] p-3">
            <p className="text-xs text-[#627D98]">Conversion</p>
            <p className="mt-1 text-lg font-heading font-semibold text-[#102A43] inline-flex items-center gap-2">
              <TrendingUp className="w-4 h-4 text-[#009877]" />
              {conversion}
            </p>
            <p className="mt-1 text-[11px] text-[#627D98]">Paid cases ÷ leads</p>
          </div>
      </div>
      ) : null}

      {showOverview && statusFilter !== "pending" ? (
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="bg-white border border-[#D9E1EA] rounded-[12px] p-4 shadow-sm overflow-hidden">
            <h2 className="text-[#102A43] font-heading font-semibold">Daily collections</h2>
            <p className="text-xs text-[#627D98] mb-2">Last 7 days · expected = rolling 3-day average</p>
            <div className="h-[260px] w-full min-w-0">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={dailyRevenue} margin={{ top: 28, right: 16, left: 4, bottom: 8 }} barCategoryGap="22%" barGap={4}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E5EAF0" />
                <XAxis dataKey="day" tick={{ fill: "#486581", fontSize: 11 }} interval={0} />
                <YAxis tick={{ fill: "#486581", fontSize: 11 }} width={48} />
                <Tooltip contentStyle={{ background: "#FFFFFF", border: "0.5px solid #D9E1EA", borderRadius: "12px" }} />
                <Legend verticalAlign="top" height={24} wrapperStyle={{ fontSize: 12 }} />
                  <Bar dataKey="actual" fill="#33A1FD" name="Collected" radius={[6, 6, 0, 0]} maxBarSize={28} />
                <Bar dataKey="expected" fill="#B87333" name="3-day avg" radius={[6, 6, 0, 0]} maxBarSize={28} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          </div>
          <div className="bg-white border border-[#D9E1EA] rounded-[12px] p-4 shadow-sm overflow-hidden">
            <h2 className="text-[#102A43] font-heading font-semibold">Monthly trend</h2>
            <p className="text-xs text-[#627D98] mb-2">Last 6 months</p>
            <div className="h-[260px] w-full min-w-0">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={monthlyRevenue} margin={{ top: 12, right: 16, left: 4, bottom: 8 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E5EAF0" />
                <XAxis dataKey="month" tick={{ fill: "#486581", fontSize: 11 }} interval={0} />
                <YAxis tick={{ fill: "#486581", fontSize: 11 }} width={48} />
                <Tooltip contentStyle={{ background: "#FFFFFF", border: "0.5px solid #D9E1EA", borderRadius: "12px" }} />
                <Line dataKey="revenue" stroke="#009877" strokeWidth={3} name="Revenue" dot={{ r: 3 }} />
              </LineChart>
            </ResponsiveContainer>
          </div>
          </div>
      </div>
      ) : null}

      {showPending ? (
        <div className="bg-white border border-[#D9E1EA] rounded-[12px] overflow-hidden">
          <div className="px-4 py-3 border-b border-[#E5EAF0] flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-heading font-semibold text-[#102A43]">Customers still to pay</h2>
              <p className="text-xs text-[#627D98] mt-0.5">
                {period === "custom" ? "Outstanding in this range" : "Live outstanding"} · {filteredPendingApps.length}
                {period === "custom" ? "" : ` of ${pendingApps.length}`} · {formatInr(period === "custom" ? filteredPendingAmount : pendingAmount)} due
              </p>
            </div>
            <Link href="/admin/reports?type=pending_payments" className="text-xs font-semibold text-[#009877] hover:underline">
              Full pending report →
            </Link>
          </div>
          <div className="overflow-x-auto max-h-[460px]">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-[#F5F7FA] text-[#486581]">
                <tr>
                  <th className="px-4 py-2.5 text-left">Case</th>
                  <th className="px-4 py-2.5 text-left">Customer</th>
                  <th className="px-4 py-2.5 text-left">Service</th>
                  <th className="px-4 py-2.5 text-left">Status</th>
                  <th className="px-4 py-2.5 text-left">Amount due</th>
                  <th className="px-4 py-2.5 text-center">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E5EAF0] text-[#334E68]">
                {filteredPendingApps.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-[#627D98]">
                      No outstanding cases match these filters.
                    </td>
                  </tr>
                ) : (
                  filteredPendingApps.slice(0, 100).map((app) => (
                    <tr key={app.id} className="hover:bg-[#F8FCFF]">
                      <td className="px-4 py-2.5 font-medium text-[#102A43]">{app.reference_number}</td>
                      <td className="px-4 py-2.5">{app.customer_name || "—"}</td>
                      <td className="px-4 py-2.5">{app.service_name || "—"}</td>
                      <td className="px-4 py-2.5 capitalize">{String(app.application_status || "—").replace(/_/g, " ")}</td>
                      <td className="px-4 py-2.5 font-semibold text-[#8D5E12]">
                        {formatInr(Number(app.amount_due_pence || 0) / 100)}
                      </td>
                      <td className="px-4 py-2.5 text-center whitespace-nowrap">
                        <div className="inline-flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => openReminderModal(app)}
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
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}

      {showServices ? (
        <div className="bg-white border border-[#D9E1EA] rounded-[12px] overflow-hidden">
          <div className="px-4 py-3 border-b border-[#E5EAF0] flex items-center justify-between">
            <h2 className="text-sm font-heading font-semibold text-[#102A43]">Revenue by service</h2>
            <span className="text-xs text-[#627D98]">{periodLabel}</span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-[#F5F7FA] text-[#486581]">
              <tr>
                <th className="px-4 py-2.5 text-left">Service</th>
                <th className="px-4 py-2.5 text-left">Share</th>
                  <th className="px-4 py-2.5 text-left">Collected</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E5EAF0] text-[#334E68]">
                {serviceRows.length === 0 ? (
                <tr>
                  <td colSpan={3} className="px-4 py-8 text-center text-[#627D98]">
                      No service revenue for this filter.
                  </td>
                </tr>
              ) : (
                  serviceRows.map((row) => (
                  <tr key={row.service}>
                    <td className="px-4 py-2.5">{row.service}</td>
                    <td className="px-4 py-2.5">{row.share.toFixed(1)}%</td>
                      <td className="px-4 py-2.5 font-semibold text-[#102A43]">{formatInr(row.revenue)}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
      ) : null}

      {showStaff ? (
        <div className="bg-white border border-[#D9E1EA] rounded-[12px] p-4 shadow-sm">
          <h2 className="text-[#102A43] font-heading font-semibold mb-1 inline-flex items-center gap-2">
            <Users className="h-4 w-4 text-[#009877]" />
            Revenue by staff
          </h2>
        <p className="text-xs text-[#627D98] mb-3">
          {dashboardData?.staff_revenue_summary?.attribution_note ||
              "Credited to the staff member on the latest assigned task."}
        </p>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-[#F5F7FA] text-[#486581]">
              <tr>
                <th className="px-4 py-2.5 text-left">Staff</th>
                <th className="px-4 py-2.5 text-left">Role</th>
                    <th className="px-4 py-2.5 text-left">{periodShortLabel}</th>
                <th className="px-4 py-2.5 text-left">All time</th>
                <th className="px-4 py-2.5 text-left">Paid cases</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E5EAF0] text-[#334E68]">
                {staffRevenueRows.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-4 py-4 text-[#627D98]">
                      No staff revenue for this filter.
                  </td>
                </tr>
              ) : (
                  staffRevenueRows.map((staff) => (
                  <tr key={staff.id}>
                    <td className="px-4 py-2.5 font-medium text-[#102A43]">{staff.name}</td>
                    <td className="px-4 py-2.5 capitalize">{String(staff.role || "").replace(/_/g, " ")}</td>
                    <td className="px-4 py-2.5">{formatInr(Number(staff.revenue_window || staff.revenue_30d || 0))}</td>
                    <td className="px-4 py-2.5">{formatInr(Number(staff.revenue_total || 0))}</td>
                    <td className="px-4 py-2.5">{staff.paid_cases_total ?? 0}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
        </div>
        ) : null}

      {statusFilter === "refunds" ? (
        <div className="rounded-[12px] border border-[#FECDCA] bg-[#FEF2F2] px-4 py-3 text-sm text-[#9B1C1C]">
          Refunds / disputes currently total {formatInr(refundsAmount)}. Acknowledge disputes within 4 business hours and retry failed payments at 15 min, 2 hr, and 24 hr.
      </div>
      ) : null}

      {/* ── Reminder Modal ── */}
      {reminderModalAppId !== null ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-md rounded-2xl border border-[#D9E1EA] bg-white p-5 shadow-[0_20px_60px_rgba(16,42,67,0.2)]">
            <div className="flex items-center justify-between mb-4">
              <div>
                <h3 className="text-sm font-heading font-semibold text-[#102A43]">
                  Send payment reminder
                </h3>
                <p className="text-xs text-[#627D98] mt-0.5">To: {reminderAppName}</p>
              </div>
              <button
                type="button"
                onClick={() => setReminderModalAppId(null)}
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
                onClick={() => setReminderModalAppId(null)}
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
                {reminderSending ? "Sending…" : "Send reminder"}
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
    </motion.div>
  );
}
