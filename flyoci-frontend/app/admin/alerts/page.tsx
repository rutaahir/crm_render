// "use client";

// import { useEffect, useMemo, useState } from "react";
// import toast from "react-hot-toast";
// import { getAdminAlerts, updateAdminAlertStatus, type AdminAlert } from "@/lib/admin-auth";
// import { AlertTriangle, CheckCircle2, Eye, RefreshCw, ShieldAlert, XCircle } from "lucide-react";

// type AlertStatus = AdminAlert["status"];

// const statusPill = (status: AlertStatus) => {
//   switch (status) {
//     case "open":
//       return "bg-[#DC2626]/10 text-[#B42318] border border-[#DC2626]/25";
//     case "acknowledged":
//       return "bg-[#33A1FD]/10 text-[#0B69B7] border border-[#33A1FD]/25";
//     case "resolved":
//       return "bg-[#009877]/10 text-[#006F57] border border-[#009877]/25";
//     case "dismissed":
//       return "bg-[#627D98]/10 text-[#486581] border border-[#627D98]/25";
//     default:
//       return "bg-[#F5F7FA] text-[#486581] border border-[#D9E1EA]";
//   }
// };

// const severityPill = (severity: AdminAlert["severity"]) => {
//   if (severity === "critical") return "bg-[#B42318]/10 text-[#B42318] border border-[#B42318]/25";
//   if (severity === "high") return "bg-[#B45309]/10 text-[#B45309] border border-[#B45309]/25";
//   if (severity === "medium") return "bg-[#0B69B7]/10 text-[#0B69B7] border border-[#0B69B7]/25";
//   return "bg-[#627D98]/10 text-[#486581] border border-[#627D98]/25";
// };

// export default function AdminAlertsPage() {
//   const [alerts, setAlerts] = useState<AdminAlert[]>([]);
//   const [loading, setLoading] = useState(true);
//   const [updatingId, setUpdatingId] = useState<number | null>(null);
//   const [filter, setFilter] = useState<"all" | "open" | "acknowledged">("all");

//   const load = async (options?: { markRead?: boolean }) => {
//     setLoading(true);
//     try {
//       const payload = await getAdminAlerts(Boolean(options?.markRead));
//       setAlerts(payload.alerts || []);
//     } catch (error) {
//       toast.error(error instanceof Error ? error.message : "Failed to load alerts.");
//     } finally {
//       setLoading(false);
//     }
//   };

//   useEffect(() => {
//     void load();
//   }, []);

//   const filtered = useMemo(() => {
//     if (filter === "all") return alerts;
//     return alerts.filter((a) => a.status === filter);
//   }, [alerts, filter]);

//   const updateStatus = async (id: number, next: "acknowledged" | "resolved" | "dismissed") => {
//     setUpdatingId(id);
//     try {
//       const updated = await updateAdminAlertStatus(id, next);
//       setAlerts((prev) => prev.map((item) => (item.id === id ? updated : item)));
//       toast.success(`Alert marked ${next}.`);
//     } catch (error) {
//       toast.error(error instanceof Error ? error.message : "Failed to update alert.");
//     } finally {
//       setUpdatingId(null);
//     }
//   };

//   return (
//     <div className="animate-in fade-in zoom-in-95 duration-500 max-w-[1400px] mx-auto space-y-4 font-body">
//       <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
//         <div>
//           <h1 className="text-[22px] font-heading font-semibold text-[#102A43] flex items-center gap-2">
//             <ShieldAlert className="w-5 h-5 text-[#B42318]" /> NDR / SLA Alerts
//           </h1>
//           <p className="mt-1 text-sm text-[#627D98]">Backend-driven alerts (SLA breaches, correction delays, payment issues, overdue urgent tasks).</p>
//         </div>

//         <div className="flex flex-wrap items-center gap-2">
//           <select
//             value={filter}
//             onChange={(e) => setFilter(e.target.value as typeof filter)}
//             className="bg-white border border-[#D9E1EA] rounded-[10px] px-3 py-2 text-sm text-[#102A43]"
//             aria-label="Filter alerts"
//           >
//             <option value="all">All</option>
//             <option value="open">Open</option>
//             <option value="acknowledged">Acknowledged</option>
//           </select>
//           <button
//             type="button"
//             onClick={() => void load()}
//             className="inline-flex items-center gap-2 bg-white border border-[#D9E1EA] rounded-[10px] px-3 py-2 text-sm font-semibold text-[#102A43] hover:bg-[#F5F7FA]"
//           >
//             <RefreshCw className="w-4 h-4" /> Refresh
//           </button>
//           <button
//             type="button"
//             onClick={() => void load({ markRead: true })}
//             className="inline-flex items-center gap-2 bg-[#EFF7FF] border border-[#B7D7F7] rounded-[10px] px-3 py-2 text-sm font-semibold text-[#0B69B7] hover:bg-[#E6F2FF]"
//           >
//             <Eye className="w-4 h-4" /> Mark visible as read
//           </button>
//         </div>
//       </div>

//       <div className="bg-white rounded-[12px] border border-[#D9E1EA] overflow-hidden">
//         <div className="grid grid-cols-12 gap-0 border-b border-[#E5EAF0] bg-[#F8FAFC] px-4 py-3 text-[11px] font-semibold text-[#627D98] uppercase tracking-wide">
//           <div className="col-span-5">Alert</div>
//           <div className="col-span-2">Type</div>
//           <div className="col-span-2">Severity / Status</div>
//           <div className="col-span-2">Last seen</div>
//           <div className="col-span-1 text-right">Actions</div>
//         </div>

//         {loading ? (
//           <div className="p-4 text-sm text-[#627D98]">Loading alerts…</div>
//         ) : filtered.length === 0 ? (
//           <div className="p-4 text-sm text-[#627D98]">No alerts found.</div>
//         ) : (
//           <div className="divide-y divide-[#E5EAF0]">
//             {filtered.map((alert) => (
//               <div key={alert.id} className="grid grid-cols-12 gap-3 px-4 py-4">
//                 <div className="col-span-12 lg:col-span-5 min-w-0">
//                   <div className="flex items-start gap-2">
//                     <AlertTriangle className="w-4 h-4 text-[#B45309] mt-0.5 shrink-0" />
//                     <div className="min-w-0">
//                       <p className="text-sm font-heading font-semibold text-[#102A43] truncate">{alert.title}</p>
//                       <p className="mt-1 text-xs text-[#627D98] break-words">{alert.message}</p>
//                       {alert.source_reference ? (
//                         <p className="mt-1 text-[11px] text-[#486581]">Ref: {alert.source_reference}</p>
//                       ) : null}
//                     </div>
//                   </div>
//                 </div>

//                 <div className="col-span-6 lg:col-span-2">
//                   <p className="text-xs font-semibold text-[#102A43]">{alert.alert_type_label || alert.alert_type}</p>
//                   <p className="mt-1 text-[11px] text-[#627D98]">Occurrences: {alert.occurrences}</p>
//                 </div>

//                 <div className="col-span-6 lg:col-span-2 flex flex-col gap-2">
//                   <span className={`inline-flex w-fit items-center rounded-full px-2.5 py-1 text-[11px] font-semibold ${severityPill(alert.severity)}`}>
//                     {alert.severity}
//                   </span>
//                   <span className={`inline-flex w-fit items-center rounded-full px-2.5 py-1 text-[11px] font-semibold ${statusPill(alert.status)}`}>
//                     {alert.status}
//                   </span>
//                 </div>

//                 <div className="col-span-6 lg:col-span-2">
//                   <p className="text-xs text-[#102A43]">
//                     {alert.last_seen_at ? new Date(alert.last_seen_at).toLocaleString() : "—"}
//                   </p>
//                   <p className="mt-1 text-[11px] text-[#627D98]">
//                     First: {alert.first_seen_at ? new Date(alert.first_seen_at).toLocaleDateString() : "—"}
//                   </p>
//                 </div>

//                 <div className="col-span-6 lg:col-span-1 flex items-center justify-end gap-2">
//                   <button
//                     type="button"
//                     disabled={updatingId === alert.id}
//                     onClick={() => void updateStatus(alert.id, "acknowledged")}
//                     className="inline-flex items-center justify-center h-9 w-9 rounded-[10px] border border-[#B7D7F7] bg-[#EFF7FF] text-[#0B69B7] hover:bg-[#E6F2FF] disabled:opacity-60"
//                     aria-label="Acknowledge"
//                     title="Acknowledge"
//                   >
//                     <CheckCircle2 className="w-4 h-4" />
//                   </button>
//                   <button
//                     type="button"
//                     disabled={updatingId === alert.id}
//                     onClick={() => void updateStatus(alert.id, "resolved")}
//                     className="inline-flex items-center justify-center h-9 w-9 rounded-[10px] border border-[#009877]/25 bg-[#009877]/10 text-[#006F57] hover:bg-[#009877]/15 disabled:opacity-60"
//                     aria-label="Resolve"
//                     title="Resolve"
//                   >
//                     <CheckCircle2 className="w-4 h-4" />
//                   </button>
//                   <button
//                     type="button"
//                     disabled={updatingId === alert.id}
//                     onClick={() => void updateStatus(alert.id, "dismissed")}
//                     className="inline-flex items-center justify-center h-9 w-9 rounded-[10px] border border-[#D9E1EA] bg-white text-[#486581] hover:bg-[#F5F7FA] disabled:opacity-60"
//                     aria-label="Dismiss"
//                     title="Dismiss"
//                   >
//                     <XCircle className="w-4 h-4" />
//                   </button>
//                 </div>
//               </div>
//             ))}
//           </div>
//         )}
//       </div>
//     </div>
//   );
// }

"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  getAdminAlerts,
  updateAdminAlertStatus,
  type AdminAlert,
  type AdminAlertsResponse,
  type AdminNotification,
} from "@/lib/admin-auth";
import { getAlertTypeLabel } from "@/lib/alert-formatters";
import toast from "react-hot-toast";
import { motion } from "framer-motion";
import { AlertTriangle, CircleCheck, TimerReset, X } from "lucide-react";
import { useSetAdminPageChrome } from "@/components/console/AdminPageChromeContext";
import { useAdminEmbedQuery } from "@/lib/admin-embed-query";
import { dispatchOpenAdminCase } from "@/lib/admin-open-case";

function isCriticalSignal(severity?: string | null) {
  const value = String(severity || "").toLowerCase();
  return value === "super_critical" || value === "critical" || value === "high";
}

function severityRank(severity?: string | null) {
  const value = String(severity || "").toLowerCase();
  if (value === "super_critical") return 0;
  if (value === "critical") return 1;
  if (value === "high") return 2;
  if (value === "medium") return 3;
  return 4;
}

function severityPillClass(severity?: string | null) {
  const value = String(severity || "").toLowerCase();
  if (value === "super_critical") return "bg-[#7F1D1D] text-white border-[#7F1D1D]";
  if (value === "critical") return "bg-[#FEF3F2] text-[#B42318] border-[#FECDCA]";
  if (value === "high") return "bg-[#FFFAEB] text-[#B54708] border-[#FEDF89]";
  if (value === "low") return "bg-[#F5F7FA] text-[#486581] border-[#D9E1EA]";
  return "bg-[#F0F9FF] text-[#026AA2] border-[#B9E6FE]";
}

function severityLabel(severity?: string | null) {
  const value = String(severity || "").toLowerCase();
  if (value === "super_critical") return "Super Critical";
  if (value === "critical") return "Critical";
  return value || "medium";
}

function matchesKpi(alert: AdminAlert, kpiFilter: "all" | "open" | "critical") {
  const status = String(alert.status || "").toLowerCase();
  if (kpiFilter === "open") return status === "open";
  if (kpiFilter === "critical") return isCriticalSignal(alert.severity);
  return true;
}

function parseFocusKey(raw: string | null | undefined) {
  const value = String(raw || "").trim();
  if (!value) return { focusKey: "", alertId: null as number | null };
  if (value.startsWith("alert-")) {
    const alertId = Number(value.slice(6));
    return { focusKey: value, alertId: Number.isFinite(alertId) ? alertId : null };
  }
  const asNumber = Number(value);
  if (Number.isFinite(asNumber) && asNumber > 0 && /^\d+$/.test(value)) {
    return { focusKey: `alert-${asNumber}`, alertId: asNumber };
  }
  return { focusKey: value, alertId: null as number | null };
}

function alertApplicationId(alert: AdminAlert) {
  const metadata = alert.metadata || {};
  const raw = metadata.application_id ?? metadata.applicationId;
  const parsed = Number(raw);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
}

export default function AlertsPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const embedQuery = useAdminEmbedQuery();
  const embedParams = useMemo(() => new URLSearchParams(embedQuery), [embedQuery]);
  const [alertsData, setAlertsData] = useState<AdminAlertsResponse | null>(null);
  const [updatingAlertId, setUpdatingAlertId] = useState<number | null>(null);
  const [kpiFilter, setKpiFilter] = useState<"all" | "open" | "critical">("all");
  const focusCardRef = useRef<HTMLDivElement | null>(null);

  const focusRaw =
    searchParams.get("focus") ||
    searchParams.get("alert") ||
    searchParams.get("notification") ||
    embedParams.get("focus") ||
    embedParams.get("alert") ||
    embedParams.get("notification") ||
    "";
  const { focusKey, alertId: focusedAlertId } = parseFocusKey(focusRaw);
  const queryApplicationId = Number(
    searchParams.get("applicationId") || embedParams.get("applicationId") || 0,
  );

  useSetAdminPageChrome({
    title: "Alerts",
    subtitle: "NDR / SLA",
    icon: AlertTriangle,
    syncKey: `${alertsData?.summary?.open ?? 0}|${updatingAlertId ?? ""}|${kpiFilter}`,
  });

  useEffect(() => {
    const loadAlerts = async () => {
      try {
        const payload = await getAdminAlerts();
        setAlertsData(payload);
      } catch (error) {
        toast.error(error instanceof Error ? error.message : "Failed to load alerts data.");
      }
    };

    void loadAlerts();

    const intervalId = window.setInterval(() => {
      void loadAlerts();
    }, 60000);

    return () => {
      window.clearInterval(intervalId);
    };
  }, []);

  const alertFeed = useMemo(() => alertsData?.alerts ?? [], [alertsData]);
  const notifications = useMemo(() => alertsData?.notifications ?? [], [alertsData]);

  const criticalCount = useMemo(() => Number(alertsData?.summary?.critical ?? 0), [alertsData]);
  const openCount = useMemo(() => Number(alertsData?.summary?.open ?? 0), [alertsData]);

  const rankedAlerts = useMemo(() => {
    const rows = alertFeed.map((alert) => ({
      alert,
      match: matchesKpi(alert, kpiFilter),
    }));

    rows.sort((a, b) => {
      // Matching KPI rows always float to the top.
      if (a.match !== b.match) return a.match ? -1 : 1;

      if (kpiFilter === "critical") {
        // Critical severity before high; acknowledged high/critical before open
        // so this view differs immediately from the Open KPI at the top.
        const bySeverity = severityRank(a.alert.severity) - severityRank(b.alert.severity);
        if (bySeverity !== 0) return bySeverity;
        const aOpen = String(a.alert.status || "").toLowerCase() === "open" ? 1 : 0;
        const bOpen = String(b.alert.status || "").toLowerCase() === "open" ? 1 : 0;
        if (aOpen !== bOpen) return aOpen - bOpen;
      }

      if (kpiFilter === "open") {
        const bySeverity = severityRank(a.alert.severity) - severityRank(b.alert.severity);
        if (bySeverity !== 0) return bySeverity;
      }

      const aTime = a.alert.last_seen_at ? new Date(a.alert.last_seen_at).getTime() : 0;
      const bTime = b.alert.last_seen_at ? new Date(b.alert.last_seen_at).getTime() : 0;
      return bTime - aTime;
    });

    return rows;
  }, [alertFeed, kpiFilter]);

  const matchedAlerts = useMemo(() => rankedAlerts.filter((row) => row.match), [rankedAlerts]);
  const otherAlerts = useMemo(
    () => (kpiFilter === "all" ? [] : rankedAlerts.filter((row) => !row.match)),
    [kpiFilter, rankedAlerts],
  );

  const rankedNotifications = useMemo(() => {
    const rows = notifications.map((row) => {
      const id = String(row.id || "");
      let match = true;
      if (kpiFilter === "open") {
        match = id.startsWith("alert-") && !row.is_read;
      } else if (kpiFilter === "critical") {
        match = isCriticalSignal(row.severity);
      }
      return { row, match };
    });

    rows.sort((a, b) => {
      if (a.match !== b.match) return a.match ? -1 : 1;
      if (kpiFilter === "critical") {
        const bySeverity = severityRank(a.row.severity) - severityRank(b.row.severity);
        if (bySeverity !== 0) return bySeverity;
      }
      const aTime = a.row.timestamp ? new Date(a.row.timestamp).getTime() : 0;
      const bTime = b.row.timestamp ? new Date(b.row.timestamp).getTime() : 0;
      return bTime - aTime;
    });

    return rows;
  }, [kpiFilter, notifications]);

  const matchedNotifications = useMemo(
    () => rankedNotifications.filter((item) => item.match).map((item) => item.row),
    [rankedNotifications],
  );

  const focusedAlert = useMemo(() => {
    if (!focusedAlertId) return null;
    return alertFeed.find((alert) => Number(alert.id) === focusedAlertId) || null;
  }, [alertFeed, focusedAlertId]);

  const focusedNotification = useMemo(() => {
    if (!focusKey) return null;
    return notifications.find((row) => String(row.id) === focusKey) || null;
  }, [focusKey, notifications]);

  const hasFocus = Boolean(focusKey);
  const focusedApplicationId =
    (Number.isFinite(queryApplicationId) && queryApplicationId > 0 ? queryApplicationId : null) ||
    (focusedAlert ? alertApplicationId(focusedAlert) : null) ||
    (focusedNotification?.application_id ? Number(focusedNotification.application_id) : null);

  useEffect(() => {
    if (!hasFocus) return;
    focusCardRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [hasFocus, focusKey, focusedAlert?.id, focusedNotification?.id]);

  const clearFocus = () => {
    if (embedQuery) {
      router.replace("/admin/alerts");
      return;
    }
    router.replace("/admin/alerts");
  };

  const openFocusedCase = () => {
    if (!focusedApplicationId) return;
    const openedInPlace = dispatchOpenAdminCase({ applicationId: focusedApplicationId });
    if (openedInPlace) return;
    router.push(`/admin/kanban?applicationId=${encodeURIComponent(String(focusedApplicationId))}`);
  };

  const filterLabel =
    kpiFilter === "open"
      ? "Open alerts"
      : kpiFilter === "critical"
        ? "Critical / high signals"
        : "All alerts";

  const handleAlertStatusUpdate = async (alert: AdminAlert, status: "acknowledged" | "resolved" | "dismissed") => {
    try {
      setUpdatingAlertId(alert.id);
      await updateAdminAlertStatus(alert.id, status);
      const refreshed = await getAdminAlerts();
      setAlertsData(refreshed);
      toast.success(`Alert marked as ${status}.`);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to update alert.");
    } finally {
      setUpdatingAlertId(null);
    }
  };

  const kpiCards = [
    { key: "open" as const, label: "Open alerts", value: openCount, icon: AlertTriangle, tone: "text-[#B42318]" },
    { key: "critical" as const, label: "Critical signals", value: criticalCount, icon: TimerReset, tone: "text-[#9C4F17]" },
    { key: "all" as const, label: "Auto-monitored", value: "Realtime", icon: CircleCheck, tone: "text-[#009877]" },
  ];

  const renderFocusedNotification = (notification: AdminNotification) => (
    <div
      ref={focusCardRef}
      className="rounded-[12px] border border-[#009877] bg-[#F3FBF8] p-4 shadow-sm ring-2 ring-[#009877]/20"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-[#006F57]">Opened from notification</p>
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
            <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${severityPillClass(notification.severity)}`}>
              {severityLabel(notification.severity)}
            </span>
            <span className="inline-flex items-center rounded-full border border-[#D9E1EA] bg-white px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-[#486581]">
              {notification.type_label || getAlertTypeLabel(notification.type)}
            </span>
          </div>
          <p className="mt-2 text-base font-heading font-semibold text-[#102A43]">{notification.message}</p>
          <p className="mt-1 text-xs text-[#627D98]">
            {notification.timestamp ? new Date(notification.timestamp).toLocaleString() : ""}
          </p>
        </div>
        <button
          type="button"
          onClick={clearFocus}
          className="inline-flex items-center gap-1 rounded-[8px] border border-[#D9E1EA] bg-white px-2.5 py-1.5 text-xs font-semibold text-[#486581] hover:bg-[#F5F7FA]"
        >
          <X className="h-3.5 w-3.5" />
          Show all alerts
        </button>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        {focusedApplicationId ? (
          <button
            type="button"
            onClick={openFocusedCase}
            className="rounded-full bg-[#009877] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#007B61]"
          >
            Open related case
          </button>
        ) : null}
      </div>
    </div>
  );

  const renderAlertCard = (alert: AdminAlert, matched: boolean) => {
    const severity = String(alert.severity || "medium");
    const isFocused = focusedAlertId != null && Number(alert.id) === focusedAlertId;
    const meta = (alert.metadata || {}) as Record<string, unknown>;
    const detailLines: string[] = [];

    if (alert.alert_type === "staff_idle") {
      const staffName = String(meta.staff_name || "").trim();
      const idleMinutes = meta.idle_minutes;
      if (staffName) {
        detailLines.push(
          idleMinutes != null && idleMinutes !== ""
            ? `Staff: ${staffName} · idle ${idleMinutes} min`
            : `Staff: ${staffName}`,
        );
      }
    }

    if (alert.alert_type === "correction" || alert.alert_type === "sla_breach" || alert.alert_type === "payment_pending") {
      const sampleCases = Array.isArray(meta.sample_cases)
        ? (meta.sample_cases as Record<string, unknown>[])
        : Array.isArray(meta.examples)
          ? (meta.examples as Record<string, unknown>[])
          : [];
      if (sampleCases.length > 0) {
        for (const item of sampleCases.slice(0, 6)) {
          const customer = String(item.customer_name || "").trim();
          const file = String(item.file_number || item.reference_number || item.reference || "").trim();
          if (customer && file) detailLines.push(`${customer} · File ${file}`);
          else if (file) detailLines.push(`File ${file}`);
          else if (customer) detailLines.push(customer);
        }
      } else {
        const customer = String(meta.customer_name || "").trim();
        const file = String(
          meta.file_number || meta.file_reference || (alert.alert_type === "sla_breach" ? "" : alert.source_reference) || "",
        ).trim();
        if (customer || (file && !file.startsWith("stage:"))) {
          detailLines.push([customer && `Customer: ${customer}`, file && `File ${file}`].filter(Boolean).join(" · "));
        }
      }
    }

    const taskRows = Array.isArray(meta.task_ids) ? (meta.task_ids as Record<string, unknown>[]) : [];

    return (
      <motion.div
        key={alert.id}
        ref={isFocused ? focusCardRef : undefined}
        whileHover={{ y: matched ? -2 : 0 }}
        className={`rounded-[12px] border p-4 flex flex-col gap-3 shadow-sm transition sm:flex-row sm:items-start sm:justify-between ${
          isFocused
            ? "bg-[#F3FBF8] border-[#009877] ring-2 ring-[#009877]/25"
            : matched
              ? "bg-white border-[#009877]/45 ring-1 ring-[#009877]/15"
              : "bg-[#F8FAFC] border-[#E5EAF0] opacity-55"
        }`}
      >
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5 mb-1">
            <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${severityPillClass(severity)}`}>
              {severityLabel(severity)}
            </span>
            <span className="inline-flex items-center rounded-full border border-[#D9E1EA] bg-white px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-[#486581]">
              {alert.status}
            </span>
            {!matched ? (
              <span className="text-[10px] uppercase tracking-wide text-[#829AB1]">Outside filter</span>
            ) : null}
          </div>
          <p className="text-sm text-[#102A43] font-medium">{alert.title}</p>
          <p className="text-xs text-[#627D98]">{alert.formatted_message || alert.message || alert.source_reference}</p>
          {detailLines.map((line) => (
            <p key={line} className="text-xs text-[#334E68] mt-0.5 font-medium">
              {line}
            </p>
          ))}
          {taskRows.map((task) => {
            const file = String(task.file_number || task.application__reference_number || "N/A");
            const customer = String(task.customer_name || "").trim();
            const assignee = String(task.assigned_staff_name || "").trim();
            const due = task.deadline
              ? new Date(String(task.deadline)).toLocaleDateString("en-IN", { day: "2-digit", month: "short" })
              : "—";
            return (
              <p key={String(task.id)} className="text-xs text-[#B42318] mt-0.5">
                #{file}
                {customer ? ` · ${customer}` : ""}
                {assignee ? ` · Staff: ${assignee}` : ""}
                {" — "}
                {String(task.task_type || "task").replace(/_/g, " ")}
                {" — "}
                {String(task.priority || "").toUpperCase()}
                {" — due "}
                {due}
              </p>
            );
          })}
          <p className="mt-1 text-[11px] uppercase tracking-[0.08em] text-[#486581]">
            {alert.alert_type_label || getAlertTypeLabel(alert.alert_type)}
          </p>
        </div>
        <div className="grid grid-cols-2 gap-2 shrink-0 w-full sm:w-auto sm:flex sm:flex-row sm:flex-wrap">
          {isFocused && focusedApplicationId ? (
            <button
              type="button"
              className="col-span-2 sm:col-span-1 w-full sm:w-auto text-xs px-3 py-2 rounded-full bg-white text-[#006F57] border border-[#009877]/40 font-semibold"
              onClick={openFocusedCase}
            >
              Open case
            </button>
          ) : null}
          <motion.button
            whileTap={{ scale: 0.97 }}
            className="w-full sm:w-auto text-xs px-3 py-2 rounded-full bg-[#F5F7FA] text-[#334E68] border-[0.5px] border-[#D9E1EA] disabled:opacity-60"
            onClick={() => void handleAlertStatusUpdate(alert, "dismissed")}
            disabled={updatingAlertId === alert.id || alert.status === "dismissed"}
          >
            Dismiss
          </motion.button>
          <motion.button
            whileTap={{ scale: 0.97 }}
            className="w-full sm:w-auto text-xs px-3 py-2 rounded-full bg-[#009877] text-white hover:bg-[#007B61] disabled:opacity-60"
            onClick={() => void handleAlertStatusUpdate(alert, "acknowledged")}
            disabled={updatingAlertId === alert.id || alert.status === "acknowledged"}
          >
            Acknowledge
          </motion.button>
        </div>
      </motion.div>
    );
  };

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35, ease: "easeOut" }}
      className="space-y-5 font-body max-w-[1300px] mx-auto"
    >
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        {kpiCards.map((card) => {
          const selected = kpiFilter === card.key;
          return (
            <button
              key={card.key}
              type="button"
              onClick={() => setKpiFilter((current) => (current === card.key && card.key !== "all" ? "all" : card.key))}
              aria-pressed={selected}
              className={`bg-white border-[0.5px] rounded-[12px] p-3 text-left transition ${
                selected ? "border-[#009877] ring-1 ring-[#009877]/25 bg-[#009877]/5" : "border-[#D9E1EA] hover:bg-[#F8FAFC]"
              }`}
            >
              <p className="text-xs text-[#627D98]">{card.label}</p>
              <p className={`mt-1 text-lg font-heading font-semibold text-[#102A43] inline-flex items-center gap-2`}>
                <card.icon className={`w-4 h-4 ${card.tone}`} />
                {card.value}
              </p>
              <p className="mt-1 text-[11px] text-[#829AB1]">
                {selected && card.key !== "all" ? "Pinned to top" : "Click to pin matching first"}
              </p>
            </button>
          );
        })}
      </div>

      {hasFocus ? (
        <div className="space-y-3">
          {focusedAlert ? (
            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-[#006F57]">Opened from notification</p>
                <button
                  type="button"
                  onClick={clearFocus}
                  className="inline-flex items-center gap-1 rounded-[8px] border border-[#D9E1EA] bg-white px-2.5 py-1.5 text-xs font-semibold text-[#486581] hover:bg-[#F5F7FA]"
                >
                  <X className="h-3.5 w-3.5" />
                  Show all alerts
                </button>
              </div>
              {renderAlertCard(focusedAlert, true)}
            </div>
          ) : focusedNotification ? (
            renderFocusedNotification(focusedNotification)
          ) : (
            <div className="rounded-[12px] border border-[#D9E1EA] bg-white p-4 text-sm text-[#627D98]">
              That notification could not be found. It may already be resolved.
              <button type="button" onClick={clearFocus} className="ml-2 font-semibold text-[#009877] hover:underline">
                Show all alerts
              </button>
            </div>
          )}
          {alertFeed.length > 1 ? (
            <details className="rounded-[12px] border border-[#D9E1EA] bg-white p-3">
              <summary className="cursor-pointer text-sm font-semibold text-[#486581]">
                Other alerts ({alertFeed.filter((alert) => Number(alert.id) !== focusedAlertId).length})
              </summary>
              <div className="mt-3 space-y-3">
                {alertFeed
                  .filter((alert) => Number(alert.id) !== focusedAlertId)
                  .map((alert) => renderAlertCard(alert, true))}
              </div>
            </details>
          ) : null}
        </div>
      ) : (
        <>
          <div className="rounded-[12px] border border-[#D9E1EA] bg-white px-4 py-2.5 flex flex-wrap items-center justify-between gap-2">
            <p className="text-sm font-medium text-[#102A43]">
              {filterLabel}: <span className="font-semibold text-[#009877]">{matchedAlerts.length}</span>
              {kpiFilter !== "all" ? (
                <span className="text-[#627D98] font-normal"> matching · shown first</span>
              ) : null}
            </p>
            {kpiFilter === "critical" ? (
              <p className="text-xs text-[#627D98]">Includes high + critical · acknowledged criticals listed before open</p>
            ) : null}
          </div>

          <div className="space-y-3">
            {matchedAlerts.length === 0 ? (
              <div className="rounded-[12px] border border-[#D9E1EA] bg-white p-6 text-center text-sm text-[#627D98]">
                No alerts match this KPI filter.
              </div>
            ) : (
              matchedAlerts.map(({ alert }) => renderAlertCard(alert, true))
            )}

            {otherAlerts.length > 0 ? (
              <div className="pt-2 space-y-3">
                <p className="text-xs font-semibold uppercase tracking-[0.08em] text-[#829AB1]">
                  Other alerts ({otherAlerts.length})
                </p>
                {otherAlerts.map(({ alert }) => renderAlertCard(alert, false))}
              </div>
            ) : null}
          </div>
        </>
      )}

      {!hasFocus || (!focusedAlert && focusedNotification) ? (
      <div className="bg-white border-[0.5px] border-[#D9E1EA] rounded-[12px] overflow-hidden">
        <div className="px-4 py-3 border-b border-[#E5EAF0] flex items-center justify-between">
          <h2 className="text-sm font-heading font-semibold text-[#102A43]">Alert handling queue</h2>
          <span className="text-xs text-[#627D98]">
            {matchedNotifications.length} matching
            {kpiFilter !== "all" ? " · pinned first" : ""}
          </span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-[#F5F7FA] text-[#486581]">
              <tr>
                <th className="px-4 py-2.5 text-left">Case</th>
                <th className="px-4 py-2.5 text-left">Owner</th>
                <th className="px-4 py-2.5 text-left">Age</th>
                <th className="px-4 py-2.5 text-left">Priority</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E5EAF0] text-[#334E68]">
              {rankedNotifications.length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-4 py-8 text-center text-[#627D98]">
                    No queue items for this KPI filter.
                  </td>
                </tr>
              ) : (
                rankedNotifications.map(({ row: notification, match }) => {
                  const isFocusedRow = focusKey && String(notification.id) === focusKey;
                  return (
                  <tr
                    key={notification.id}
                    className={
                      isFocusedRow
                        ? "bg-[#F3FBF8] ring-2 ring-inset ring-[#009877]/30"
                        : match
                          ? "bg-white"
                          : "bg-[#F8FAFC] opacity-55"
                    }
                  >
                    <td className="px-4 py-2.5">
                      <span>{notification.message}</span>
                      {Array.isArray(notification.task_ids) &&
                        notification.task_ids.map((task) => (
                          <p key={String(task.id)} className="text-xs text-[#B42318] mt-0.5">
                            #{String(task.application__reference_number ?? "N/A")} — {String(task.task_type)} —{" "}
                            {String(task.priority).toUpperCase()} — due{" "}
                            {new Date(String(task.deadline)).toLocaleDateString("en-IN", {
                              day: "2-digit",
                              month: "short",
                            })}
                          </p>
                        ))}
                      {!match ? (
                        <p className="mt-0.5 text-[10px] uppercase tracking-wide text-[#829AB1]">Outside filter</p>
                      ) : null}
                    </td>
                    <td className="px-4 py-2.5">
                      {notification.assignee_name ||
                        notification.actor ||
                        notification.type_label ||
                        getAlertTypeLabel(notification.type)}
                    </td>
                    <td className="px-4 py-2.5">
                      {new Date(notification.timestamp).toLocaleTimeString([], {
                        hour: "2-digit",
                        minute: "2-digit",
                      })}
                    </td>
                    <td className="px-4 py-2.5">
                      <span
                        className={`text-xs px-2 py-0.5 rounded-full font-medium border ${severityPillClass(
                          notification.severity,
                        )}`}
                      >
                        {notification.severity
                          ? notification.severity.charAt(0).toUpperCase() + notification.severity.slice(1)
                          : "Medium"}
                      </span>
                    </td>
                  </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
      ) : null}

      <div className="space-y-2">
        <details className="bg-white border border-[#D9E1EA] rounded-[12px] p-3 group">
          <summary className="list-none cursor-pointer text-sm font-heading font-semibold text-[#102A43] flex items-center justify-between">
            Alert response SOP
            <span className="text-[#627D98] group-open:rotate-180 transition-transform">⌄</span>
          </summary>
          <p className="mt-2 text-sm text-[#486581]">Critical alerts must be acknowledged within 15 minutes, tagged to owner, and escalated to Ops if unresolved after 1 hour.</p>
        </details>
        <details className="bg-white border border-[#D9E1EA] rounded-[12px] p-3 group">
          <summary className="list-none cursor-pointer text-sm font-heading font-semibold text-[#102A43] flex items-center justify-between">
            Follow-up cadence
            <span className="text-[#627D98] group-open:rotate-180 transition-transform">⌄</span>
          </summary>
          <p className="mt-2 text-sm text-[#486581]">Cases with pending customer action are re-pinged at 4h, 24h, and 48h, then moved to priority review queue.</p>
        </details>
      </div>
    </motion.div>
  );
}

