"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import toast from "react-hot-toast";
import { ArrowLeft, ClipboardList, RefreshCw } from "lucide-react";
import { useAdminAuth } from "@/context/AdminAuthContext";
import { useSetAdminPageChrome } from "@/components/console/AdminPageChromeContext";
import { SlideOverPanel } from "@/components/console/kanban/SlideOverPanel";
import { useAdminCaseSlideOver } from "@/components/console/kanban/useAdminCaseSlideOver";
import { ExpressBadge } from "@/components/console/ExpressBadge";
import { compareExpressFirst, taskIsExpress } from "@/lib/kanban";
import {
  formatTaskStatusLabel,
  getTaskEffectiveStatus,
  listAllCases,
  staffIdsMatch,
  type AdminTaskItem,
} from "@/lib/admin-auth";

function formatWhen(value?: string | null) {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "—";
  return parsed.toLocaleString(undefined, {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatTaskType(task: AdminTaskItem) {
  const label = String(task.task_label || "").trim();
  if (label) return label;
  return String(task.task_type || "")
    .replace(/_/g, " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function caseKey(task: AdminTaskItem): string {
  if (task.application != null && task.application !== "") return `id:${task.application}`;
  const ref = String(task.application_reference || "").trim();
  if (ref) return `ref:${ref}`;
  return `task:${task.id}`;
}

function pickPrimaryTaskForCase(caseTasks: AdminTaskItem[]): AdminTaskItem {
  const openStatuses = new Set(["new", "in_progress", "blocked"]);
  const open = caseTasks.filter((task) => openStatuses.has(getTaskEffectiveStatus(task)));
  if (open.length) {
    return [...open].sort((a, b) => {
      const aTs = new Date(a.updated_at || a.created_at || 0).getTime();
      const bTs = new Date(b.updated_at || b.created_at || 0).getTime();
      return bTs - aTs;
    })[0];
  }
  return [...caseTasks].sort((a, b) => Number(b.id || 0) - Number(a.id || 0))[0];
}

function dedupeTasksByCase(list: AdminTaskItem[]): AdminTaskItem[] {
  const groups = new Map<string, AdminTaskItem[]>();
  for (const task of list) {
    const key = caseKey(task);
    const bucket = groups.get(key);
    if (bucket) bucket.push(task);
    else groups.set(key, [task]);
  }
  return Array.from(groups.values()).map(pickPrimaryTaskForCase).sort(compareExpressFirst);
}

export default function AdminAllCasesPage() {
  const { adminUser } = useAdminAuth();
  const [tasks, setTasks] = useState<AdminTaskItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState("");

  const {
    selectedCase,
    selectedCaseDetails,
    selectedCaseDocuments,
    detailsLoading,
    detailsError,
    documentsLoading,
    documentsError,
    isOpen,
    openCaseByApplicationId,
    closeCase,
    handleStageResolved,
  } = useAdminCaseSlideOver();

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const payload = await listAllCases({ limit: 500 });
      setTasks(dedupeTasksByCase(payload));
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to load all cases.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const filteredTasks = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    if (!query) return tasks;
    return tasks.filter((task) => {
      const haystack = [
        task.application_reference,
        task.customer_name,
        task.service_name,
        task.assigned_staff_name || (task.assigned_staff ? "" : "unassigned"),
        task.task_type,
        task.task_label,
        task.status,
      ]
        .map((part) => String(part || "").toLowerCase())
        .join(" ");
      return haystack.includes(query);
    });
  }, [searchQuery, tasks]);

  const isCaseManager = adminUser?.role === "admin" || adminUser?.role === "ops_manager";
  const canOpenTask = useCallback(
    (task: AdminTaskItem) =>
      isCaseManager || staffIdsMatch(task.assigned_staff, adminUser?.id),
    [adminUser?.id, isCaseManager],
  );

  const handleOpenCase = (task: AdminTaskItem) => {
    if (!canOpenTask(task)) {
      toast.error("You can only open cases assigned to you.");
      return;
    }
    if (!task.application) {
      toast.error("Application not found for this case.");
      return;
    }
    void openCaseByApplicationId(task.application, {
      reference: task.application_reference,
      customer: task.customer_name,
    });
  };

  useSetAdminPageChrome({
    title: "All cases",
    subtitle: "Every case, including unassigned · admin/ops can open any case",
    icon: ClipboardList,
    search: {
      value: searchQuery,
      onChange: setSearchQuery,
      placeholder: "Search ref, customer, service, assignee…",
    },
    syncKey: `${loading}|${filteredTasks.length}|${searchQuery}`,
    meta: loading ? "Loading…" : `${filteredTasks.length} cases`,
    actions: (
      <button
        type="button"
        onClick={() => void load()}
        disabled={loading}
        className="inline-flex shrink-0 items-center gap-1.5 rounded-[8px] border border-[#D9E1EA] bg-white px-2.5 py-1.5 text-sm font-semibold text-[#102A43] hover:bg-[#F5F7FA] disabled:opacity-60"
      >
        <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
        Refresh
      </button>
    ),
  });

  return (
    <div className="space-y-4 font-body">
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
        onStageResolved={(nextStage) => {
          if (nextStage) {
            void handleStageResolved(nextStage);
          }
          void load();
        }}
      />

      <Link
        href="/admin"
        className="inline-flex items-center gap-1.5 text-sm font-semibold text-[#0B69B7] hover:underline"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to dashboard
      </Link>

      <div className="overflow-hidden rounded-[10px] border border-[#D9E1EA] bg-white">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[980px] border-collapse text-left text-sm">
            <thead className="bg-[#F8FAFC] text-[11px] uppercase tracking-wide text-[#627D98]">
              <tr className="border-b border-[#E5EAF0]">
                <th className="px-3 py-2 font-semibold">Case</th>
                <th className="px-3 py-2 font-semibold">Customer</th>
                <th className="px-3 py-2 font-semibold">Service</th>
                <th className="px-3 py-2 font-semibold">Task</th>
                <th className="px-3 py-2 font-semibold">Status</th>
                <th className="px-3 py-2 font-semibold">Assigned to</th>
                <th className="px-3 py-2 font-semibold">Updated</th>
                <th className="px-3 py-2 font-semibold text-right">Action</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr>
                  <td colSpan={8} className="px-3 py-8 text-center text-sm text-[#627D98]">
                    Loading all cases…
                  </td>
                </tr>
              ) : filteredTasks.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-3 py-8 text-center text-sm text-[#627D98]">
                    No cases match this view.
                  </td>
                </tr>
              ) : (
                filteredTasks.map((task) => {
                  const mine = canOpenTask(task);
                  const assigned = Boolean(task.assigned_staff);
                  const assignee = task.assigned_staff_name?.trim() || "Unassigned";
                  return (
                    <tr
                      key={caseKey(task)}
                      className={`border-b border-[#EEF2F6] hover:bg-[#F8FAFC] ${
                        taskIsExpress(task) ? "bg-[#FFF7ED]/60" : ""
                      }`}
                    >
                      <td className="max-w-[140px] truncate px-3 py-2 font-medium text-[#102A43]">
                        <span className="inline-flex max-w-full items-center gap-1.5 truncate">
                          {taskIsExpress(task) ? <ExpressBadge compact /> : null}
                          <span className="truncate">{task.application_reference || `Case #${task.application || task.id}`}</span>
                        </span>
                      </td>
                      <td className="max-w-[140px] truncate px-3 py-2 text-[#486581]">{task.customer_name || "—"}</td>
                      <td className="max-w-[160px] truncate px-3 py-2 text-[#486581]">{task.service_name || "—"}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-[#102A43]">{formatTaskType(task)}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-[#486581]">
                        {formatTaskStatusLabel(getTaskEffectiveStatus(task))}
                      </td>
                      <td className="max-w-[160px] truncate px-3 py-2">
                        <span
                          className={
                            !assigned
                              ? "font-semibold text-[#9C4F17]"
                              : mine
                                ? "font-semibold text-[#009877]"
                                : "text-[#486581]"
                          }
                        >
                          {assignee}
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 text-[#829AB1]">
                        {formatWhen(task.updated_at || task.created_at)}
                      </td>
                      <td className="px-3 py-2 text-right">
                        {mine ? (
                          <button
                            type="button"
                            onClick={() => handleOpenCase(task)}
                            className="rounded-[6px] border border-[#D9E1EA] px-2.5 py-1 text-[11px] font-semibold text-[#0B69B7] hover:bg-white"
                          >
                            Open
                          </button>
                        ) : (
                          <span className="text-[11px] text-[#829AB1]">View only</span>
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
