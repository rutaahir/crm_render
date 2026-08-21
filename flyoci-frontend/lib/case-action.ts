/** Customer/staff-facing labels for what must happen next — never a bare count. */

type ActionHint = {
  application_status?: string | null;
  current_stage?: string | null;
  kanban_stage?: string | null;
  quote_status?: string | null;
  pending_misc_charge_count?: number | null;
  document_count?: number | null;
  payment_confirmed?: boolean | null;
  full_payment_status?: string | null;
  audit_fee_paid?: boolean | null;
  audit_payment_status?: string | null;
};

function statusKeys(app: ActionHint) {
  return {
    status: String(app.application_status || "").toLowerCase(),
    stage: String(app.current_stage || "").toLowerCase(),
    kanban: String(app.kanban_stage || "")
      .trim()
      .toUpperCase()
      .replace(/\s+/g, "_"),
    quote: String(app.quote_status || "").toUpperCase(),
  };
}

function hasUploadedDocuments(app: ActionHint): boolean {
  return Number(app.document_count ?? 0) > 0;
}

function isServiceOrAssessmentPaid(app: ActionHint): boolean {
  const { status, stage } = statusKeys(app);
  return (
    Boolean(app.payment_confirmed) ||
    String(app.full_payment_status || "").toLowerCase() === "paid" ||
    status === "paid" ||
    Boolean(app.audit_fee_paid) ||
    String(app.audit_payment_status || "").toLowerCase() === "paid" ||
    status === "audit_pending" ||
    stage === "audit_pending" ||
    stage === "paid"
  );
}

/** Paid (assessment or full fee), but the customer still has to upload documents. */
export function isPaidAwaitingDocuments(app: ActionHint): boolean {
  const { status, stage, kanban } = statusKeys(app);
  if (
    ["submitted", "completed", "delivered", "dispatched", "approved", "rejected"].includes(status) ||
    ["submitted", "decision_received", "closed"].includes(stage) ||
    ["SUBMITTED", "DELIVERED"].includes(kanban)
  ) {
    return false;
  }
  if (status === "correction_requested" || stage === "correction_requested" || kanban === "DOCUMENTS_REQUIRED") {
    return false;
  }
  if (hasUploadedDocuments(app)) return false;
  if (kanban === "DOCUMENT_UPLOAD_PENDING") return true;
  if (!isServiceOrAssessmentPaid(app)) return false;
  return true;
}

export function customerActionNeeded(app: ActionHint): string | null {
  if (Number(app.pending_misc_charge_count || 0) > 0) return "Pay extra charge";
  const { status, stage, quote } = statusKeys(app);
  if (status === "correction_requested" || stage === "correction_requested") {
    return "Re-upload corrected documents";
  }
  if (isPaidAwaitingDocuments(app)) return "Document Upload Pending";
  if (status === "reuploaded_pending_review") return "Wait — staff is reviewing your reupload";
  if (status === "quoted" || quote === "QUOTED") return "Pay quoted fee";
  if (status.includes("payment") || stage.includes("payment")) return "Complete payment";
  if (status.includes("upload") && !status.includes("reupload")) return "Upload required documents";
  if (status.includes("reject")) return "Application rejected — contact FlyOCI";
  return null;
}

export function staffActionNeeded(app: ActionHint): string | null {
  if (Number(app.pending_misc_charge_count || 0) > 0) return "Chase extra-charge payment";
  const { status, stage, quote } = statusKeys(app);
  if (status === "correction_requested" || stage === "correction_requested") {
    return "Waiting on customer document re-upload";
  }
  if (isPaidAwaitingDocuments(app)) return "Waiting on document upload";
  if (status === "reuploaded_pending_review") return "Review customer reupload";
  if (status === "quoted" || quote === "QUOTED") return "Waiting on quoted payment";
  if (status.includes("payment") || stage.includes("payment")) return "Collect payment";
  if (status.includes("upload") && !status.includes("reupload")) return "Waiting on document upload";
  if (status.includes("reject")) return "Handle rejected application";
  return null;
}
