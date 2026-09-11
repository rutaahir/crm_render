"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ChevronDown, X } from "lucide-react";
import {
  formatTaskStatusLabel,
  formatTaskTypeLabel,
  getTaskEffectiveStatus,
  isTaskCompleted,
  isTaskPending,
  taskStatusBadgeClass,
  type AdminStaffInternalMessage,
  type AdminTaskItem,
} from "@/lib/admin-auth";
import { parseTaskDescription } from "@/lib/task-description";
import { ExpressBadge } from "@/components/console/ExpressBadge";
import { compareExpressFirst, taskIsExpress } from "@/lib/kanban";

export type StaffWorkloadSummary = {
  id: number;
  name: string;
  role: string;
  assigned: number;
  pending: number;
  completed: number;
  loadStatus: string;
  slaBreach: number;
};

export type StaffOption = {
  id: number;
  name: string;
  role?: string;
};

type StaffWorkloadSlideOverProps = {
  isOpen: boolean;
  onClose: () => void;
  staff: StaffWorkloadSummary | null;
  /** Tasks for this staff (respects page-level KPI/search filters). */
  tasks: AdminTaskItem[];
  /** All tasks for this staff (for sidebar KPI counts). */
  allTasks?: AdminTaskItem[];
  internalNotes?: AdminStaffInternalMessage[];
  /** Staff list for the header dropdown. */
  staffOptions?: StaffOption[];
  onSelectStaff?: (staffId: number) => void;
};

type PanelTab = "tasks" | "notes";
type CaseListFilter = "assigned" | "pending" | "completed";

function formatDateOnly(value?: string | null) {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "—" : parsed.toLocaleDateString();
}

function formatDateTime(value?: string | null) {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "—" : parsed.toLocaleString();
}

function formatTaskName(task: AdminTaskItem) {
  return formatTaskTypeLabel(task);
}

function parseTimestamp(value?: string | null) {
  if (!value) return null;
  const parsed = new Date(value).getTime();
  return Number.isNaN(parsed) ? null : parsed;
}

function formatDuration(ms: number) {
  const totalMinutes = Math.max(0, Math.round(Math.abs(ms) / 60000));
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  if (hours >= 48) {
    const days = Math.floor(hours / 24);
    const remHours = hours % 24;
    return remHours ? `${days}d ${remHours}h` : `${days}d`;
  }
  if (hours > 0) return `${hours}h ${String(minutes).padStart(2, "0")}m`;
  return `${minutes}m`;
}

function slaForTask(task: AdminTaskItem) {
  const created = parseTimestamp(task.created_at);
  const finished = parseTimestamp(task.completed_at) || parseTimestamp(task.updated_at);
  const deadline = parseTimestamp(task.deadline);
  const done = isCompleted(task);
  const end = done ? finished ?? Date.now() : Date.now();
  const elapsedMs = created != null ? end - created : null;
  const remainingMs = deadline != null ? deadline - end : null;
  const met = deadline != null && done && finished != null ? finished <= deadline : null;
  const breached = deadline != null && (done ? met === false : Date.now() > deadline);

  return {
    elapsedLabel: elapsedMs != null ? formatDuration(elapsedMs) : "—",
    remainingLabel:
      remainingMs == null
        ? "No SLA"
        : remainingMs >= 0
          ? `${formatDuration(remainingMs)} left`
          : `${formatDuration(remainingMs)} over`,
    met,
    breached,
    deadlineLabel: formatDateTime(task.deadline),
  };
}

function staffActivitySummary(task: AdminTaskItem) {
  const status = getTaskEffectiveStatus(task);
  if (status === "completed") {
    const when = task.completed_at || task.updated_at;
    return when ? `Completed ${formatDateTime(when)}` : "Marked complete";
  }
  if (status === "in_progress") {
    return task.updated_at ? `In progress · updated ${formatDateTime(task.updated_at)}` : "In progress";
  }
  if (status === "blocked") return "Waiting / needs follow-up";
  if (status === "cancelled") return "Cancelled";
  return task.created_at ? `Assigned ${formatDateTime(task.created_at)}` : "Assigned";
}

function loadStatusStyles(status: string) {
  const normalized = String(status || "").toLowerCase();
  if (normalized === "on leave") return "bg-[#FEE2E2] text-[#9B1C1C] border-[#F8B4B4]";
  if (normalized === "overloaded") return "bg-[#FEE4E2] text-[#B42318] border-[#FECDCA]";
  if (normalized === "busy") return "bg-[#FFF4E5] text-[#9C4F17] border-[#F9DBAF]";
  return "bg-[#E6F7F2] text-[#006F57] border-[#B7EBD8]";
}

function isCompleted(task: AdminTaskItem) {
  return isTaskCompleted(task);
}

/** Actionable assigned work — currently on the desk, not waiting. */
function isAssignedOpen(task: AdminTaskItem) {
  const status = getTaskEffectiveStatus(task);
  return status === "new" || status === "in_progress";
}

/** Waiting / blocked — not the same as assigned open work. */
function isWaitingPending(task: AdminTaskItem) {
  return getTaskEffectiveStatus(task) === "blocked";
}

function staffOptionLabel(option: StaffOption) {
  const role = option.role ? ` · ${String(option.role).replace(/_/g, " ")}` : "";
  return `${option.name}${role}`;
}

export function StaffHoverSelect({
  options,
  value,
  placeholder = "Choose staff…",
  disabled,
  onChange,
  className = "",
}: {
  options: StaffOption[];
  value?: number | null;
  placeholder?: string;
  disabled?: boolean;
  onChange: (staffId: number) => void;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const closeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const selected = options.find((option) => option.id === value) ?? null;

  const clearCloseTimer = () => {
    if (closeTimer.current) {
      clearTimeout(closeTimer.current);
      closeTimer.current = null;
    }
  };

  const openMenu = () => {
    if (disabled) return;
    clearCloseTimer();
    setOpen(true);
  };

  const scheduleClose = () => {
    clearCloseTimer();
    closeTimer.current = setTimeout(() => setOpen(false), 120);
  };

  useEffect(() => () => clearCloseTimer(), []);

  return (
    <div
      className={`relative ${className}`}
      onMouseEnter={openMenu}
      onMouseLeave={scheduleClose}
    >
      <button
        type="button"
        disabled={disabled}
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => {
          if (disabled) return;
          setOpen((current) => !current);
        }}
        className="inline-flex w-full items-center justify-between gap-2 rounded-[10px] border border-[#D9E1EA] bg-white px-3 py-2 text-left text-sm font-semibold text-[#102A43] outline-none hover:border-[#009877] focus:border-[#009877] focus:ring-2 focus:ring-[#009877]/20 disabled:bg-[#F8FAFC] disabled:text-[#829AB1]"
      >
        <span className={`truncate ${selected ? "text-[#102A43]" : "text-[#829AB1] font-medium"}`}>
          {selected ? staffOptionLabel(selected) : placeholder}
        </span>
        <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md border border-[#D9E1EA] bg-[#F8FAFC] text-[#486581]">
          <ChevronDown className={`h-3.5 w-3.5 transition-transform ${open ? "rotate-180" : ""}`} />
        </span>
      </button>
      {open && !disabled ? (
        <ul
          role="listbox"
          className="absolute z-30 mt-1 max-h-64 w-full overflow-auto rounded-[10px] border border-[#D9E1EA] bg-white py-1 shadow-[0_12px_28px_rgba(15,42,67,0.14)]"
        >
          {options.map((option) => {
            const active = option.id === value;
            return (
              <li key={option.id} role="option" aria-selected={active}>
                <button
                  type="button"
                  className={`flex w-full px-3 py-2 text-left text-sm ${
                    active ? "bg-[#E6F7F2] font-semibold text-[#006F57]" : "text-[#102A43] hover:bg-[#F8FAFC]"
                  }`}
                  onClick={() => {
                    onChange(option.id);
                    setOpen(false);
                  }}
                >
                  {staffOptionLabel(option)}
                </button>
              </li>
            );
          })}
        </ul>
      ) : null}
    </div>
  );
}

export function StaffWorkloadSlideOver({
  isOpen,
  onClose,
  staff,
  tasks,
  allTasks,
  internalNotes = [],
  staffOptions,
  onSelectStaff,
}: StaffWorkloadSlideOverProps) {
  const [activeTab, setActiveTab] = useState<PanelTab>("tasks");
  const [selectedTaskId, setSelectedTaskId] = useState<number | null>(null);
  const [listFilter, setListFilter] = useState<CaseListFilter>("assigned");
  const [mounted, setMounted] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    if (!isOpen) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previousOverflow;
    };
  }, [isOpen]);

  const sourceTasks = allTasks ?? tasks;

  const kpiCounts = useMemo(() => {
    return {
      assigned: sourceTasks.filter(isAssignedOpen).length,
      pending: sourceTasks.filter(isWaitingPending).length,
      completed: sourceTasks.filter(isCompleted).length,
    };
  }, [sourceTasks]);

  const filteredListTasks = useMemo(() => {
    let list = tasks;
    if (listFilter === "assigned") list = tasks.filter(isAssignedOpen);
    else if (listFilter === "pending") list = tasks.filter(isWaitingPending);
    else if (listFilter === "completed") list = tasks.filter(isCompleted);
    return [...list].sort((a, b) => {
      if (listFilter === "completed") {
        const aTime = parseTimestamp(a.completed_at) || parseTimestamp(a.updated_at) || 0;
        const bTime = parseTimestamp(b.completed_at) || parseTimestamp(b.updated_at) || 0;
        return bTime - aTime;
      }
      const pendingA = isTaskPending(a) ? 0 : 1;
      const pendingB = isTaskPending(b) ? 0 : 1;
      if (pendingA !== pendingB) return pendingA - pendingB;
      return compareExpressFirst(a, b);
    });
  }, [listFilter, tasks]);

  const scrollToTop = () => {
    scrollRef.current?.scrollTo({ top: 0, behavior: "smooth" });
  };

  useEffect(() => {
    if (!isOpen) {
      setSelectedTaskId(null);
      setActiveTab("tasks");
      setListFilter("assigned");
    }
  }, [isOpen]);

  useEffect(() => {
    setSelectedTaskId(null);
    setActiveTab("tasks");
    setListFilter("assigned");
    scrollToTop();
  }, [staff?.id]);

  useEffect(() => {
    if (selectedTaskId && !tasks.some((t) => t.id === selectedTaskId) && !sourceTasks.some((t) => t.id === selectedTaskId)) {
      setSelectedTaskId(null);
      scrollToTop();
    }
  }, [tasks, selectedTaskId, sourceTasks]);

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isOpen, onClose]);

  if (!mounted || !isOpen || !staff) return null;

  const selectedTask = selectedTaskId
    ? tasks.find((t) => t.id === selectedTaskId) ?? sourceTasks.find((t) => t.id === selectedTaskId) ?? null
    : null;

  const dropdownStaff = (staffOptions?.length
    ? staffOptions
    : [{ id: staff.id, name: staff.name, role: staff.role }]
  ).filter((row) => String(row.role || "").trim().toLowerCase() !== "admin");

  const handleClose = () => {
    setSelectedTaskId(null);
    onClose();
  };

  const handleSelectTask = (taskId: number) => {
    setSelectedTaskId(taskId);
  };

  const handleListFilter = (filter: CaseListFilter) => {
    setListFilter(filter);
    setSelectedTaskId(null);
    setActiveTab("tasks");
    scrollToTop();
  };

  const kpiTabs: Array<{ key: CaseListFilter; label: string; hint: string; value: number; tone: string }> = [
    { key: "assigned", label: "Assigned", hint: "New & in progress", value: kpiCounts.assigned, tone: "text-[#0B69B7]" },
    { key: "pending", label: "Pending", hint: "Waiting / blocked", value: kpiCounts.pending, tone: "text-[#9C4F17]" },
    { key: "completed", label: "Completed", hint: "Finished tasks · SLA timer", value: kpiCounts.completed, tone: "text-[#006F57]" },
  ];

  return createPortal(
    <div className="fixed inset-0 z-[200] flex items-center justify-center p-3 sm:p-6 font-body">
      <button
        type="button"
        aria-label="Close panel"
        className="absolute inset-0 bg-[#102A43]/50"
        onClick={handleClose}
      />
      <div className="relative z-10 flex h-[min(92dvh,920px)] w-full max-w-6xl flex-col overflow-hidden rounded-[16px] border border-[#D9E1EA] bg-white shadow-[0_24px_64px_rgba(15,42,67,0.28)]">
        <div className="shrink-0 border-b border-[#E5EAF0] px-4 py-3 sm:px-5">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0 flex-1">
              <p className="text-[11px] font-semibold uppercase tracking-wide text-[#627D98]">Staff cases</p>
              <div className="mt-1.5 flex flex-wrap items-center gap-2">
                <StaffHoverSelect
                  options={dropdownStaff}
                  value={staff.id}
                  disabled={!onSelectStaff || dropdownStaff.length < 2}
                  onChange={(staffId) => onSelectStaff?.(staffId)}
                  className="min-w-[220px] max-w-full sm:w-72"
                />
                <span
                  className={`inline-flex rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase ${loadStatusStyles(staff.loadStatus)}`}
                >
                  {staff.loadStatus}
                </span>
              </div>
            </div>
            <button
              type="button"
              onClick={handleClose}
              className="rounded-[8px] border border-[#D9E1EA] p-1.5 text-[#486581] hover:bg-[#F8FAFC]"
              aria-label="Close"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          <div className="mt-3 grid grid-cols-3 gap-2">
            {kpiTabs.map((kpi) => {
              const active = listFilter === kpi.key;
              return (
                <button
                  key={kpi.key}
                  type="button"
                  onClick={() => handleListFilter(kpi.key)}
                  className={`rounded-[10px] border px-3 py-2 text-left transition-colors ${
                    active
                      ? "border-[#009877] bg-[#009877]/10 ring-1 ring-[#009877]/25"
                      : "border-[#D9E1EA] bg-[#F8FAFC] hover:border-[#33A1FD]/40"
                  }`}
                >
                  <p className="text-[10px] font-semibold uppercase tracking-wide text-[#627D98]">{kpi.label}</p>
                  <p className={`text-lg font-semibold leading-tight ${kpi.tone}`}>{kpi.value}</p>
                  <p className="text-[10px] text-[#829AB1]">{kpi.hint}</p>
                </button>
              );
            })}
          </div>

          {staff.slaBreach > 0 ? (
            <p className="mt-2 text-xs font-medium text-[#B42318]">
              {staff.slaBreach} overdue open task(s)
            </p>
          ) : null}

          <div className="mt-3 flex border-b border-[#E5EAF0]">
            <button
              type="button"
              onClick={() => setActiveTab("tasks")}
              className={`px-4 py-2 text-sm font-semibold border-b-2 -mb-px ${
                activeTab === "tasks"
                  ? "border-[#009877] text-[#006F57]"
                  : "border-transparent text-[#627D98]"
              }`}
            >
              Cases ({filteredListTasks.length})
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("notes")}
              className={`px-4 py-2 text-sm font-semibold border-b-2 -mb-px ${
                activeTab === "notes"
                  ? "border-[#009877] text-[#006F57]"
                  : "border-transparent text-[#627D98]"
              }`}
            >
              Notes ({internalNotes.length})
            </button>
          </div>
        </div>

        <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
          <div
            ref={scrollRef}
            className="min-h-0 flex-1 overflow-y-auto overflow-x-auto overscroll-contain px-4 py-4 sm:px-5 [scrollbar-gutter:stable]"
          >
            {activeTab === "notes" ? (
              internalNotes.length === 0 ? (
                <p className="text-sm text-[#627D98]">No internal notes for this staff member.</p>
              ) : (
                <div className="space-y-2">
                  {internalNotes.map((note) => (
                    <div key={note.id} className="rounded-lg border border-[#D9E1EA] bg-[#F8FAFC] px-3 py-2">
                      <p className="text-xs font-semibold text-[#102A43]">{note.application_reference}</p>
                      <p className="text-[11px] text-[#627D98] mt-0.5">
                        {note.sender_name} · {note.created_at ? formatDateTime(note.created_at) : ""}
                      </p>
                      <p className="text-sm text-[#334E68] mt-1 whitespace-pre-wrap">{note.message_text}</p>
                    </div>
                  ))}
                </div>
              )
            ) : filteredListTasks.length === 0 ? (
              <p className="text-sm text-[#627D98]">
                No completed cases for {staff.name}.
              </p>
            ) : listFilter === "completed" ? (
              <CompletedSlaTable
                tasks={filteredListTasks}
                selectedTaskId={selectedTaskId}
                onSelect={handleSelectTask}
              />
            ) : (
              <div className="space-y-2">
                <p className="text-xs text-[#627D98]">
                  {listFilter === "assigned"
                    ? "Assigned = new and in-progress work. Pending is waiting/blocked only."
                    : listFilter === "pending"
                      ? "Pending = waiting or blocked. These are not counted as assigned open work."
                      : "Finished tasks with SLA timers."}
                </p>
                {filteredListTasks.map((task) => (
                  <TaskListRow
                    key={task.id}
                    task={task}
                    selected={selectedTaskId === task.id}
                    onClick={() => handleSelectTask(task.id)}
                  />
                ))}
              </div>
            )}
          </div>

          <aside className="hidden min-h-0 w-full max-w-full shrink-0 overflow-y-auto border-t border-[#E5EAF0] bg-[#F8FAFC] lg:block lg:w-[360px] lg:border-l lg:border-t-0">
            {selectedTask ? (
              <div className="p-4">
                <TaskDetailView task={selectedTask} staffName={staff.name} />
              </div>
            ) : (
              <p className="p-5 text-sm text-[#627D98]">Select a case to see details here.</p>
            )}
          </aside>
        </div>

        {selectedTask ? (
          <div className="max-h-[45%] overflow-y-auto border-t border-[#E5EAF0] bg-[#F8FAFC] p-4 lg:hidden">
            <TaskDetailView task={selectedTask} staffName={staff.name} />
          </div>
        ) : null}
      </div>
    </div>,
    document.body,
  );
}

function CompletedSlaTable({
  tasks,
  selectedTaskId,
  onSelect,
}: {
  tasks: AdminTaskItem[];
  selectedTaskId: number | null;
  onSelect: (id: number) => void;
}) {
  return (
    <div className="overflow-x-auto rounded-[10px] border border-[#D9E1EA]">
      <table className="min-w-full text-sm">
        <thead className="bg-[#F5F7FA] text-[#486581]">
          <tr>
            <th className="px-3 py-2 text-left text-xs font-semibold">Case</th>
            <th className="px-3 py-2 text-left text-xs font-semibold">Task</th>
            <th className="px-3 py-2 text-left text-xs font-semibold">Completed</th>
            <th className="px-3 py-2 text-left text-xs font-semibold">Turnaround</th>
            <th className="px-3 py-2 text-left text-xs font-semibold">Deadline</th>
            <th className="px-3 py-2 text-left text-xs font-semibold">SLA</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-[#E5EAF0]">
          {tasks.map((task) => {
            const sla = slaForTask(task);
            const selected = selectedTaskId === task.id;
            return (
              <tr
                key={task.id}
                className={`cursor-pointer ${selected ? "bg-[#EFF7FF]" : "hover:bg-[#F8FCFF]"}`}
                onClick={() => onSelect(task.id)}
              >
                <td className="px-3 py-2">
                  <p className="font-semibold text-[#102A43]">{task.application_reference || `Task #${task.id}`}</p>
                  <p className="text-[11px] text-[#627D98]">{task.customer_name || "—"}</p>
                </td>
                <td className="px-3 py-2 text-xs text-[#334E68]">
                  <span className="inline-flex items-center gap-1.5">
                    {taskIsExpress(task) ? <ExpressBadge compact /> : null}
                    {formatTaskName(task)}
                  </span>
                </td>
                <td className="px-3 py-2 text-xs text-[#334E68]">{formatDateTime(task.completed_at || task.updated_at)}</td>
                <td className="px-3 py-2 text-xs font-semibold text-[#102A43]">{sla.elapsedLabel}</td>
                <td className="px-3 py-2 text-xs text-[#334E68]">{sla.deadlineLabel}</td>
                <td className="px-3 py-2">
                  <span
                    className={`inline-flex rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase ${
                      sla.met === true
                        ? "border-[#6EE7B7] bg-[#D1FAE5] text-[#065F46]"
                        : sla.breached
                          ? "border-[#FECACA] bg-[#FEF2F2] text-[#B42318]"
                          : "border-[#D9E1EA] bg-white text-[#486581]"
                    }`}
                  >
                    {sla.met === true ? "Met" : sla.breached ? "Breached" : sla.remainingLabel}
                  </span>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function TaskListRow({
  task,
  selected,
  onClick,
}: {
  task: AdminTaskItem;
  selected?: boolean;
  onClick: () => void;
}) {
  const sla = slaForTask(task);
  return (
    <button
      type="button"
      onClick={onClick}
      className={`w-full text-left rounded-[10px] border px-3 py-2.5 transition-colors ${
        selected
          ? "border-[#009877] bg-[#009877]/8 ring-1 ring-[#009877]/20"
          : taskIsExpress(task)
            ? "border-[#C2410C]/40 bg-[#FFF7ED] hover:border-[#C2410C]/70"
            : "border-[#D9E1EA] bg-white hover:border-[#33A1FD]/50 hover:bg-[#F8FAFC]"
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-[#102A43] truncate inline-flex items-center gap-1.5">
            {taskIsExpress(task) ? <ExpressBadge compact /> : null}
            {formatTaskName(task)}
          </p>
          <p className="text-xs text-[#0B69B7] font-medium truncate mt-0.5">
            {task.application_reference || `Task #${task.id}`}
          </p>
          <p className="text-xs text-[#627D98] truncate mt-0.5">{task.customer_name || "—"}</p>
        </div>
        <span
          className={`uppercase text-[10px] rounded-full border px-2 py-0.5 font-semibold shrink-0 ${taskStatusBadgeClass(getTaskEffectiveStatus(task))}`}
        >
          {formatTaskStatusLabel(getTaskEffectiveStatus(task))}
        </span>
      </div>
      <p className="text-[11px] text-[#627D98] mt-1.5">
        Deadline: {formatDateOnly(task.deadline)}
        {task.deadline ? ` · ${sla.remainingLabel}` : ""}
      </p>
    </button>
  );
}

function TaskDetailView({ task, staffName }: { task: AdminTaskItem; staffName: string }) {
  const parsedDescription = parseTaskDescription(task.description);
  const sla = slaForTask(task);
  const showAssignmentNote =
    Boolean(parsedDescription.assignmentNote) &&
    isTaskPending(task) &&
    !task.assigned_staff;

  return (
    <div className="space-y-5 pb-4">
      <div>
        <p className="text-xs font-semibold uppercase tracking-wide text-[#627D98]">Case detail</p>
        <p className="mt-1 text-base font-heading font-semibold text-[#102A43]">{formatTaskName(task)}</p>
        <p className="text-sm text-[#0B69B7]">{task.application_reference || `Task #${task.id}`}</p>
      </div>
      <div className="flex items-center justify-between gap-2 pt-1">
        <span
          className={`uppercase text-[11px] rounded-full border px-2.5 py-1 font-semibold ${taskStatusBadgeClass(getTaskEffectiveStatus(task))}`}
        >
          {formatTaskStatusLabel(getTaskEffectiveStatus(task))}
        </span>
        <span className="text-xs text-[#9C4F17] uppercase font-semibold">{task.priority} priority</span>
      </div>

      <dl className="space-y-3 text-sm">
        <div>
          <dt className="text-xs text-[#627D98]">Customer</dt>
          <dd className="text-[#102A43]">{task.customer_name || "—"}</dd>
        </div>
        <div>
          <dt className="text-xs text-[#627D98]">Assigned to</dt>
          <dd className="text-[#102A43]">{staffName}</dd>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <dt className="text-xs text-[#627D98]">Created</dt>
            <dd className="text-[#102A43]">{formatDateTime(task.created_at)}</dd>
          </div>
          <div>
            <dt className="text-xs text-[#627D98]">Deadline</dt>
            <dd className="text-[#102A43]">{formatDateTime(task.deadline)}</dd>
          </div>
          {task.completed_at ? (
            <div>
              <dt className="text-xs text-[#627D98]">Completed</dt>
              <dd className="text-[#006F57]">{formatDateTime(task.completed_at)}</dd>
            </div>
          ) : null}
          <div>
            <dt className="text-xs text-[#627D98]">SLA timer</dt>
            <dd className={`font-semibold ${sla.breached ? "text-[#B42318]" : "text-[#102A43]"}`}>
              {isCompleted(task) ? sla.elapsedLabel : sla.remainingLabel}
              {sla.met === true ? " · met" : sla.breached ? " · breached" : ""}
            </dd>
          </div>
        </div>
      </dl>

      {parsedDescription.summary ? (
        <div className="rounded-[10px] border border-[#D9E1EA] bg-white p-3 space-y-2">
          <p className="text-xs font-semibold text-[#627D98] uppercase">Task details</p>
          {parsedDescription.sentences.length > 1 ? (
            <ul className="text-sm text-[#334E68] leading-relaxed list-disc pl-4 space-y-1.5">
              {parsedDescription.sentences.map((sentence) => (
                <li key={sentence}>{sentence}</li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-[#334E68] leading-relaxed">{parsedDescription.summary}</p>
          )}
          {showAssignmentNote ? (
            <p className="text-xs text-[#627D98] border-t border-[#E5EAF0] pt-2">
              {parsedDescription.assignmentNote}
            </p>
          ) : null}
        </div>
      ) : null}

      <div className="rounded-[10px] border border-[#E5EAF0] bg-white p-3">
        <p className="text-xs font-semibold text-[#627D98] uppercase">What {staffName} did</p>
        <p className="text-sm text-[#334E68] mt-1">{staffActivitySummary(task)}</p>
        {task.completion_notes?.trim() ? (
          <p className="text-sm text-[#486581] mt-2 whitespace-pre-wrap border-t border-[#E5EAF0] pt-2">
            {task.completion_notes.trim()}
          </p>
        ) : (
          <p className="text-xs text-[#627D98] mt-2 italic">No completion notes recorded yet.</p>
        )}
      </div>
    </div>
  );
}
