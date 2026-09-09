import type { AdminApplication } from "./admin-auth";
import { isApplicationFullyPaid, stageAfterPayment, type KanbanStage } from "./kanban";

export type StaffStageFlowContext = {
  details: AdminApplication | null;
  effectiveStage: KanbanStage;
  hasDocuments: boolean;
};

export type StaffStageFlowConfig = {
  workStage: KanbanStage;
  completedStage: KanbanStage;
  completedLabel: string;
  restingLabel: string;
  nextLabel: (ctx: StaffStageFlowContext) => string;
  resolveNextStage: (ctx: StaffStageFlowContext) => KanbanStage | null;
  /** Uses a dedicated kanban column (e.g. ASSESSMENT_COMPLETED). */
  hasDistinctCompletedColumn: boolean;
};

export const STAFF_STAGE_FLOW: Partial<Record<KanbanStage, StaffStageFlowConfig>> = {
  ASSESSMENT_PENDING: {
    workStage: "ASSESSMENT_PENDING",
    completedStage: "ASSESSMENT_COMPLETED",
    completedLabel: "Complete Assessment",
    restingLabel: "Assessment complete",
    hasDistinctCompletedColumn: false,
    nextLabel: (ctx) =>
      isApplicationFullyPaid(ctx.details || {})
        ? "Move to Form Filling"
        : "Move to Payment Pending",
    resolveNextStage: (ctx) => {
      if (String(ctx.details?.audit_result || "").toLowerCase() !== "green") return null;
      return isApplicationFullyPaid(ctx.details || {})
        ? (stageAfterPayment(ctx.details?.stage, ctx.hasDocuments) || "FORM_FILLING")
        : "PAYMENT_PENDING";
    },
  },
  FORM_FILLING: {
    workStage: "FORM_FILLING",
    completedStage: "FORM_FILLING",
    completedLabel: "Mark Form Filling Complete",
    restingLabel: "Form filling complete",
    hasDistinctCompletedColumn: false,
    nextLabel: () => "Move to Review Pending",
    resolveNextStage: () => "REVIEW_PENDING",
  },
  REVIEW_PENDING: {
    workStage: "REVIEW_PENDING",
    completedStage: "REVIEW_PENDING",
    completedLabel: "Mark Review Complete",
    restingLabel: "Review complete",
    hasDistinctCompletedColumn: false,
    nextLabel: () => "Move to Ready for Submission",
    resolveNextStage: () => "READY_FOR_SUBMISSION",
  },
  READY_FOR_SUBMISSION: {
    workStage: "READY_FOR_SUBMISSION",
    completedStage: "READY_FOR_SUBMISSION",
    completedLabel: "Mark submission step done",
    restingLabel: "Ready for submission",
    hasDistinctCompletedColumn: false,
    nextLabel: () => "Move to Submitted",
    resolveNextStage: () => "SUBMITTED",
  },
  SUBMITTED: {
    workStage: "SUBMITTED",
    completedStage: "SUBMITTED",
    completedLabel: "Mark decision recorded",
    restingLabel: "Submission recorded",
    hasDistinctCompletedColumn: false,
    nextLabel: () => "Move to Delivered",
    resolveNextStage: () => "DELIVERED",
  },
};

const STAFF_WORK_NAMES: Partial<Record<KanbanStage, string>> = {
  NEW_LEAD: "New lead",
  ASSESSMENT_PENDING: "Document assessment",
  ASSESSMENT_COMPLETED: "Assessment",
  DOCUMENTS_REQUIRED: "Documents required",
  PAYMENT_PENDING: "Payment follow-up",
  DOCUMENT_UPLOAD_PENDING: "Customer document upload",
  FORM_FILLING: "Form filling",
  REVIEW_PENDING: "Application review",
  READY_FOR_SUBMISSION: "Submission",
  SUBMITTED: "Decision follow-up",
  DELIVERED: "Delivered",
};

const STAFF_STAGE_COMPLETED = "staff_stage_completed";
const STAFF_STAGE_ADVANCED = "staff_stage_advanced";

export function getLatestStaffStageCompleted(details: AdminApplication | null): KanbanStage | null {
  const logs = details?.audit_logs || [];
  for (let i = logs.length - 1; i >= 0; i--) {
    const log = logs[i];
    if (log.action === STAFF_STAGE_COMPLETED && log.metadata?.stage) {
      return String(log.metadata.stage).toUpperCase() as KanbanStage;
    }
  }
  return null;
}

function isWorkStageResting(details: AdminApplication | null, workStage: KanbanStage): boolean {
  const logs = details?.audit_logs || [];
  for (let i = logs.length - 1; i >= 0; i--) {
    const log = logs[i];
    if (
      (log.action === STAFF_STAGE_ADVANCED || log.action === "staff_stage_auto_advanced")
      && String(log.metadata?.from_stage || "").toUpperCase() === workStage
    ) {
      return false;
    }
    if (
      log.action === STAFF_STAGE_COMPLETED
      && String(log.metadata?.stage || "").toUpperCase() === workStage
    ) {
      return true;
    }
  }
  return false;
}

export function getStaffStageFlow(
  effectiveStage: KanbanStage,
  details: AdminApplication | null,
): StaffStageFlowConfig | null {
  if (effectiveStage === "ASSESSMENT_COMPLETED") {
    return STAFF_STAGE_FLOW.ASSESSMENT_PENDING ?? null;
  }
  return STAFF_STAGE_FLOW[effectiveStage] ?? null;
}

export function isStaffStageResting(
  details: AdminApplication | null,
  effectiveStage: KanbanStage,
): boolean {
  const flow = getStaffStageFlow(effectiveStage, details);
  if (!flow) return false;

  const kanban = String(details?.kanban_stage || "").trim().toUpperCase();
  if (flow.hasDistinctCompletedColumn) {
    return kanban === flow.completedStage || effectiveStage === flow.completedStage;
  }

  return isWorkStageResting(details, flow.workStage);
}

export function getStaffStageTaskLabel(
  details: AdminApplication | null,
  effectiveStage: KanbanStage,
  activeTaskLabel: string,
): string {
  if (isStaffStageResting(details, effectiveStage)) {
    const flow = getStaffStageFlow(effectiveStage, details);
    return flow?.restingLabel || "Stage complete";
  }
  return activeTaskLabel;
}

export type StaffStageMoveOption = {
  id: string;
  label: string;
  stage: KanbanStage;
  markCompleted: boolean;
};

export function getStaffStageMoveOptions(
  details: AdminApplication | null,
  effectiveStage: KanbanStage,
): StaffStageMoveOption[] {
  if (isStaffStageResting(details, effectiveStage)) return [];
  if (!canShowStaffStageComplete(details, effectiveStage)) return [];

  const flow = getStaffStageFlow(effectiveStage, details);
  if (!flow) return [];

  return [
    {
      id: flow.completedStage,
      label: flow.completedLabel,
      stage: flow.completedStage,
      markCompleted: !flow.hasDistinctCompletedColumn,
    },
  ];
}

export function canShowStaffStageComplete(
  details: AdminApplication | null,
  effectiveStage: KanbanStage,
): boolean {
  const flow = getStaffStageFlow(effectiveStage, details);
  if (!flow || isStaffStageResting(details, effectiveStage)) return false;

  if (effectiveStage === "ASSESSMENT_PENDING") {
    return String(details?.audit_result || "").toLowerCase() === "green";
  }

  return STAFF_STAGE_FLOW[effectiveStage] != null;
}

/** One staff-facing status string — use in slide-over, My Cases, and Workload. */
export function getStaffCaseStatusLabel(options: {
  effectiveStage: KanbanStage | string;
  details?: AdminApplication | null;
  stepComplete?: boolean;
}): string {
  const stage = String(options.effectiveStage || "")
    .trim()
    .toUpperCase()
    .replace(/\s+/g, "_") as KanbanStage;

  if (stage === "DELIVERED") return "Delivered — case closed";

  const resting =
    options.stepComplete ??
    (options.details ? isStaffStageResting(options.details, stage) : false);

  const workName =
    STAFF_WORK_NAMES[stage] ||
    stage.replace(/_/g, " ").replace(/\b\w/g, (char) => char.toUpperCase());

  if (resting) return `${workName} — done`;
  return `${workName} — needs your work`;
}

export function getStaffCaseStatusFromTask(task: {
  application_kanban_stage?: string | null;
  application_step_complete?: boolean;
  task_label?: string | null;
  description?: string | null;
  status?: string | null;
  effective_status?: string | null;
}): string {
  const stage = String(task.application_kanban_stage || "")
    .trim()
    .toUpperCase()
    .replace(/\s+/g, "_");
  const label = String(task.task_label || "").trim().toLowerCase();
  const description = String(task.description || "").toLowerCase();
  const status = String(task.effective_status || task.status || "")
    .trim()
    .toLowerCase();
  const stillOpen = status === "new" || status === "in_progress" || status === "blocked";

  if (
    stillOpen &&
    (stage === "PAYMENT_PENDING" ||
      label.includes("payment pending") ||
      description.includes("[auto_task:assessment-await-payment:"))
  ) {
    return "Payment pending — waiting";
  }
  if (
    stillOpen &&
    (stage === "DOCUMENT_UPLOAD_PENDING" ||
      label.includes("document upload pending") ||
      description.includes("[auto_task:payment-await-docs:"))
  ) {
    return "Document upload — waiting";
  }

  return getStaffCaseStatusLabel({
    effectiveStage: stage || "IN_PROGRESS",
    stepComplete: Boolean(task.application_step_complete),
  });
}
