"use client";

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  getAdminDashboardOverview,
  getAdminInternalMessagesFeed,
  listAdminTasks,
  staffIdsMatch,
  type AdminDashboardOverview,
  type AdminStaffInternalMessage,
  type AdminTaskItem,
} from "@/lib/admin-auth";
import { motion } from "framer-motion";
import { Briefcase, ChevronDown, RefreshCw, UserCog, Users } from "lucide-react";
import toast from "react-hot-toast";
import { useSetAdminPageChrome } from "@/components/console/AdminPageChromeContext";
import AdminStaffPage from "@/app/admin/staff/page";
import { WorkloadView } from "@/components/console/workload/WorkloadView";
import {
  StaffHoverSelect,
  StaffWorkloadSlideOver,
  type StaffWorkloadSummary,
} from "@/components/console/workload/StaffWorkloadSlideOver";

type TeamKpiFilter = "all" | "assigned" | "completed";
type TeamTab = "overview" | "workload" | "staff";

const filterFieldClass =
  "mt-1 w-full rounded-[8px] border border-[#D9E1EA] bg-white px-2.5 py-1.5 text-sm text-[#102A43]";

const TEAM_TABS: Array<{ id: TeamTab; label: string; icon: typeof Users }> = [
  { id: "overview", label: "Overview", icon: Users },
  { id: "workload", label: "Workload", icon: UserCog },
  { id: "staff", label: "Staff accounts", icon: Briefcase },
];

export default function TeamPage() {
  const [dashboardData, setDashboardData] = useState<AdminDashboardOverview | null>(null);
  const [taskItems, setTaskItems] = useState<AdminTaskItem[]>([]);
  const [staffDetailTasks, setStaffDetailTasks] = useState<AdminTaskItem[]>([]);
  const [internalMessages, setInternalMessages] = useState<AdminStaffInternalMessage[]>([]);
  const [selectedStaff, setSelectedStaff] = useState<StaffWorkloadSummary | null>(null);
  const [kpiFilter, setKpiFilter] = useState<TeamKpiFilter>("all");
  const [teamTab, setTeamTab] = useState<TeamTab>("overview");

  const loadDashboard = useCallback(async () => {
    try {
      const [payload, tasks, notes] = await Promise.all([
        getAdminDashboardOverview(),
        listAdminTasks({ limit: 500 }).catch(() => [] as AdminTaskItem[]),
        getAdminInternalMessagesFeed(80).catch(() => [] as AdminStaffInternalMessage[]),
      ]);
      setDashboardData(payload);
      setTaskItems(tasks);
      setInternalMessages(notes);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to load team data.");
    }
  }, []);

  useEffect(() => {
    if (teamTab !== "overview") return;
    void loadDashboard();
  }, [teamTab, loadDashboard]);

  const staffMembers = dashboardData?.staff_members ?? [];

  const mergedRows = useMemo(() => {
    const badgeForEfficiency = (score: number | null) => {
      if (score == null) return "—";
      if (score >= 90) return "Excellent";
      if (score >= 75) return "Good";
      return "Needs Improvement";
    };

    return staffMembers
      .filter((member) => String(member.role || member.role_key || "").toLowerCase() !== "admin")
      .map((member) => {
        const assigned = Number(member.assigned) || 0;
        const completed = Number(member.completed) || 0;
        const efficiency =
          assigned > 0 ? Math.round(Math.min(100, (completed / assigned) * 100) * 10) / 10 : null;
        return {
          id: member.id,
          name: member.name,
          role: member.role,
          assigned,
          completed,
          pending: member.pending,
          loadStatus: member.loadStatus,
          slaBreach: member.slaBreach,
          accuracy: efficiency,
          badge: badgeForEfficiency(efficiency),
        };
      });
  }, [staffMembers]);

  const totalAssigned = useMemo(() => mergedRows.reduce((sum, member) => sum + member.assigned, 0), [mergedRows]);
  const totalCompleted = useMemo(() => mergedRows.reduce((sum, member) => sum + member.completed, 0), [mergedRows]);

  const filteredRows = useMemo(() => {
    if (kpiFilter === "assigned") return mergedRows.filter((row) => row.assigned > 0);
    if (kpiFilter === "completed") return mergedRows.filter((row) => row.completed > 0);
    return mergedRows;
  }, [kpiFilter, mergedRows]);

  const kpiCards: Array<{ key: TeamKpiFilter; label: string; value: number }> = [
    { key: "all", label: "Total staff", value: mergedRows.length },
    { key: "assigned", label: "Assigned tasks", value: totalAssigned },
    { key: "completed", label: "Completed tasks", value: totalCompleted },
  ];

  const selectedStaffTasks = useMemo(() => {
    if (!selectedStaff) return [];
    const source = staffDetailTasks.length > 0 ? staffDetailTasks : taskItems;
    return source
      .filter((task) => staffIdsMatch(task.assigned_staff, selectedStaff.id))
      .sort((a, b) => {
        const aTime = new Date(a.updated_at || a.created_at || 0).getTime();
        const bTime = new Date(b.updated_at || b.created_at || 0).getTime();
        return bTime - aTime;
      });
  }, [selectedStaff, staffDetailTasks, taskItems]);

  const selectedStaffNotes = useMemo(() => {
    if (!selectedStaff) return [];
    return internalMessages.filter(
      (note) =>
        note.recipient_id === selectedStaff.id ||
        String(note.recipient_name || "").toLowerCase() === selectedStaff.name.toLowerCase(),
    );
  }, [internalMessages, selectedStaff]);

  const openStaffSummary = (row: (typeof mergedRows)[number]) => {
    setSelectedStaff({
      id: row.id,
      name: row.name,
      role: String(row.role),
      assigned: row.assigned,
      pending: row.pending,
      completed: row.completed,
      loadStatus: row.loadStatus,
      slaBreach: row.slaBreach,
    });
  };

  const handleSelectStaffId = (staffId: number) => {
    const row = mergedRows.find((member) => member.id === staffId);
    if (row) openStaffSummary(row);
  };

  useEffect(() => {
    if (!selectedStaff) {
      setStaffDetailTasks([]);
      return;
    }
    let cancelled = false;
    void listAdminTasks({ assignedStaffId: selectedStaff.id, limit: 500, view: "full" })
      .then((rows) => {
        if (!cancelled) setStaffDetailTasks(rows);
      })
      .catch(() => {
        if (!cancelled) setStaffDetailTasks([]);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedStaff?.id]);

  useSetAdminPageChrome(
    {
      title: "Team overview",
      subtitle: "Load & accuracy snapshot",
      icon: Users,
      meta: dashboardData ? `${mergedRows.length} staff` : "Loading…",
      activeFilterCount: kpiFilter !== "all" ? 1 : 0,
      onClearFilters: () => setKpiFilter("all"),
      syncKey: `${dashboardData ? "loaded" : "loading"}|${kpiFilter}|${selectedStaff?.id ?? "none"}|${mergedRows.length}`,
      actions: (
        <button
          type="button"
          onClick={() => void loadDashboard()}
          className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#D9E1EA] bg-white px-2.5 py-1.5 text-sm font-semibold text-[#102A43] hover:bg-[#F5F7FA]"
        >
          <RefreshCw className="h-4 w-4" />
          Refresh
        </button>
      ),
      filtersContent: (
        <label className="block text-sm">
          <span className="text-xs font-semibold text-[#486581]">Staff</span>
          <select
            value={kpiFilter}
            onChange={(e) => setKpiFilter(e.target.value as TeamKpiFilter)}
            className={filterFieldClass}
          >
            <option value="all">All staff</option>
            <option value="assigned">With assigned tasks</option>
            <option value="completed">With completed tasks</option>
          </select>
        </label>
      ),
    },
    { enabled: teamTab === "overview" },
  );

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35, ease: "easeOut" }}
      className="space-y-3 font-body max-w-[1500px] mx-auto"
    >
      <div className="inline-flex flex-wrap rounded-[10px] border border-[#D9E1EA] bg-white p-1 gap-0.5">
        {TEAM_TABS.map((tab) => {
          const Icon = tab.icon;
          const active = teamTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setTeamTab(tab.id)}
              className={`inline-flex items-center gap-1.5 rounded-[8px] px-3.5 py-1.5 text-xs font-semibold transition ${
                active ? "bg-[#009877] text-white shadow-sm" : "text-[#486581] hover:bg-[#F5F7FA]"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {tab.label}
            </button>
          );
        })}
      </div>

      {teamTab === "workload" ? (
        <Suspense
          fallback={
            <div className="rounded-[12px] border border-[#D9E1EA] bg-white p-8 text-center text-sm text-[#627D98]">
              Loading workload…
            </div>
          }
        >
          <WorkloadView embedded ownChrome />
        </Suspense>
      ) : teamTab === "staff" ? (
        <AdminStaffPage />
      ) : (
        <>
          <StaffWorkloadSlideOver
            isOpen={Boolean(selectedStaff)}
            onClose={() => setSelectedStaff(null)}
            staff={selectedStaff}
            tasks={selectedStaffTasks}
            allTasks={selectedStaffTasks}
            internalNotes={selectedStaffNotes}
            staffOptions={mergedRows.map((row) => ({ id: row.id, name: row.name, role: String(row.role) }))}
            onSelectStaff={handleSelectStaffId}
          />

          <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
            <p className="text-xs text-[#627D98]">
              Efficiency % = completed ÷ assigned. Choose a staff member to open their cases.
            </p>
            <div className="block text-sm sm:w-72">
              <span className="text-xs font-semibold text-[#486581]">View staff cases</span>
              <StaffHoverSelect
                options={mergedRows.map((row) => ({ id: row.id, name: row.name, role: String(row.role) }))}
                value={selectedStaff?.id ?? null}
                placeholder="Choose staff…"
                onChange={handleSelectStaffId}
                className="mt-1"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
            {kpiCards.map((card) => {
              const selected = kpiFilter === card.key;
              return (
                <button
                  key={card.key}
                  type="button"
                  onClick={() => setKpiFilter(card.key)}
                  aria-pressed={selected}
                  className={`bg-white border-[0.5px] rounded-[10px] px-3 py-2.5 text-left transition ${
                    selected
                      ? "border-[#009877] ring-1 ring-[#009877]/25 bg-[#009877]/5"
                      : "border-[#D9E1EA] hover:bg-[#F8FAFC]"
                  }`}
                >
                  <p className="text-[11px] text-[#627D98]">{card.label}</p>
                  <p className="mt-0.5 text-lg font-heading font-semibold text-[#102A43]">{card.value}</p>
                </button>
              );
            })}
          </div>

          <div className="bg-white border-[0.5px] border-[#D9E1EA] rounded-[10px] overflow-hidden">
            <div className="px-3 py-2 border-b border-[#E5EAF0] flex items-center justify-between">
              <div>
                <h2 className="text-sm font-heading font-semibold text-[#102A43]">Team performance table</h2>
                <p className="text-[11px] text-[#627D98]">Hover or click a staff row to view workload & cases</p>
              </div>
              <span className="text-xs text-[#627D98]">
                {filteredRows.length} / {mergedRows.length} staff
              </span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-[#F5F7FA] text-[#486581]">
                  <tr>
                    <th className="px-3 py-2 text-left text-xs">Name</th>
                    <th className="px-3 py-2 text-left text-xs">Assigned</th>
                    <th className="px-3 py-2 text-left text-xs">Completed</th>
                    <th className="px-3 py-2 text-left text-xs">Pending</th>
                    <th className="px-3 py-2 text-left text-xs">Load</th>
                    <th className="px-3 py-2 text-left text-xs">SLA Breach</th>
                    <th className="px-3 py-2 text-left text-xs">Efficiency %</th>
                    <th className="px-3 py-2 text-left text-xs">Badge</th>
                    <th className="px-3 py-2 w-10 text-right text-xs">
                      <span className="sr-only">Open</span>
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E5EAF0] text-[#334E68]">
                  {filteredRows.length === 0 ? (
                    <tr>
                      <td colSpan={9} className="px-3 py-8 text-center text-xs text-[#627D98]">
                        No staff match this KPI filter.
                      </td>
                    </tr>
                  ) : (
                    filteredRows.map((member) => (
                      <tr
                        key={member.id}
                        className={`group cursor-pointer transition-colors hover:bg-[#F8FCFF] ${
                          selectedStaff?.id === member.id ? "bg-[#EFF7FF]" : ""
                        }`}
                        onClick={() => openStaffSummary(member)}
                        onMouseEnter={() => openStaffSummary(member)}
                      >
                        <td className="px-3 py-2 text-xs">
                          <span className="font-semibold text-[#102A43]">{member.name}</span>
                          <span className="block text-[10px] text-[#627D98]">{member.role}</span>
                        </td>
                        <td className="px-3 py-2 text-xs">{member.assigned}</td>
                        <td className="px-3 py-2 text-xs">{member.completed}</td>
                        <td className="px-3 py-2 text-xs">{member.pending}</td>
                        <td className="px-3 py-2 text-xs">{member.loadStatus}</td>
                        <td className="px-3 py-2 text-xs">{member.slaBreach}</td>
                        <td className="px-3 py-2 text-xs">
                          {member.accuracy == null ? "—" : `${Number(member.accuracy).toFixed(1)}%`}
                        </td>
                        <td className="px-3 py-2 text-xs">{member.badge}</td>
                        <td className="px-3 py-2 text-right">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              openStaffSummary(member);
                            }}
                            onMouseEnter={() => openStaffSummary(member)}
                            className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-[#D9E1EA] bg-white text-[#486581] shadow-sm transition hover:border-[#009877] hover:bg-[#F0FDF4] hover:text-[#009877] focus:outline-none focus:ring-2 focus:ring-[#009877]/20"
                            title={`View ${member.name}'s cases`}
                            aria-label={`View ${member.name}'s cases`}
                          >
                            <ChevronDown className="h-4 w-4 transition-transform group-hover:translate-y-0.5" />
                          </button>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </motion.div>
  );
}
