"use client";

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { ChevronDown, FileText, MessageSquare, MoveRight, Plus, Send, AlertTriangle, Download, X, CheckCircle2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { type PipelineCase, formatSlaTimerDate, isApplicationFullyPaid, isExpressOrUrgentPlan, isPassportRenewalService, resolvePipelinePaymentStatus, stageAfterPayment } from "@/lib/kanban";
import {
  getStaffCaseStatusLabel,
  getStaffStageFlow,
  isStaffStageResting,
} from "@/lib/staff-stage-flow";
import { useAdminAuth } from "@/context/AdminAuthContext";
import {
  adminAuthenticatedFetch,
  cancelAdminMiscCharge,
  createAdminMiscCharge,
  downloadAdminApostilleDocumentBlob,
  getAdminApplicationMessages,
  getAdminApplicationDetails,
  getAdminApplicationDocuments,
  listAdminMiscCharges,
  markPaidAdminMiscCharge,
  patchAdminApostilleCase,
  patchAdminApplication,
  reopenAdminApplication,
  sendAdminApplicationReminder,
  sendAdminCustomerMessage,
  getAdminApplicationInternalMessages,
  sendAdminApplicationInternalMessage,
  sendAdminMiscCharge,
  listStaffUsers,
  sendAdminApostilleThreadMessage,
  submitAdminAuditResult,
  staffIdsMatch,
  updateAdminApplicationStage,
  updateAdminApplicationNotes,
  type AdminApplication,
  type AdminApplicationDocument,
  type AdminAuditFindingInput,
  type AdminMiscCharge,
  type AdminStaffInternalMessage,
  type AdminStaffUser,
} from "@/lib/admin-auth";
import toast from "react-hot-toast";

const DOCUMENT_TYPE_LABELS: Record<string, string> = {
  passport: "Passport",
  proof_of_address: "Proof of Address",
  old_oci: "Old OCI Card",
  birth_certificate: "Birth Certificate",
  marriage_certificate: "Marriage Certificate",
  divorce_decree: "Divorce Decree",
  photograph: "Photograph",
  signature: "Signature",
  affidavit: "Affidavit",
  apostille: "Apostille",
  other: "Uploaded Document",
};

const KANBAN_STAGE_OPTIONS: PipelineCase["stage"][] = [
  "NEW_LEAD",
  "ASSESSMENT_PENDING",
  "ASSESSMENT_COMPLETED",
  "DOCUMENTS_REQUIRED",
  "PAYMENT_PENDING",
  "DOCUMENT_UPLOAD_PENDING",
  "FORM_FILLING",
  "REVIEW_PENDING",
  "READY_FOR_SUBMISSION",
  "SUBMITTED",
  "DELIVERED",
];

const FORM_CHECKLIST_KEYS = [
  "government_form_completed",
  "all_documents_verified",
  "applicant_details_confirmed",
  "payment_receipt_attached",
  "declaration_completed",
];

function SlideOverMetaGrid({
  items,
}: {
  items: Array<{ label: string; value: ReactNode; highlight?: boolean }>;
}) {
  return (
    <div className="grid grid-cols-2 gap-2">
      {items.map(({ label, value, highlight }) => (
        <div
          key={label}
          className={`min-w-0 rounded-md border px-2.5 py-1.5 ${
            highlight ? "border-[#C2410C]/40 bg-[#FFF7ED]" : "border-[#E5EAF0] bg-[#F8FAFC]"
          }`}
        >
          <p className="text-[10px] font-semibold text-[#9AA5B4] uppercase tracking-wide">{label}</p>
          <p
            title={typeof value === "string" ? value : undefined}
            className={`truncate text-sm font-medium ${highlight ? "text-[#C2410C] font-bold" : "text-[#102A43]"}`}
          >
            {value ?? "—"}
          </p>
        </div>
      ))}
    </div>
  );
}

function SlideOverDocumentCard({
  document,
  onView,
  onDownload,
  compact = false,
}: {
  document: AdminApplicationDocument;
  onView: () => void;
  onDownload: () => void;
  compact?: boolean;
}) {
  const title = toDocumentDisplayTitle(document) || toDocumentTypeLabel(document.document_type);
  const typeLabel = toDocumentTypeLabel(document.document_type);
  const statusLabel = (document.verification_status || "pending").replaceAll("_", " ");
  const uploaded = document.upload_date ? new Date(document.upload_date).toLocaleString() : "—";

  if (compact) {
    return (
      <div className="rounded-md border border-[#D9E1EA] bg-white px-2.5 py-2 flex items-center gap-2">
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold text-[#102A43] truncate">{title}</p>
          <p className="text-[11px] text-[#627D98] truncate capitalize">
            {typeLabel} · {statusLabel} · {uploaded}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <button
            type="button"
            onClick={onView}
            className="rounded border border-[#D9E1EA] bg-white px-2 py-1 text-[11px] font-medium text-[#334E68]"
          >
            View
          </button>
          <button
            type="button"
            onClick={onDownload}
            className="inline-flex items-center gap-1 rounded border border-[#D9E1EA] bg-white px-2 py-1 text-[11px] font-medium text-[#334E68]"
          >
            <Download className="w-3 h-3" />
            Save
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="rounded-md border border-[#D9E1EA] bg-white p-2.5 h-full flex flex-col">
      <div className="min-w-0 flex-1 space-y-1">
        <p className="text-sm font-semibold text-[#102A43] line-clamp-2">{title}</p>
        <p className="text-xs text-[#486581]">Type: {typeLabel}</p>
        <p className="text-xs text-[#486581] capitalize">Status: {statusLabel}</p>
        {document.original_filename || document.stored_filename ? (
          <p className="text-xs text-[#627D98] truncate">{document.original_filename || document.stored_filename}</p>
        ) : null}
        <p className="text-xs text-[#627D98]">{uploaded}</p>
      </div>
      <div className="mt-2 flex items-center gap-1">
        <button
          type="button"
          onClick={onView}
          className="inline-flex items-center justify-center rounded border border-[#D9E1EA] bg-white px-2 py-1 text-[11px] text-[#334E68]"
        >
          View
        </button>
        <button
          type="button"
          onClick={onDownload}
          className="inline-flex items-center justify-center gap-1 rounded border border-[#D9E1EA] bg-white px-2 py-1 text-[11px] text-[#334E68]"
        >
          <Download className="w-3 h-3" />
          Save
        </button>
      </div>
    </div>
  );
}

const toDocumentTypeLabel = (value: string) => {
  const key = (value || "").trim().toLowerCase();
  if (!key) return "Document";
  return DOCUMENT_TYPE_LABELS[key] || key.replaceAll("_", " ").replace(/\b\w/g, (char) => char.toUpperCase());
};

const isGenericDocumentName = (value?: string) => {
  const normalized = (value || "").trim().toLowerCase();
  return normalized === "other" || normalized === "supporting document" || normalized === "uploaded document";
};

const toDocumentDisplayTitle = (document: AdminApplicationDocument) => {
  if (document.document_name && !isGenericDocumentName(document.document_name)) {
    return document.document_name;
  }

  const fileName = (document.original_filename || document.stored_filename || "").trim();
  if (fileName) {
    return fileName;
  }

  return toDocumentTypeLabel(document.document_type);
};

const toUploadedFileLabel = (document: AdminApplicationDocument) => {
  const fileName = (document.original_filename || document.stored_filename || "").trim();
  if (fileName) {
    return fileName;
  }
  return toDocumentDisplayTitle(document);
};

const normalizeDocValue = (value?: string) => (value || "").trim().toLowerCase();

const toPounds = (pence?: number) => ((pence || 0) / 100).toFixed(2);

function formatChargeWhen(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function miscChargeStatusClass(status: string): string {
  const key = String(status || "").toLowerCase();
  if (key === "paid") return "border-emerald-200 bg-emerald-50 text-emerald-700";
  if (key === "sent") return "border-[#B7D7F7] bg-[#EEF4FF] text-[#0B69B7]";
  if (key === "cancelled") return "border-[#D9E1EA] bg-[#F5F7FA] text-[#627D98]";
  return "border-amber-200 bg-amber-50 text-amber-800";
}

function miscChargeStatusLabel(status: string): string {
  const key = String(status || "").toLowerCase();
  if (key === "draft") return "Draft — not emailed";
  if (key === "sent") return "Awaiting customer payment";
  if (key === "paid") return "Paid";
  if (key === "cancelled") return "Voided";
  return status;
}


const resolveApostilleAmountDue = (
  details: AdminApplication | null | undefined,
  apostilleQuotedFee: string,
) => {
  const localFee = apostilleQuotedFee.trim();
  if (localFee) {
    const parsed = Number.parseFloat(localFee);
    if (Number.isFinite(parsed)) return parsed.toFixed(2);
  }
  const quoted = details?.quoted_fee;
  if (quoted != null && String(quoted).trim()) {
    const parsed = Number.parseFloat(String(quoted));
    if (Number.isFinite(parsed)) return parsed.toFixed(2);
  }
  return toPounds(details?.amount_due_pence);
};

const toStageLabel = (stage: PipelineCase["stage"] | string) =>
  String(stage || "")
    .trim()
    .replaceAll("_", " ")
    .replace(/\b\w/g, (char) => char.toUpperCase());

const getNextActionLabel = (stage: PipelineCase["stage"]): string => {
  const map: Partial<Record<PipelineCase["stage"], string>> = {
    NEW_LEAD: "Open lead and assign service",
    ASSESSMENT_PENDING: "Review uploaded documents",
    ASSESSMENT_COMPLETED: "Assessment complete",
    DOCUMENTS_REQUIRED: "Request missing documents from customer",
    PAYMENT_PENDING: "Follow up on payment confirmation",
    DOCUMENT_UPLOAD_PENDING: "Wait for customer document upload",
    FORM_FILLING: "Complete government application form",
    REVIEW_PENDING: "Review completed form before submission",
    READY_FOR_SUBMISSION: "Submit application and enter reference number",
    SUBMITTED: "Monitor and update application result",
    DELIVERED: "Confirm delivery and close case",
  };
  return map[stage] || "No action defined";
};

const getAllowedActions = (stage: PipelineCase["stage"]): string[] => {
  const map: Partial<Record<PipelineCase["stage"], string[]>> = {
    NEW_LEAD: ["Open lead", "Assign service", "Send quote", "Reject duplicate"],
    ASSESSMENT_PENDING: ["Review documents", "Accept / reject each document", "Request missing document", "Escalate document issue"],
    ASSESSMENT_COMPLETED: ["Send payment link", "Move to form filling after payment confirmed"],
    DOCUMENTS_REQUIRED: ["Request missing documents", "Review corrected uploads", "Escalate to admin"],
    PAYMENT_PENDING: ["Send payment reminder", "Confirm payment received"],
    DOCUMENT_UPLOAD_PENDING: ["Send upload reminder", "Wait for customer upload"],
    FORM_FILLING: ["Complete form", "Save draft", "Request customer confirmation", "Send to review"],
    REVIEW_PENDING: ["Approve for submission", "Send back to form filling", "Request correction"],
    READY_FOR_SUBMISSION: ["Submit application", "Enter government reference", "Upload submission proof"],
    SUBMITTED: ["Update result", "Mark approved", "Mark rejected", "Send delivery email"],
    DELIVERED: ["Mark delivered", "Confirm customer notified", "Close case"],
  };
  return map[stage] || ["No actions defined for this stage"];
};

function extractGovRef(notes?: string | null): string {
  if (!notes) return "Awaiting";
  const match =
    notes.match(/Govt ref:\s*([^\n\r|]+)/i) ||
    notes.match(/Government ref:\s*([^\n\r|]+)/i) ||
    notes.match(/Decision ref:\s*([^\n\r|]+)/i);
  if (match && match[1]) {
    return match[1].trim();
  }
  if (notes.startsWith("Applicant:") || notes.includes("Applying from:") || notes.includes("Email:")) {
    return "Awaiting";
  }
  return notes.length > 40 ? `${notes.slice(0, 40)}...` : notes.trim();
}

const resolveDisplayPaymentStatus = (
  details: AdminApplication | null | undefined,
  effectiveStage: PipelineCase["stage"],
  isEVisaCase: boolean,
) => {
  if (!details) return "Pending";
  const status = resolvePipelinePaymentStatus(details);
  if (status === "Paid" || status === "Prepaid") {
    return status;
  }

  const applicationStatus = String(details.application_status || "").trim().toLowerCase();
  if (
    isEVisaCase
    && (
      ["under_review", "reuploaded_pending_review"].includes(applicationStatus)
      || ["REVIEW_PENDING", "READY_FOR_SUBMISSION", "SUBMITTED", "DELIVERED"].includes(effectiveStage)
    )
  ) {
    return "Cleared for processing";
  }

  if (["REVIEW_PENDING", "READY_FOR_SUBMISSION", "SUBMITTED", "DELIVERED"].includes(effectiveStage)) {
    return isEVisaCase ? "Cleared for processing" : "Cleared";
  }

  return "Pending";
};

const resolveEffectiveStage = (stage?: string, details?: AdminApplication | null, caseData?: PipelineCase | null): PipelineCase["stage"] => {
  const rawStage = String(stage || details?.stage || caseData?.stage || "").trim().toUpperCase().replace(/\s+/g, "_");
  const auditResult = String(details?.audit_result || "").toLowerCase();
  const applicationStatus = String(details?.application_status || "").toLowerCase();
  const fullPaymentStatus = String(details?.full_payment_status || "").toLowerCase();
  const quoteStatus = String(details?.quote_status || "").trim().toUpperCase();
  const serviceHint = String(details?.service_type || details?.service_name || caseData?.serviceType || "").toLowerCase();
  const isEVisaCase = serviceHint.includes("evisa") || serviceHint.includes("e-visa") || serviceHint.includes("e visa");
  const isPassportCase = isPassportRenewalService(details?.service_type, details?.service_name);
  const isApostilleCase = serviceHint.includes("apostille");
  const hasDocuments = Number(details?.document_count || 0) > 0;
  const quotedFee = Number.parseFloat(String(details?.quoted_fee ?? ""));
  const hasQuotedFee = Number.isFinite(quotedFee) && quotedFee > 0;
  const paymentConfirmed = isApplicationFullyPaid(details || {});

  // Paid cases must never remain on Payment Pending (all services including apostille).
  if (paymentConfirmed) {
    return stageAfterPayment(rawStage, hasDocuments);
  }

  if (isApostilleCase) {
    const kanbanStage = String(details?.kanban_stage || details?.stage || stage || caseData?.stage || "")
      .trim()
      .toUpperCase()
      .replace(/\s+/g, "_");
    const finalCompleted = Boolean(details?.final_submission_completed);

    if (kanbanStage === "DELIVERED" || applicationStatus === "completed" || applicationStatus === "dispatched") {
      return "DELIVERED";
    }
    if (kanbanStage === "SUBMITTED") {
      return "SUBMITTED";
    }
    if (kanbanStage === "READY_FOR_SUBMISSION") {
      return "READY_FOR_SUBMISSION";
    }
    if (kanbanStage === "FORM_FILLING") {
      return "FORM_FILLING";
    }
    if (kanbanStage === "REVIEW_PENDING") {
      return "REVIEW_PENDING";
    }
    if (applicationStatus === "submitted" || rawStage === "SUBMITTED") {
      return "SUBMITTED";
    }
    if (applicationStatus === "processing" || finalCompleted) {
      return "REVIEW_PENDING";
    }
    if (applicationStatus === "final_submission_pending") {
      return "FORM_FILLING";
    }
    if (applicationStatus === "payment_pending" || applicationStatus === "approved" || hasQuotedFee) {
      return "PAYMENT_PENDING";
    }
    if (applicationStatus === "rejected" || rawStage === "CORRECTION_REQUESTED") {
      return "DOCUMENTS_REQUIRED";
    }
    if (applicationStatus === "under_review" || rawStage === "INITIAL_REVIEW" || rawStage === "ASSESSMENT_PENDING") {
      return "ASSESSMENT_PENDING";
    }
    return (rawStage as PipelineCase["stage"]) || "ASSESSMENT_PENDING";
  }

  if (rawStage === "CORRECTION_REQUESTED" || applicationStatus === "correction_requested" || applicationStatus === "reuploaded_pending_review") {
    return "DOCUMENTS_REQUIRED";
  }

  if (auditResult === "red" || applicationStatus === "rejected") {
    return "DOCUMENTS_REQUIRED";
  }

  if (
    isPassportCase &&
    (
      rawStage === "INITIAL_REVIEW" ||
      rawStage === "PASSPORT_QUOTE_PENDING" ||
      applicationStatus === "pending_quote" ||
      quoteStatus === "PENDING_QUOTE"
    )
  ) {
    return hasDocuments ? "PAYMENT_PENDING" : "NEW_LEAD";
  }

  if (
    isPassportCase &&
    (
      applicationStatus === "quoted" ||
      ["QUOTED", "EXPIRED", "QUOTE_ACCEPTED"].includes(quoteStatus)
    )
  ) {
    return "PAYMENT_PENDING";
  }

  if (isEVisaCase) {
    if (rawStage === "DELIVERED" || rawStage === "CLOSED" || rawStage === "DECISION_RECEIVED") {
      return "DELIVERED";
    }

    if (rawStage === "SUBMITTED") {
      return "SUBMITTED";
    }

    if (rawStage === "READY_FOR_SUBMISSION") {
      return "READY_FOR_SUBMISSION";
    }

    if (rawStage === "REVIEW_PENDING") {
      return "REVIEW_PENDING";
    }

    if (applicationStatus === "reuploaded_pending_review" || applicationStatus === "under_review") {
      return "REVIEW_PENDING";
    }

    if (rawStage === "DOCS_RECEIVED" || rawStage === "ASSESSMENT_PENDING") {
      return "REVIEW_PENDING";
    }

    if (rawStage === "FORM_FILLING" || rawStage === "IN_PREPARATION") {
      return "FORM_FILLING";
    }

    if (rawStage === "PAID") {
      return hasDocuments ? "REVIEW_PENDING" : "DOCUMENT_UPLOAD_PENDING";
    }

    if (rawStage === "CORRECTION_REQUESTED") {
      return "DOCUMENT_UPLOAD_PENDING";
    }

    if (rawStage === "PAYMENT_PENDING" || rawStage === "EMAIL_CONFIRMED" || applicationStatus === "payment_pending") {
      return "PAYMENT_PENDING";
    }

    if (rawStage === "REGISTERED" || applicationStatus === "draft") {
      return "NEW_LEAD";
    }

    return (rawStage as PipelineCase["stage"]) || "FORM_FILLING";
  }

  if (rawStage === "REGISTERED" || applicationStatus === "draft") {
    return "NEW_LEAD";
  }

  if (["SUBMITTED", "DELIVERED"].includes(rawStage)) {
    return rawStage as PipelineCase["stage"];
  }

  if (rawStage === "REVIEW_PENDING" || rawStage === "READY_FOR_SUBMISSION") {
    return rawStage as PipelineCase["stage"];
  }

  if (fullPaymentStatus === "paid") {
    return "FORM_FILLING";
  }

  if (auditResult === "green" && !isApplicationFullyPaid(details || {})) {
    const kanban = String(details?.kanban_stage || rawStage || "").trim().toUpperCase();
    // Honor the real pipeline column when assessment is already finished / payment started.
    if (kanban === "PAYMENT_PENDING" || rawStage === "PAYMENT_PENDING" || applicationStatus === "payment_pending") {
      return "PAYMENT_PENDING";
    }
    if (kanban === "ASSESSMENT_COMPLETED" || rawStage === "ASSESSMENT_COMPLETED") {
      return "ASSESSMENT_COMPLETED";
    }
    // Only force Assessment Pending while the case is still on early assessment columns.
    if (
      !kanban ||
      kanban === "ASSESSMENT_PENDING" ||
      kanban === "NEW_LEAD" ||
      kanban === "DOCS_RECEIVED" ||
      rawStage === "ASSESSMENT_PENDING"
    ) {
      return "ASSESSMENT_PENDING";
    }
    // Later stages (form/review/etc.) fall through — do not snap back to assessment.
  }

  if (rawStage === "PAYMENT_PENDING" || applicationStatus === "payment_pending") {
    return "PAYMENT_PENDING";
  }

  if (rawStage === "FORM_FILLING" || rawStage === "IN_PREPARATION") {
    return "FORM_FILLING";
  }

  if (rawStage === "ASSESSMENT_COMPLETED") {
    return "ASSESSMENT_COMPLETED";
  }

  if (rawStage === "CORRECTION_REQUESTED" || auditResult === "amber") {
    return "DOCUMENTS_REQUIRED";
  }

  if (auditResult === "pending" || rawStage === "ASSESSMENT_PENDING" || rawStage === "DOCS_RECEIVED") {
    return "ASSESSMENT_PENDING";
  }

  if (rawStage === "PASSPORT_QUOTE_PENDING") {
    return "PAYMENT_PENDING";
  }

  return (rawStage as PipelineCase["stage"]) || "NEW_LEAD";
};

type InternalNoteRecipientOption = {
  key: string;
  label: string;
  subtitle?: string;
};

const NEED_HELP_PREFIX = /^\[Need help\s*\/\s*Waiting\]\s*/i;

function parseInternalNoteText(raw: string) {
  const text = String(raw || "");
  const isNeedHelp = NEED_HELP_PREFIX.test(text);
  return {
    isNeedHelp,
    body: isNeedHelp ? text.replace(NEED_HELP_PREFIX, "").trim() || text : text,
  };
}

function formatInternalNoteTime(value?: string | null) {
  if (!value) return "";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "";
  return parsed.toLocaleString(undefined, {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function InternalNoteRecipientSearch({
  staffRecipients,
  allowAllTeam,
  value,
  onChange,
}: {
  staffRecipients: AdminStaffUser[];
  allowAllTeam: boolean;
  value: string;
  onChange: (value: string) => void;
}) {
  const wrapperRef = useRef<HTMLDivElement>(null);
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);

  const selectedLabel = useMemo(() => {
    if (value === "all") return "Everyone on the team";
    const staff = staffRecipients.find((member) => String(member.id) === value);
    if (!staff) return "";
    return `${staff.full_name || staff.username} (${staff.role.replaceAll("_", " ")})`;
  }, [staffRecipients, value]);

  const options = useMemo(() => {
    const q = query.trim().toLowerCase();
    const items: InternalNoteRecipientOption[] = [];

    if (allowAllTeam && (!q || "all team".includes(q) || q.includes("all") || q.includes("team"))) {
      items.push({ key: "all", label: "Everyone on the team", subtitle: "Visible to all staff on this case" });
    }

    for (const staff of staffRecipients) {
      const haystack = `${staff.full_name || ""} ${staff.username || ""} ${staff.role || ""} ${staff.email || ""}`.toLowerCase();
      if (q && !haystack.includes(q)) continue;
      items.push({
        key: String(staff.id),
        label: staff.full_name || staff.username,
        subtitle: staff.role.replaceAll("_", " "),
      });
    }

    return items;
  }, [allowAllTeam, query, staffRecipients]);

  useEffect(() => {
    if (!open) return;
    const handleOutsideClick = (event: MouseEvent) => {
      if (wrapperRef.current && !wrapperRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, [open]);

  const handleSelect = (key: string) => {
    onChange(key);
    setQuery("");
    setOpen(false);
  };

  return (
    <div ref={wrapperRef} className="relative">
      <label className="text-[10px] font-semibold text-[#9AA5B4] uppercase tracking-wide">Reply to</label>
      {value ? (
        <div className="mt-1 flex items-center justify-between gap-2 rounded-[10px] border border-[#D9E1EA] bg-[#F8FAFC] px-3 py-2">
          <p className="text-sm font-medium text-[#102A43]">{selectedLabel}</p>
          <button
            type="button"
            onClick={() => {
              onChange("");
              setQuery("");
              setOpen(true);
            }}
            className="text-xs font-semibold text-[#0B69B7] hover:underline"
          >
            Change
          </button>
        </div>
      ) : (
        <div className="mt-1">
          <input
            type="text"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setOpen(true);
            }}
            onFocus={() => setOpen(true)}
            placeholder={allowAllTeam ? "Pick a person or everyone…" : "Search who to reply to…"}
            className="w-full rounded-[10px] border border-[#D9E1EA] px-3 py-2 text-sm bg-white"
            autoComplete="off"
          />
          {open && (
            <div className="absolute z-30 mt-1 max-h-52 w-full overflow-y-auto rounded-lg border border-[#D9E1EA] bg-white shadow-[0_12px_28px_rgba(16,42,67,0.12)]">
              {options.length === 0 ? (
                <p className="px-3 py-2 text-sm text-[#627D98]">No matching staff found.</p>
              ) : (
                options.map((option) => (
                  <button
                    key={option.key}
                    type="button"
                    className="w-full border-b border-[#EEF2F6] px-3 py-2 text-left last:border-0 hover:bg-[#F8FAFC]"
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => handleSelect(option.key)}
                  >
                    <p className="text-sm font-medium text-[#102A43]">{option.label}</p>
                    {option.subtitle ? <p className="text-xs text-[#627D98] capitalize">{option.subtitle}</p> : null}
                  </button>
                ))
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

interface SlideOverPanelProps {
  isOpen: boolean;
  onClose: () => void;
  caseData: PipelineCase | null;
  details?: AdminApplication | null;
  documents?: AdminApplicationDocument[];
  detailsLoading?: boolean;
  detailsError?: string | null;
  documentsLoading?: boolean;
  documentsError?: string | null;
  onStageResolved?: (nextStage: PipelineCase["stage"]) => void;
}

function DocumentUploadPendingBanner({
  findingDocumentTypes,
  documents,
  onReminder,
}: {
  findingDocumentTypes: string[];
  documents: AdminApplicationDocument[];
  onReminder: () => void;
}) {
  return (
    <div className="bg-white p-3 rounded-xl border border-blue-200 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3 h-full">
      <div>
        <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-1">Upload Status</h3>
        <p className="text-sm text-[#334E68]">Payment confirmed. Waiting for customer to upload documents.</p>
        {findingDocumentTypes.length > 0 && (
          <div className="flex flex-wrap gap-2 mt-2">
            {findingDocumentTypes.map((type) => {
              const uploaded = documents.some((doc) => (doc.document_type || "").toLowerCase() === type);
              return (
                <div
                  key={type}
                  className={`rounded-md border px-2.5 py-1.5 text-[11px] ${
                    uploaded
                      ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                      : "border-[#E5EAF0] bg-[#F8FAFC] text-[#486581]"
                  }`}
                >
                  <span className="font-semibold">{uploaded ? "✓" : "⏳"}</span> {toDocumentTypeLabel(type)}
                </div>
              );
            })}
          </div>
        )}
      </div>
      <button
        type="button"
        onClick={onReminder}
        className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-[#0B69B7] text-white px-3 py-2 text-xs font-semibold hover:bg-[#095a9c] transition-colors"
      >
        <Send className="w-3.5 h-3.5" /> Send Upload Reminder
      </button>
    </div>
  );
}

function SlideOverWarningsCard({ warnings }: { warnings: string[] }) {
  return (
    <div className="rounded-[12px] border border-[#B42318]/30 bg-[#FEF2F2] p-4 h-full">
      <p className="text-[11px] font-semibold text-[#B42318] uppercase tracking-wide mb-2">Warnings</p>
      <ul className="space-y-1.5">
        {warnings.map((warning) => (
          <li key={warning} className="text-xs text-[#B42318] flex items-center gap-1.5">
            <AlertTriangle className="w-3 h-3 shrink-0" />
            {warning}
          </li>
        ))}
      </ul>
    </div>
  );
}

function StaffStageCompleteButton({
  stageResting,
  buttonLabel,
  canPerformCurrentStep,
  stepLockMessage,
  disabled,
  disabledReason,
  onComplete,
  side = false,
}: {
  stageResting: boolean;
  buttonLabel: string;
  canPerformCurrentStep: boolean;
  stepLockMessage: string;
  disabled?: boolean;
  disabledReason?: string;
  onComplete: () => void | Promise<void>;
  side?: boolean;
}) {
  if (stageResting) {
    return (
      <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2.5 text-sm text-emerald-900">
        <p className="font-semibold">Your work on this step is done.</p>
        <p className="mt-1 text-xs text-emerald-800">Use Move to Stage in Quick Actions if you need to move this case forward.</p>
      </div>
    );
  }

  if (!buttonLabel) return null;

  const hint = !canPerformCurrentStep
    ? stepLockMessage
    : disabled && disabledReason
      ? disabledReason
      : null;

  return (
    <div className={side ? "flex h-full min-w-[200px] flex-col justify-end gap-1.5" : "rounded-lg border border-[#102A43]/15 bg-[#F8FAFC] p-3 space-y-2"}>
      <button
        type="button"
        onClick={() => {
          void onComplete();
        }}
        disabled={!canPerformCurrentStep || disabled}
        className={
          side
            ? "inline-flex w-full items-center justify-center rounded-lg bg-[#102A43] px-3 py-2 text-xs font-semibold text-white disabled:opacity-40 disabled:cursor-not-allowed"
            : "inline-flex w-full items-center justify-center gap-1 rounded-lg bg-[#102A43] text-white px-3 py-2.5 text-sm font-semibold disabled:opacity-40 disabled:cursor-not-allowed"
        }
      >
        {buttonLabel}
      </button>
      {hint ? <p className={`text-xs ${!canPerformCurrentStep ? "text-[#B42318]" : "text-[#627D98]"}`}>{hint}</p> : null}
    </div>
  );
}

export function SlideOverPanel({
  isOpen,
  onClose,
  caseData,
  details,
  documents = [],
  detailsLoading = false,
  detailsError = null,
  documentsLoading = false,
  documentsError = null,
  onStageResolved,
}: SlideOverPanelProps) {
  const { adminUser } = useAdminAuth();
  const isCaseManager = adminUser?.role === "admin" || adminUser?.role === "ops_manager";
  const canSendToAllTeam = isCaseManager;
  const [liveDetails, setLiveDetails] = useState<AdminApplication | null>(details ?? null);
  const autoMovedCorrectionRef = useRef<string | null>(null);
  const previousCaseIdRef = useRef<string | null>(null);
  const [activeTab, setActiveTab] = useState<"overview" | "messages" | "audit" | "documents" | "charges">("overview");
  const [auditResult, setAuditResult] = useState<"green" | "amber" | "red">("green");
  const [auditorNotes, setAuditorNotes] = useState("");
  const [findings, setFindings] = useState<AdminAuditFindingInput[]>([]);
  const [isSubmittingAudit, setIsSubmittingAudit] = useState(false);
  const [viewedDocumentIds, setViewedDocumentIds] = useState<Set<number>>(() => new Set());
  const [allDocsViewedConfirmed, setAllDocsViewedConfirmed] = useState(false);
  const [actionBanner, setActionBanner] = useState("");
  const [apostilleQuotedFee, setApostilleQuotedFee] = useState("");
  const [apostilleReviewNote, setApostilleReviewNote] = useState("");
  const [isSavingApostille, setIsSavingApostille] = useState(false);
  const [miscCharges, setMiscCharges] = useState<AdminMiscCharge[]>([]);
  const [miscChargesLoading, setMiscChargesLoading] = useState(false);
  const [showAddChargeModal, setShowAddChargeModal] = useState(false);
  const [chargeDescription, setChargeDescription] = useState("");
  const [chargeAmount, setChargeAmount] = useState("");
  const [chargeBusy, setChargeBusy] = useState(false);

  const [evisaDocOverviewOpen, setEvisaDocOverviewOpen] = useState(false);
  const [apostilleControlsOpen, setApostilleControlsOpen] = useState(false);
  const [showRequestDocs, setShowRequestDocs] = useState(false);
  const [showSendMessage, setShowSendMessage] = useState(false);
  const [showMoveStage, setShowMoveStage] = useState(false);
  const [isRequestingDocs, setIsRequestingDocs] = useState(false);
  const [isSendingCustomerMessage, setIsSendingCustomerMessage] = useState(false);
  const [threadMessages, setThreadMessages] = useState<Array<{
    id?: string;
    sender: "team" | "customer" | string;
    message_body: string;
    subject?: string;
    created_at: string;
    is_read?: boolean;
  }>>([]);
  const [threadUnreadCount, setThreadUnreadCount] = useState(0);

  const [requestDocType, setRequestDocType] = useState("passport");
  const [requestDocDescription, setRequestDocDescription] = useState("");
  const [pendingDocRequests, setPendingDocRequests] = useState<Array<{ doc_type: string; description: string }>>([]);

  const [staffMessage, setStaffMessage] = useState("");
  const [internalMessages, setInternalMessages] = useState<AdminStaffInternalMessage[]>([]);
  const [internalNoteDraft, setInternalNoteDraft] = useState("");
  const [internalNoteRecipientId, setInternalNoteRecipientId] = useState("");
  const [staffRecipients, setStaffRecipients] = useState<AdminStaffUser[]>([]);
  const [isLoadingInternalMessages, setIsLoadingInternalMessages] = useState(false);
  const [isSendingInternalNote, setIsSendingInternalNote] = useState(false);
  const [targetStage, setTargetStage] = useState<PipelineCase["stage"]>(caseData?.stage || "NEW_LEAD");

  const [formChecklist, setFormChecklist] = useState<Record<string, boolean>>({
    government_form_completed: false,
    all_documents_verified: false,
    applicant_details_confirmed: false,
    payment_receipt_attached: false,
  });

  const [submissionGovRef, setSubmissionGovRef] = useState("");
  const [submissionDate, setSubmissionDate] = useState("");
  const [decisionDate, setDecisionDate] = useState("");
  const [decisionReference, setDecisionReference] = useState("");
  const [reviewSendBackReason, setReviewSendBackReason] = useState("");
  const [showDeliverConfirmModal, setShowDeliverConfirmModal] = useState(false);
  const [isDelivering, setIsDelivering] = useState(false);

  const [latestdocuments, setlatestdocuments] = useState<AdminApplicationDocument[]>(documents);

  useEffect(() => {
    setlatestdocuments(documents);
  }, [documents]);

  useEffect(() => {
    setLiveDetails(details ?? null);
  }, [details]);

  useEffect(() => {
    const currentCaseId = caseData?.id ?? null;
    if (!currentCaseId) {
      previousCaseIdRef.current = null;
      return;
    }
    if (previousCaseIdRef.current === currentCaseId) {
      return;
    }
    previousCaseIdRef.current = currentCaseId;

    setActiveTab("overview");
    setAuditResult("green");
    setAuditorNotes(details?.auditor_notes || "");
    setFindings([]);
    setViewedDocumentIds(new Set());
    setAllDocsViewedConfirmed(false);
    setActionBanner("");
    setEvisaDocOverviewOpen(false);
    setApostilleControlsOpen(false);
    setShowRequestDocs(false);
    setShowSendMessage(false);
    setShowMoveStage(false);
    setInternalMessages([]);
    setInternalNoteDraft("");
    setInternalNoteRecipientId("");
    autoMovedCorrectionRef.current = null;
    setTargetStage(((details?.stage || caseData?.stage) || "NEW_LEAD") as PipelineCase["stage"]);
  }, [caseData?.id, details?.auditor_notes, details?.stage, caseData?.stage]);

  useEffect(() => {
    if (!details?.id) {
      setMiscCharges([]);
      return;
    }
    let cancelled = false;
    setMiscChargesLoading(true);
    void (async () => {
      try {
        const rows = await listAdminMiscCharges({ application_id: details.id, limit: 100 });
        if (!cancelled) setMiscCharges(rows);
      } catch {
        if (!cancelled) setMiscCharges([]);
      } finally {
        if (!cancelled) setMiscChargesLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [details?.id]);

  const reloadMiscCharges = async () => {
    if (!details?.id) return;
    try {
      const rows = await listAdminMiscCharges({ application_id: details.id, limit: 100 });
      setMiscCharges(rows);
    } catch {
      // keep existing list
    }
  };

  const handleCreateMiscCharge = async (andEmail = false) => {
    if (!details?.id) return;
    const description = chargeDescription.trim();
    const amount = Number(chargeAmount);
    if (!description) {
      toast.error("Description is required.");
      return;
    }
    if (!Number.isFinite(amount) || amount <= 0) {
      toast.error("Enter a valid amount in GBP.");
      return;
    }
    setChargeBusy(true);
    try {
      const created = await createAdminMiscCharge(details.id, { description, amount });
      let finalCharge = created;
      if (andEmail) {
        finalCharge = await sendAdminMiscCharge(created.id);
        toast.success("Charge saved and payment email sent to customer.");
      } else {
        toast.success("Charge saved as draft. Email the payment link when ready.");
      }
      setShowAddChargeModal(false);
      setChargeDescription("");
      setChargeAmount("");
      setMiscCharges((prev) => [finalCharge, ...prev.filter((row) => row.id !== finalCharge.id)]);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to create charge.");
    } finally {
      setChargeBusy(false);
    }
  };

  const handleMiscChargeAction = async (chargeId: number, action: "send" | "cancel" | "mark-paid") => {
    setChargeBusy(true);
    try {
      if (action === "send") {
        await sendAdminMiscCharge(chargeId);
        toast.success("Payment-link email sent to customer.");
      } else if (action === "cancel") {
        await cancelAdminMiscCharge(chargeId);
        toast.success("Charge voided.");
      } else {
        await markPaidAdminMiscCharge(chargeId);
        toast.success("Charge marked as paid manually.");
      }
      await reloadMiscCharges();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Action failed.");
    } finally {
      setChargeBusy(false);
    }
  };

  useEffect(() => {
    if (!details?.id) {
      setInternalMessages([]);
      return;
    }

    let cancelled = false;
    setIsLoadingInternalMessages(true);
    void (async () => {
      try {
        const [messages, staff] = await Promise.all([
          getAdminApplicationInternalMessages(details.id),
          listStaffUsers(),
        ]);
        if (cancelled) return;
        setInternalMessages(messages);
        setStaffRecipients(staff.filter((member) => member.is_active !== false));
      } catch (error) {
        if (!cancelled) {
          toast.error(error instanceof Error ? error.message : "Failed to load internal notes.");
        }
      } finally {
        if (!cancelled) {
          setIsLoadingInternalMessages(false);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [details?.id]);

  useEffect(() => {
    const detailRecord = (details || {}) as Record<string, unknown>;
    setApostilleQuotedFee(String(detailRecord.quoted_fee ?? ""));
    setApostilleReviewNote(String(detailRecord.review_note || ""));
  }, [details, caseData?.id]);

  useEffect(() => {
    const applicationId = Number(details?.id || caseData?.applicationId || 0);
    if (!applicationId) {
      setThreadMessages([]);
      setThreadUnreadCount(0);
      return;
    }
    let cancelled = false;
    const loadMessages = async () => {
      try {
        const payload = await getAdminApplicationMessages(applicationId);
        if (cancelled) return;
        const merged = (payload.threads || []).flatMap((thread) => thread.messages || []);
        setThreadMessages(merged);
        setThreadUnreadCount(Number(payload.unread_count || 0));
      } catch {
        if (!cancelled) {
          setThreadMessages([]);
          setThreadUnreadCount(0);
        }
      }
    };
    void loadMessages();
    return () => {
      cancelled = true;
    };
  }, [details?.id, caseData?.applicationId, details?.admin_messages, details?.audit_logs]);

  const reloadThreadMessages = async () => {
    const applicationId = Number(details?.id || caseData?.applicationId || 0);
    if (!applicationId) return;
    try {
      const payload = await getAdminApplicationMessages(applicationId);
      const merged = (payload.threads || []).flatMap((thread) => thread.messages || []);
      setThreadMessages(merged);
      setThreadUnreadCount(Number(payload.unread_count || 0));
    } catch {
      // Keep existing thread on refresh failure.
    }
  };

  const effectiveStage = resolveEffectiveStage(details?.stage || caseData?.stage, details, caseData);
  const stageResting = isStaffStageResting(details ?? null, effectiveStage);
  const staffCaseStatusLabel = getStaffCaseStatusLabel({ effectiveStage, details: details ?? null });
  const staffCompleteButtonLabel = getStaffStageFlow(effectiveStage, details ?? null)?.completedLabel ?? "";
  const serviceHint = String(details?.service_type || details?.service_name || caseData?.serviceType || "").toLowerCase();
  const isApostilleCase = serviceHint.includes("apostille");
  const apostilleAmountDue = resolveApostilleAmountDue(details, apostilleQuotedFee);
  const isEVisaCase = serviceHint.includes("evisa") || serviceHint.includes("e-visa") || serviceHint.includes("e visa");
  const paymentStatusLabel = resolveDisplayPaymentStatus(details, effectiveStage, isEVisaCase);
  const isAuditPending = effectiveStage === "ASSESSMENT_PENDING";
  const isDocumentsRequired = effectiveStage === "DOCUMENTS_REQUIRED";
  const isRejected = isDocumentsRequired && details?.audit_result === "red" && details?.application_status === "rejected";

  const flaggedDocuments = useMemo(() => {
    const fromDetails = Array.isArray(details?.flagged_documents) ? details.flagged_documents : [];
    if (fromDetails.length > 0) {
      return fromDetails.map((item) => ({
        document_type: (item.document_type || "").trim().toLowerCase(),
        document_name: item.document_name || "",
        issue_reason: item.issue_reason || "",
        required_action: item.required_action || "",
      }));
    }

    const fromFindings = Array.isArray(details?.latest_audit_findings) ? details.latest_audit_findings : [];
    return fromFindings.map((finding) => ({
      document_type: (finding.document_type || "").trim().toLowerCase(),
      document_name: finding.document_name || "",
      issue_reason: finding.finding_description || "",
      required_action: finding.required_action || "",
    }));
  }, [details?.flagged_documents, details?.latest_audit_findings]);

  const overviewRequestedDocuments = useMemo(
    () => (Array.isArray(details?.document_overview?.requested_documents) ? details.document_overview.requested_documents : []),
    [details?.document_overview?.requested_documents]
  );

  const overviewUploadedDocuments = useMemo(
    () => (Array.isArray(details?.document_overview?.uploaded_documents) ? details.document_overview.uploaded_documents : []),
    [details?.document_overview?.uploaded_documents]
  );

  const hasFlaggedDocuments = flaggedDocuments.length > 0;
  const isAmberCorrection = isDocumentsRequired && details?.audit_result === "amber";
  const isEVisaCorrectionFlow = isDocumentsRequired && isEVisaCase && hasFlaggedDocuments;
  const applicationStatusLower = String(details?.application_status || "").toLowerCase();
  const isApostilleCorrectionFlow =
    isApostilleCase &&
    hasFlaggedDocuments &&
    (applicationStatusLower === "rejected" || applicationStatusLower === "correction_requested" || isDocumentsRequired);
  const customerMessageTimeline = useMemo(() => {
    type TimelineMessage = {
      createdAt: string;
      sender: "team" | "customer";
      subject: string;
      message: string;
    };

    const pushUnique = (list: TimelineMessage[], item: TimelineMessage) => {
      const message = item.message.trim();
      if (!message) return;
      const exists = list.some(
        (candidate) =>
          candidate.sender === item.sender &&
          candidate.message === message &&
          String(candidate.createdAt || "").slice(0, 19) === String(item.createdAt || "").slice(0, 19),
      );
      if (!exists) list.push({ ...item, message });
    };

    const merged: TimelineMessage[] = [];

    // Primary source: messages API thread (customer ↔ FlyOCI).
    for (const item of threadMessages) {
      const sender: "team" | "customer" = item.sender === "customer" ? "customer" : "team";
      pushUnique(merged, {
        createdAt: String(item.created_at || ""),
        sender,
        subject:
          String(item.subject || "").trim() ||
          (sender === "customer" ? "Customer message" : "FlyOCI team message"),
        message: String(item.message_body || "").trim(),
      });
    }

    // Fallback from application detail feed (covers API miss / older rows).
    if (Array.isArray(details?.admin_messages)) {
      for (const msg of details.admin_messages) {
        const sender: "team" | "customer" = msg.sender === "customer" ? "customer" : "team";
        pushUnique(merged, {
          createdAt: String(msg.created_at || ""),
          sender,
          subject:
            String(msg.subject || "").trim() ||
            (sender === "customer" ? "Customer message" : "FlyOCI update"),
          message: String(msg.message || "").trim(),
        });
      }
    }

    // Extra fallback: raw audit_logs on the detail payload.
    if (Array.isArray(details?.audit_logs)) {
      for (const log of details.audit_logs) {
        const action = String(log?.action || "").trim().toLowerCase();
        const metadata =
          log?.metadata && typeof log.metadata === "object" ? (log.metadata as Record<string, unknown>) : {};
        if (action === "application_message") {
          const message = String(metadata.message_body || metadata.description || "").trim();
          const sender: "team" | "customer" =
            String(metadata.sender || "").trim().toLowerCase() === "customer" ? "customer" : "team";
          pushUnique(merged, {
            createdAt: String(log.timestamp || ""),
            sender,
            subject:
              String(metadata.subject || "").trim() ||
              (sender === "customer" ? "Customer message" : "FlyOCI team message"),
            message,
          });
        } else if (action === "admin_customer_message") {
          const message = String(metadata.description || metadata.message || "").trim();
          pushUnique(merged, {
            createdAt: String(log.timestamp || ""),
            sender: "team",
            subject: String(metadata.subject || "FlyOCI update").trim() || "FlyOCI update",
            message,
          });
        }
      }
    }

    return merged.sort(
      (a, b) => new Date(a.createdAt || 0).getTime() - new Date(b.createdAt || 0).getTime(),
    );
  }, [details?.admin_messages, details?.audit_logs, threadMessages]);

  const internalThread = useMemo(() => {
    return [...internalMessages].sort(
      (a, b) => new Date(a.created_at || 0).getTime() - new Date(b.created_at || 0).getTime(),
    );
  }, [internalMessages]);

  const findingDocumentTypes = useMemo(() => {
    const normalize = (value?: string) => (value || "").trim().toLowerCase();
    const uploadedTypes = latestdocuments
      .map((doc) => normalize(doc.document_type))
      .filter(Boolean);

    const fromFlagged = flaggedDocuments
      .map((flagged) => {
        const flaggedType = normalize(flagged.document_type);
        if (flaggedType) {
          return flaggedType;
        }

        const flaggedName = normalize(flagged.document_name);
        if (!flaggedName) {
          return "";
        }

        const matchedUpload = latestdocuments.find((doc) => {
          const docName = normalize(doc.document_name);
          const originalName = normalize(doc.original_filename);
          const storedName = normalize(doc.stored_filename);
          return flaggedName === docName || flaggedName === originalName || flaggedName === storedName;
        });

        return normalize(matchedUpload?.document_type);
        
      })
      .filter(Boolean);

    return Array.from(new Set([...fromFlagged, ...uploadedTypes]));
  }, [flaggedDocuments, latestdocuments]);


  const latestDocuments = useMemo(() => {
  const map = new Map<string, AdminApplicationDocument>();

  latestdocuments.forEach((doc) => {
    const key = (doc.document_type || "").toLowerCase();
    const existing = map.get(key);

    const currentTime = new Date(doc.upload_date || doc.created_at || "").getTime();
    const existingTime = existing
      ? new Date(existing.upload_date || existing.created_at || "").getTime()
      : 0;

    if (!existing || currentTime > existingTime) {
      map.set(key, doc);
    }
  });

  return Array.from(map.values());
}, [latestdocuments]);

  const auditTabDocuments = useMemo(() => {
    if (isAuditPending) {
      return latestdocuments;
    }

    if (isDocumentsRequired && (isAmberCorrection || isEVisaCorrectionFlow)) {
      const normalize = (value?: string) => (value || "").trim().toLowerCase();
      const flaggedTypes = new Set(flaggedDocuments.map((doc) => normalize(doc.document_type)).filter(Boolean));
      const flaggedNames = new Set(flaggedDocuments.map((doc) => normalize(doc.document_name)).filter(Boolean));

      return latestdocuments.filter((doc) => {
        const docType = normalize(doc.document_type);
        const docName = normalize(doc.document_name);
        const originalName = normalize(doc.original_filename);
        const storedName = normalize(doc.stored_filename);

        return (
          flaggedTypes.has(docType) ||
          flaggedNames.has(docName) ||
          flaggedNames.has(originalName) ||
          flaggedNames.has(storedName)
        );
      });
    }

    return latestdocuments;
  }, [isAuditPending, isDocumentsRequired, isAmberCorrection, isEVisaCorrectionFlow, latestdocuments, flaggedDocuments]);

  const unviewedAuditDocuments = useMemo(
    () => auditTabDocuments.filter((doc) => typeof doc.id === "number" && doc.id > 0 && !viewedDocumentIds.has(doc.id)),
    [auditTabDocuments, viewedDocumentIds],
  );

  const tryConfirmAllDocumentsViewed = (checked: boolean) => {
    if (!checked) {
      setAllDocsViewedConfirmed(false);
      return;
    }
    if (auditTabDocuments.length === 0) {
      toast.error("There are no documents to view yet.");
      return;
    }
    if (unviewedAuditDocuments.length > 0) {
      const names = unviewedAuditDocuments
        .map((doc) => toDocumentTypeLabel(doc.document_type) || doc.document_name || `Document ${doc.id}`)
        .join(", ");
      toast.error(
        unviewedAuditDocuments.length === 1
          ? `${names} needs to be viewed first. Click View, then tick the checkbox.`
          : `These documents need to be viewed first: ${names}. Click View on each, then tick the checkbox.`,
      );
      return;
    }
    setAllDocsViewedConfirmed(true);
  };

  const correctionRequestedAt = details?.correction_requested_at
    ? new Date(details.correction_requested_at).getTime()
    : details?.updated_at
      ? new Date(details.updated_at).getTime()
      : 0;
  const flaggedDocumentStatuses = useMemo(() => {
    return flaggedDocuments.map((flagged) => {
      const normalize = (value?: string) => (value || "").trim().toLowerCase();
      const matching = latestdocuments
        .filter((doc) => {
          const docType = normalize(doc.document_type);
          const docName = normalize(doc.document_name);
          const originalName = normalize(doc.original_filename);
          const storedName = normalize(doc.stored_filename);
          const flaggedType = normalize(flagged.document_type);
          const flaggedName = normalize(flagged.document_name);

          return (
            (Boolean(flaggedType) && docType === flaggedType) ||
            (Boolean(flaggedName) && (docName === flaggedName || originalName === flaggedName || storedName === flaggedName))
          );
        })
        .sort((a, b) => {
          const tsA = new Date((a.upload_date || a.created_at || "") as string).getTime();
          const tsB = new Date((b.upload_date || b.created_at || "") as string).getTime();
          return tsB - tsA;
        });

      const latest = matching[0];
      const uploadedAt = latest ? new Date((latest.upload_date || latest.created_at || "") as string).getTime() : 0;
      const reuploaded = Boolean(latest && Number.isFinite(uploadedAt) && correctionRequestedAt > 0 && uploadedAt > correctionRequestedAt);

      return {
        ...flagged,
        reuploaded,
        reuploadedAt: reuploaded && latest ? (latest.upload_date || latest.created_at || "") : "",
        uploadedDocumentName: latest ? toUploadedFileLabel(latest) : "",
        uploadStatusLabel: reuploaded ? "Re-uploaded" : "Awaiting upload",
      };
    });
  }, [flaggedDocuments, latestdocuments, correctionRequestedAt]);

  const overviewRequestedStatuses = useMemo(() => {
    if (overviewRequestedDocuments.length === 0) {
      return flaggedDocumentStatuses;
    }

    return overviewRequestedDocuments.map((requested) => {
      const requestedType = normalizeDocValue(requested.document_type);
      const requestedName = normalizeDocValue(requested.document_name);
      const matchingUpload = overviewUploadedDocuments
        .filter((uploaded) => {
          const uploadedType = normalizeDocValue(uploaded.document_type);
          const uploadedName = normalizeDocValue(uploaded.document_name);
          return (
            (Boolean(requestedType) && uploadedType === requestedType) ||
            (Boolean(requestedName) && uploadedName === requestedName)
          );
        })
        .sort((left, right) => {
          const leftTs = new Date(left.uploaded_at || "").getTime();
          const rightTs = new Date(right.uploaded_at || "").getTime();
          return rightTs - leftTs;
        })[0];

      const reuploaded = Boolean(matchingUpload?.is_reupload);
      return {
        document_type: requested.document_type || "",
        document_name: requested.document_name || toDocumentTypeLabel(requested.document_type || ""),
        issue_reason: requested.issue_reason || "",
        required_action: requested.required_action || "",
        reuploaded,
        reuploadedAt: matchingUpload?.uploaded_at || "",
        uploadedDocumentName: matchingUpload?.document_name || "",
        uploadStatusLabel: reuploaded ? "Re-uploaded" : "Awaiting upload",
      };
    });
  }, [overviewRequestedDocuments, overviewUploadedDocuments, flaggedDocumentStatuses]);

  const requestedDocumentStatuses =
    overviewRequestedDocuments.length > 0 ? overviewRequestedStatuses : flaggedDocumentStatuses;

  const evisaUploadedMetaById = useMemo(() => {
    const meta = new Map<
      number,
      { isRequested: boolean; isReupload: boolean; displayType: string; displayName: string; originalFilename: string }
    >();
    if (!isEVisaCase || overviewUploadedDocuments.length === 0) {
      return meta;
    }

    latestdocuments.forEach((doc) => {
      const docType = normalizeDocValue(doc.document_type);
      const docUploadedAt = new Date((doc.upload_date || doc.created_at || "") as string).getTime();
      const docNames = [doc.document_name, doc.original_filename, doc.stored_filename]
        .map((value) => normalizeDocValue(value))
        .filter(Boolean);

      const match = overviewUploadedDocuments.find((uploaded) => {
        const uploadedAt = uploaded.uploaded_at ? new Date(uploaded.uploaded_at).getTime() : NaN;
        if (Number.isFinite(uploadedAt) && Number.isFinite(docUploadedAt) && uploadedAt === docUploadedAt) {
          return true;
        }

        const uploadedType = normalizeDocValue(uploaded.document_type);
        const uploadedName = normalizeDocValue(uploaded.document_name);

        if (docType && uploadedType === docType && docNames.some((name) => name === uploadedName)) {
          return true;
        }

        return Boolean(docType) && docType !== "other" && uploadedType === docType;
      });

      if (match) {
        meta.set(doc.id, {
          isRequested: Boolean(match.is_requested),
          isReupload: Boolean(match.is_reupload),
          displayType: match.document_type || doc.document_type,
          displayName: match.document_name || doc.document_name || toDocumentTypeLabel(doc.document_type),
          originalFilename: String((match as { original_filename?: string }).original_filename || doc.original_filename || doc.stored_filename || ""),
        });
      }
    });

    return meta;
  }, [isEVisaCase, overviewUploadedDocuments, latestdocuments]);

  const allFlaggedReuploaded = Boolean(
    requestedDocumentStatuses.length > 0
      && requestedDocumentStatuses.every((item) => item.reuploaded === true)
  );

  const warnings: string[] = [];
  if (caseData?.slaBreached) warnings.push("SLA breached — case is overdue");
  if (isRejected) warnings.push("Application rejected — review required");
  if (isDocumentsRequired && !allFlaggedReuploaded) warnings.push("Waiting for customer to reupload documents");
  if (effectiveStage === "REVIEW_PENDING") warnings.push("Awaiting form review before submission");

  const correctedDocumentIds = useMemo(() => {
    if (requestedDocumentStatuses.length === 0 || correctionRequestedAt <= 0) {
      return new Set<number>();
    }

    const normalize = (value?: string) => (value || "").trim().toLowerCase();
    const ids = new Set<number>();

    latestdocuments.forEach((doc) => {
      const docType = normalize(doc.document_type);
      const docName = normalize(doc.document_name);
      const originalName = normalize(doc.original_filename);
      const storedName = normalize(doc.stored_filename);
      const uploadedAt = new Date((doc.upload_date || doc.created_at || "") as string).getTime();
      if (!Number.isFinite(uploadedAt) || uploadedAt <= correctionRequestedAt) {
        return;
      }

      const matchesFlagged = requestedDocumentStatuses.some((flagged) => {
        const flaggedType = normalize(flagged.document_type);
        const flaggedName = normalize(flagged.document_name);
        return (
          (Boolean(flaggedType) && flaggedType === docType) ||
          (Boolean(flaggedName) && (flaggedName === docName || flaggedName === originalName || flaggedName === storedName))
        );
      });

      if (matchesFlagged) {
        ids.add(doc.id);
      }
    });

    return ids;
  }, [requestedDocumentStatuses, latestdocuments, correctionRequestedAt]);

  const isReuploadPendingReview = String(details?.application_status || "").toLowerCase() === "reuploaded_pending_review";
  type ApostilleAdminDocument = {
    id: number;
    document_type?: string;
    document_name?: string;
    original_filename?: string;
    verification_status?: string;
    mime_type?: string;
  };

  const toApostilleDocumentLabel = (document: ApostilleAdminDocument) => {
    const displayName = (document.document_name || document.original_filename || "").trim();
    if (displayName) return displayName;
    return toDocumentTypeLabel(document.document_type || "other");
  };

  const apostilleDocuments = useMemo(
    () =>
      (
        ((details || {}) as Record<string, unknown>).documents as ApostilleAdminDocument[] | undefined
      )?.filter((doc) => Number.isFinite(doc.id)) || [],
    [details],
  );

  const panelDocuments = useMemo(() => {
    if (latestdocuments.length > 0) return latestdocuments;
    if (!isApostilleCase || apostilleDocuments.length === 0) return latestdocuments;
    return apostilleDocuments.map((doc) => ({
      id: doc.id,
      document_type: doc.document_type || "other",
      document_name: doc.document_name || doc.original_filename || "",
      original_filename: doc.original_filename || "",
      stored_filename: doc.original_filename || "",
      verification_status: doc.verification_status || "pending",
      mime_type: doc.mime_type || "",
      is_encrypted: Boolean(doc.is_encrypted),
      encryption_algorithm: doc.encryption_algorithm || "",
    })) as AdminApplicationDocument[];
  }, [apostilleDocuments, isApostilleCase, latestdocuments]);

  useEffect(() => {
    if (!details?.id || !details?.reference_number) return;
    if (!isDocumentsRequired || !(isAmberCorrection || isEVisaCorrectionFlow) || !allFlaggedReuploaded) return;

    const moveKey = `${details.id}:${details.reference_number}`;
    if (autoMovedCorrectionRef.current === moveKey) return;
    autoMovedCorrectionRef.current = moveKey;

    const autoMoveToAuditReview = async () => {
      try {
        await updateAdminApplicationStage(details.id, "ASSESSMENT_PENDING");
        onStageResolved?.("ASSESSMENT_PENDING");
        setActionBanner("All corrected documents uploaded. Moved to Assessment Review.");
        toast.success("All corrected documents uploaded. Case moved to Assessment Review.");
      } catch (error) {
        autoMovedCorrectionRef.current = null;
        toast.error(error instanceof Error ? error.message : "Failed to move case to assessment review.");
      }
    };

    void autoMoveToAuditReview();
  }, [
    details?.id,
    details?.reference_number,
    isDocumentsRequired,
    isAmberCorrection,
    isEVisaCorrectionFlow,
    allFlaggedReuploaded,
    onStageResolved,
  ]);

  const reloadDocuments = async () => {
    if (!details?.reference_number) return;
    try {
      const nextDocs = await getAdminApplicationDocuments(details.reference_number);
      setlatestdocuments(nextDocs);
    } catch {
      // Ignore fetch errors for inline refresh.
    }
  };

  const openDocumentFile = async (doc: AdminApplicationDocument, download = false) => {
    if (!doc.id && !doc.file_path) {
      toast.error("Document file is not available.");
      return;
    }

    try {
      // Prefer stable document-id file API — avoids broken absolute/relative file_path URLs.
      const endpoint = doc.id
        ? (download ? `/documents/${doc.id}/file/?download=1` : `/documents/${doc.id}/file/`)
        : (() => {
            const fileUrl = new URL(String(doc.file_path), window.location.origin);
            if (download) fileUrl.searchParams.set("download", "1");
            const path = `${fileUrl.pathname}${fileUrl.search}`;
            return path.startsWith("/api/") ? path.slice(4) : path;
          })();

      const response = await adminAuthenticatedFetch(endpoint, {
        method: "GET",
        headers: {
          Accept: "*/*",
        },
      });

      if (!response.ok) {
        throw new Error("Unable to fetch document file.");
      }

      const blob = await response.blob();
      const blobUrl = window.URL.createObjectURL(blob);
      const filename = doc.original_filename || doc.stored_filename || doc.document_name || `document-${doc.id}`;

      if (typeof doc.id === "number" && doc.id > 0) {
        setViewedDocumentIds((prev) => {
          if (prev.has(doc.id)) return prev;
          const next = new Set(prev);
          next.add(doc.id);
          return next;
        });
      }

      if (download) {
        const link = window.document.createElement("a");
        link.href = blobUrl;
        link.download = filename;
        link.style.display = "none";
        window.document.body.appendChild(link);
        link.click();
        link.remove();
      } else {
        window.open(blobUrl, "_blank", "noopener,noreferrer");
      }

      window.setTimeout(() => {
        window.URL.revokeObjectURL(blobUrl);
      }, 60000);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Unable to open document file.");
    }
  };

  const addFinding = () => {
    const preferredType = findingDocumentTypes.find((type) => type !== "other") || findingDocumentTypes[0] || "";
    setFindings((prev) => [
      ...prev,
      {
        document_type: preferredType,
        finding_description: "",
        required_action: "",
        priority: "medium",
      },
    ]);
  };

  const updateFinding = (index: number, patch: Partial<AdminAuditFindingInput>) => {
    setFindings((prev) => prev.map((item, itemIndex) => (itemIndex === index ? { ...item, ...patch } : item)));
  };

  const removeFinding = (index: number) => {
    setFindings((prev) => prev.filter((_, itemIndex) => itemIndex !== index));
  };

  const handleSubmitAudit = async (resultOverride?: "green" | "amber" | "red") => {
    if (!details?.reference_number) {
      toast.error("Reference number missing for this application.");
      return;
    }

    if (!allDocsViewedConfirmed) {
      toast.error("Confirm you have viewed all documents before Pass, Minor issues, or Reject.");
      return;
    }

    const selectedResult = resultOverride || auditResult;
    const overallStatus: "pass" | "needs_correction" | "incomplete" =
      selectedResult === "green" ? "pass" : selectedResult === "amber" ? "needs_correction" : "incomplete";

    const cleanedFindings = findings
      .map((item) => ({
        ...item,
        document_type: item.document_type.trim(),
        finding_description: item.finding_description.trim(),
        required_action: item.required_action.trim(),
      }))
      .filter((item) => item.document_type && item.finding_description);

    if (selectedResult === "amber" && cleanedFindings.length < 1) {
      toast.error("Minor issues requires at least one finding.");
      return;
    }

    if (selectedResult === "red") {
      if (!auditorNotes.trim()) {
        toast.error("Rejection requires Assessment notes.");
        return;
      }
      const confirmed = window.confirm("This will reject the application. Continue?");
      if (!confirmed) {
        return;
      }
    }

    setIsSubmittingAudit(true);
    try {
      await submitAdminAuditResult({
        reference_number: details.reference_number,
        audit_result: selectedResult,
        overall_status: overallStatus,
        auditor_notes: auditorNotes.trim(),
        findings: cleanedFindings,
      });

      if (selectedResult === "green") {
        const isPaid = isApplicationFullyPaid(details || {});
        const nextStage: PipelineCase["stage"] = isPaid
          ? (stageAfterPayment(details?.stage, Number(details?.document_count || 0) > 0) || "FORM_FILLING")
          : "PAYMENT_PENDING";
        await patchAdminApplication(details.id, {
          stage: nextStage,
          auto_advanced: true,
        });
        onStageResolved?.(nextStage);
        await refreshLiveDetails();
        setActionBanner(`✓ Assessment passed. Case auto-advanced to ${toStageLabel(nextStage)}.`);
      } else {
        const nextStage: PipelineCase["stage"] = "DOCUMENTS_REQUIRED";
        onStageResolved?.(nextStage);
        await reloadDocuments();
        if (selectedResult === "amber") {
          setActionBanner("⚠ Corrections requested. Email sent to customer.");
        } else {
          setActionBanner("✗ Application rejected. Email sent to customer.");
        }
      }

      toast.success("Assessment result submitted.");
      setActiveTab("overview");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to submit assessment result.");
    } finally {
      setIsSubmittingAudit(false);
    }
  };

  const handleAddDocRequest = () => {
    if (!requestDocDescription.trim()) {
      toast.error("Enter what is needed for this document.");
      return;
    }
    setPendingDocRequests((prev) => [
      ...prev,
      { doc_type: requestDocType, description: requestDocDescription.trim() },
    ]);
    setRequestDocDescription("");
  };

  const handleRemoveDocRequest = (index: number) => {
    setPendingDocRequests((prev) => prev.filter((_, i) => i !== index));
  };

  const handleRequestDocuments = async () => {
    if (isRequestingDocs) return;
    const allRequests = [
      ...pendingDocRequests,
      ...(requestDocDescription.trim()
        ? [{ doc_type: requestDocType, description: requestDocDescription.trim() }]
        : []),
    ];
    if (!details?.reference_number || allRequests.length === 0) {
      toast.error("Add at least one document request before sending.");
      return;
    }

    try {
      setIsRequestingDocs(true);

      if (isEVisaCase) {
        if (!details?.id) {
          toast.error("Application id missing.");
          return;
        }

        const flaggedDocs = allRequests.map((r) => ({
          document_type: r.doc_type,
          document_name: toDocumentTypeLabel(r.doc_type),
          issue_reason: r.description,
          required_action: r.description,
          status: "needs_fix",
        }));

        const requestLines = allRequests.map((r) => `• ${toDocumentTypeLabel(r.doc_type)}: ${r.description}`).join("\n");

        await patchAdminApplication(details.id, {
          stage: "DOCUMENT_UPLOAD_PENDING",
          correction_cause: "customer_error",
          notes: `Correction requested:\n${requestLines}`,
          flagged_documents: flaggedDocs,
        });

        await sendAdminCustomerMessage({
          application_id: details.id,
          reference_number: details.reference_number,
          subject: `FlyOCI - Please re-upload documents for ${details.reference_number}`,
          description: `Please re-upload the following document(s):\n${requestLines}`,
        });

        setActionBanner("Correction requested. Customer asked to re-upload documents.");
        onStageResolved?.("DOCUMENT_UPLOAD_PENDING");
        toast.success(`Re-upload request sent for ${allRequests.length} document(s).`);
        setShowRequestDocs(false);
        setRequestDocDescription("");
        setPendingDocRequests([]);
        return;
      }

      if (isApostilleCase) {
        const apostilleFileNumber = String(details?.file_number || caseData?.id || "").trim();
        if (!apostilleFileNumber) {
          toast.error("Apostille file number missing.");
          return;
        }

        const flaggedDocs = allRequests.map((r) => ({
          document_type: r.doc_type,
          document_name: toDocumentTypeLabel(r.doc_type),
          issue_reason: r.description,
          required_action: r.description,
          status: "needs_fix",
        }));
        const requestLines = allRequests
          .map((r) => `• ${toDocumentTypeLabel(r.doc_type)}: ${r.description}`)
          .join("\n");
        const reviewNote = [apostilleReviewNote.trim(), `Correction requested:\n${requestLines}`]
          .filter(Boolean)
          .join("\n\n");

        await patchAdminApostilleCase(apostilleFileNumber, {
          application_status: "rejected",
          review_note: reviewNote,
          flagged_documents: flaggedDocs,
        });

        setActionBanner("Correction requested. Customer can re-upload from their application journey.");
        onStageResolved?.("DOCUMENTS_REQUIRED");
        toast.success(`Document request sent for ${allRequests.length} item(s).`);
        setShowRequestDocs(false);
        setRequestDocDescription("");
        setPendingDocRequests([]);
        return;
      }

      await submitAdminAuditResult({
        reference_number: details.reference_number,
        audit_result: "amber",
        overall_status: "needs_correction",
        auditor_notes: "",
        findings: allRequests.map((r) => ({
          document_type: r.doc_type,
          finding_description: r.description,
          required_action: r.description,
          priority: "medium",
        })),
      });
      setActionBanner("Request sent. Email dispatched to customer.");
      onStageResolved?.("DOCUMENTS_REQUIRED");
      toast.success(`Request sent for ${allRequests.length} document(s).`);
      setShowRequestDocs(false);
      setRequestDocDescription("");
      setPendingDocRequests([]);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to send request.");
    } finally {
      setIsRequestingDocs(false);
    }
  };

  const handleSendMessage = async () => {
    if (isSendingCustomerMessage) return;
    if (!details?.reference_number || !staffMessage.trim()) {
      toast.error("Message text is required.");
      return;
    }

    try {
      setIsSendingCustomerMessage(true);
      await sendAdminCustomerMessage({
        application_id: details.id,
        reference_number: details.reference_number,
        subject: `FlyOCI update for ${details.reference_number}`,
        description: staffMessage.trim(),
      });
      setActionBanner("Message sent to customer.");
      toast.success("Message sent to customer.");
      setStaffMessage("");
      setShowSendMessage(false);
      await reloadThreadMessages();
      setActiveTab("messages");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to send message.");
    } finally {
      setIsSendingCustomerMessage(false);
    }
  };

  const handleMoveStage = async () => {
    if (!details?.id) {
      toast.error("Application id missing.");
      return;
    }
    if (!targetStage) {
      toast.error("Select a stage first.");
      return;
    }
    if (!isCaseManager && !canPerformCurrentStep) {
      toast.error(stepLockMessage || "This step is not assigned to you.");
      return;
    }
    if (targetStage === effectiveStage) {
      toast.error("Select a different stage to move the case.");
      return;
    }

    try {
      await updateAdminApplicationStage(details.id, targetStage, {
        correctionCause: targetStage === "DOCUMENTS_REQUIRED" ? "customer_error" : undefined,
      });
      onStageResolved?.(targetStage);
      await refreshLiveDetails();
      setActionBanner(`Moved to ${toStageLabel(targetStage)}.`);
      toast.success(`Moved to ${toStageLabel(targetStage)}`);
      setShowMoveStage(false);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to move stage.");
    }
  };

  const handleUpdateStageStatus = async () => {
    if (!details?.id) {
      toast.error("Application id missing.");
      return;
    }
    if (!isCaseManager && !canPerformCurrentStep) {
      toast.error(stepLockMessage || "This step is not assigned to you.");
      return;
    }

    const statusStage = targetStage || effectiveStage;

    try {
      if (effectiveStage === "ASSESSMENT_PENDING" && statusStage === "ASSESSMENT_COMPLETED") {
        await updateAdminApplicationStage(details.id, "ASSESSMENT_COMPLETED");
        onStageResolved?.("ASSESSMENT_COMPLETED");
      } else {
        await patchAdminApplication(details.id, {
          stage: effectiveStage,
          mark_stage_completed: true,
        });
      }
      await refreshLiveDetails();
      setActionBanner(`${toStageLabel(effectiveStage)} — status updated.`);
      toast.success("Status updated.");
      setShowMoveStage(false);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to update status.");
    }
  };

  const handleReopenCase = async () => {
    if (!details?.id) {
      toast.error("Application id missing.");
      return;
    }

    try {
      await reopenAdminApplication(details.id);
      onStageResolved?.("ASSESSMENT_PENDING");
      setActionBanner("Case reopened and moved to Document Check Pending.");
      toast.success("Case reopened for Assessment Review.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to reopen case.");
    }
  };

  const handleReminder = async (type: "payment" | "upload") => {
    if (!details?.id) {
      toast.error("Application id missing.");
      return;
    }

    try {
      await sendAdminApplicationReminder(details.id, type);
      setActionBanner(type === "payment" ? "Reminder sent." : "Upload reminder sent.");
      toast.success(type === "payment" ? "Payment reminder sent." : "Upload reminder sent.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to send reminder.");
    }
  };

  const handleSaveNotes = async () => {
    if (!details?.id) return;
    try {
      await updateAdminApplicationNotes(details.id, auditorNotes);
      toast.success("Notes saved.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to save notes.");
    }
  };

  const handleSendInternalNote = async () => {
    if (!details?.id || isSendingInternalNote) return;
    if (!internalNoteDraft.trim()) {
      toast.error("Message text is required.");
      return;
    }
    if (!internalNoteRecipientId) {
      toast.error("Select who should receive this note.");
      return;
    }

    try {
      setIsSendingInternalNote(true);
      const recipientStaffId =
        internalNoteRecipientId === "all" ? "all" : Number(internalNoteRecipientId);
      const created = await sendAdminApplicationInternalMessage(details.id, {
        message_text: internalNoteDraft.trim(),
        recipient_staff_id: recipientStaffId,
      });
      setInternalMessages((prev) => [created, ...prev]);
      setInternalNoteDraft("");
      toast.success("Internal note sent.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to send internal note.");
    } finally {
      setIsSendingInternalNote(false);
    }
  };

  const handleSaveApostille = async () => {
    const fileNumber = String(caseData?.id || "").trim();
    if (!fileNumber) {
      toast.error("Apostille file number is missing.");
      return;
    }

    setIsSavingApostille(true);
    try {
      const body: Record<string, unknown> = {
        review_note: apostilleReviewNote.trim(),
      };
      if (apostilleQuotedFee.trim()) {
        body.quoted_fee = apostilleQuotedFee.trim();
      }

      const updated = await patchAdminApostilleCase(fileNumber, body);
      if (updated.quoted_fee != null) {
        setApostilleQuotedFee(String(updated.quoted_fee));
      }
      if (typeof updated.review_note === "string") {
        setApostilleReviewNote(updated.review_note);
      }
      if (apostilleQuotedFee.trim() || updated.quoted_fee != null) {
        if (isApplicationFullyPaid(details || {})) {
          onStageResolved?.(stageAfterPayment(details?.stage || caseData?.stage, Number(details?.document_count || 0) > 0));
          setActionBanner("Quoted fee saved. Payment already confirmed — stage left after payment.");
        } else {
          onStageResolved?.("PAYMENT_PENDING");
          setActionBanner("Quoted fee saved. Case moved to Payment Pending.");
        }
      } else {
        setActionBanner("Apostille details saved.");
      }
      toast.success("Apostille details updated.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to save apostille details.");
    } finally {
      setIsSavingApostille(false);
    }
  };

  const caseDetails = liveDetails || details;
  const assignedStaffId = caseDetails?.assigned_staff_id ?? null;
  const assignedStaffLabel =
    caseDetails?.assigned_staff != null && String(caseDetails.assigned_staff).trim()
      ? String(caseDetails.assigned_staff)
      : "Unassigned";
  const ownsCurrentStepTask = assignedStaffId != null && staffIdsMatch(assignedStaffId, adminUser?.id);
  // Unassigned steps are open for any staff who can open the case. Only block when
  // someone else already owns the step.
  const canPerformCurrentStep = isCaseManager || assignedStaffId == null || ownsCurrentStepTask;
  const stepLockMessage = canPerformCurrentStep
    ? ""
    : `This step is assigned to ${assignedStaffLabel}. You can view the case but cannot complete this step.`;

  const allChecklistComplete = useMemo(
    () => FORM_CHECKLIST_KEYS.every((key) => Boolean(formChecklist[key])),
    [formChecklist],
  );

  const staffStageMoveDisabled = useMemo(() => {
    if (!getStaffStageFlow(effectiveStage, details ?? null)) return null;
    if (isStaffStageResting(details ?? null, effectiveStage)) return null;

    if (effectiveStage === "FORM_FILLING") {
      if (!allChecklistComplete) {
        return { disabled: true, reason: "Complete all checklist items first" };
      }
    }
    if (effectiveStage === "READY_FOR_SUBMISSION") {
      const valid = Boolean(submissionGovRef.trim()) && /^\d{4}-\d{2}-\d{2}$/.test(submissionDate);
      if (!valid) {
        return { disabled: true, reason: "Enter government reference and submission date first" };
      }
    }
    if (effectiveStage === "SUBMITTED") {
      const valid = Boolean(decisionDate) && /^\d{4}-\d{2}-\d{2}$/.test(decisionDate);
      if (!valid) {
        return { disabled: true, reason: "Enter decision date first" };
      }
    }

    return { disabled: false, reason: undefined as string | undefined };
  }, [
    allChecklistComplete,
    decisionDate,
    effectiveStage,
    submissionDate,
    submissionGovRef,
    details,
  ]);

  const refreshLiveDetails = async () => {
    if (!details?.id) return;
    try {
      const updated = await getAdminApplicationDetails(details.id);
      setLiveDetails(updated);
    } catch {
      // Keep the current view if refresh fails.
    }
  };

  const handleMoveToAuditReview = async () => {
    if (!details?.id) return;
    try {
      await updateAdminApplicationStage(details.id, "ASSESSMENT_PENDING");
      onStageResolved?.("ASSESSMENT_PENDING");
      setActionBanner("Moved to Assessment Review.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to move stage.");
    }
  };

  const handleSendBackToForm = async () => {
    if (!details?.id) return;
    if (!canPerformCurrentStep) {
      toast.error(stepLockMessage);
      return;
    }
    try {
      await patchAdminApplication(details.id, {
        stage: "FORM_FILLING",
        notes: reviewSendBackReason.trim(),
      });
      await refreshLiveDetails();
      onStageResolved?.("FORM_FILLING");
      setActionBanner("Sent back to Form Filling.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to send back.");
    }
  };

  const handleMoveToCompletedStage = async () => {
    if (!details?.id) return;
    if (!canPerformCurrentStep) {
      toast.error(stepLockMessage);
      return;
    }

    const flow = getStaffStageFlow(effectiveStage, details);
    if (!flow) return;

    if (staffStageMoveDisabled?.disabled) {
      toast.error(staffStageMoveDisabled.reason || "Complete required fields first.");
      return;
    }

    const nextStage = flow.resolveNextStage({
      details,
      effectiveStage,
      hasDocuments: panelDocuments.length > 0,
    });

    if (!nextStage) {
      toast.error("Unable to determine next stage. Please complete required fields first.");
      return;
    }

    if (nextStage === "DELIVERED") {
      setShowDeliverConfirmModal(true);
      return;
    }

    try {
      if (effectiveStage === "FORM_FILLING") {
        const checklistSummary = Object.entries(formChecklist)
          .map(([key, value]) => `${key}:${value ? "yes" : "no"}`)
          .join(", ");
        await patchAdminApplication(details.id, {
          stage: nextStage,
          auto_advanced: true,
          notes: `${auditorNotes.trim()}\nChecklist: ${checklistSummary}`.trim(),
        });
      } else if (effectiveStage === "READY_FOR_SUBMISSION") {
        const formattedDate = submissionDate.includes("T")
          ? submissionDate
          : `${submissionDate}T09:00:00`;
        await patchAdminApplication(details.id, {
          stage: nextStage,
          auto_advanced: true,
          submission_date: formattedDate,
          notes: `Submitted. Govt ref: ${submissionGovRef.trim()}`,
        });
      } else {
        await patchAdminApplication(details.id, {
          stage: nextStage,
          auto_advanced: true,
        });
      }
      onStageResolved?.(nextStage);
      await refreshLiveDetails();
      toast.success(`Advanced to ${toStageLabel(nextStage)}`);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to advance stage.");
    }
  };

  const executeDeliverCase = async () => {
    if (!details?.id) return;
    setIsDelivering(true);
    try {
      const notesLine = decisionReference.trim()
        ? `Decision ref: ${decisionReference.trim()}`
        : "Decision recorded.";
      await patchAdminApplication(details.id, {
        stage: "DELIVERED",
        auto_advanced: true,
        approval_date: `${decisionDate}T09:00:00`,
        completion_date: `${decisionDate}T09:00:00`,
        notes: notesLine,
      });
      setShowDeliverConfirmModal(false);
      onStageResolved?.("DELIVERED");
      await refreshLiveDetails();
      toast.success("Case marked as DELIVERED and completed.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to deliver case.");
    } finally {
      setIsDelivering(false);
    }
  };

  if (!isOpen) return null;

  const addChargeModal =
    showAddChargeModal && typeof document !== "undefined"
      ? createPortal(
          <div
            className="fixed inset-0 z-[200] flex items-center justify-center bg-black/45 p-4"
            onClick={() => {
              setShowAddChargeModal(false);
              setChargeDescription("");
              setChargeAmount("");
            }}
          >
            <div
              className="w-full max-w-md rounded-2xl border border-[#D9E1EA] bg-white p-5 shadow-xl space-y-4"
              onClick={(event) => event.stopPropagation()}
            >
              <h3 className="text-base font-semibold text-[#102A43]">Add miscellaneous charge</h3>
              <p className="text-xs text-[#627D98] leading-relaxed">
                Saved as a draft first, or email the customer a dashboard payment link right away. Amount is fixed — the customer cannot change it.
              </p>
              <label className="block text-xs font-semibold text-[#627D98]">
                What is this charge for?
                <span className="font-normal text-[#9AA5B1]"> (shown to the customer)</span>
                <input
                  value={chargeDescription}
                  onChange={(e) => setChargeDescription(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-[#D9E1EA] px-3 py-2 text-sm text-[#102A43]"
                  placeholder="e.g. Extra courier fee"
                  autoFocus
                />
              </label>
              <label className="block text-xs font-semibold text-[#627D98]">
                Amount (GBP)
                <input
                  type="number"
                  min="0.01"
                  step="0.01"
                  value={chargeAmount}
                  onChange={(e) => setChargeAmount(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-[#D9E1EA] px-3 py-2 text-sm text-[#102A43]"
                  placeholder="25.00"
                />
              </label>
              <div className="flex flex-wrap justify-end gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setShowAddChargeModal(false);
                    setChargeDescription("");
                    setChargeAmount("");
                  }}
                  className="rounded-lg border border-[#D9E1EA] px-3 py-2 text-xs font-semibold text-[#486581]"
                >
                  Close
                </button>
                <button
                  type="button"
                  disabled={chargeBusy}
                  onClick={() => void handleCreateMiscCharge(false)}
                  className="rounded-lg border border-[#D9E1EA] bg-white px-3 py-2 text-xs font-semibold text-[#334E68] disabled:opacity-50"
                >
                  {chargeBusy ? "Saving…" : "Save as draft"}
                </button>
                <button
                  type="button"
                  disabled={chargeBusy}
                  onClick={() => void handleCreateMiscCharge(true)}
                  className="rounded-lg bg-[#0B69B7] px-3 py-2 text-xs font-semibold text-white disabled:opacity-50"
                >
                  {chargeBusy ? "Sending…" : "Save & email payment link"}
                </button>
              </div>
            </div>
          </div>,
          document.body,
        )
      : null;

  const panel = (
    <div
        className={cn(
          // fixed + portal: cover the viewport even when the page scroll container is scrolled
          // (absolute inset-0 was opening above the fold — looked like “nothing opens” on Workload).
          "fixed inset-0 z-[100] bg-white overflow-y-auto flex flex-col transform transition-transform duration-300 ease-in-out",
          isOpen ? "translate-y-0" : "translate-y-full"
        )}
      >
        <div className="flex items-center justify-between px-6 py-3 border-b border-[#D9E1EA] bg-white gap-6 flex-wrap shrink-0">
          <div className="flex items-center gap-3 flex-wrap flex-1 min-w-0">
            <button
              onClick={onClose}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] border border-[#D9E1EA] text-sm font-semibold text-[#486581] hover:text-[#102A43] shrink-0"
            >
              <svg xmlns="http://www.w3.org/2000/svg" className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M15 19l-7-7 7-7" />
              </svg>
              Back
            </button>

            <div className="h-5 w-px bg-[#E5EAF0] shrink-0" />
            <p className="text-sm font-bold text-[#102A43] shrink-0">{caseData?.id || "Case"}</p>
            <span className="text-[#D9E1EA]">·</span>
            <p className="text-sm text-[#486581] truncate">{caseData?.customer || "—"}</p>
            <span className="text-[#D9E1EA]">·</span>
            <span className="text-xs font-medium px-2 py-0.5 rounded-full bg-[#33A1FD]/10 text-[#0B69B7] shrink-0">{caseData?.serviceType || "—"}</span>
            {(caseData?.isExpress || details?.is_express || isExpressOrUrgentPlan(details?.fee_plan_code)) ? (
              <>
                <span className="text-[#D9E1EA]">·</span>
                <span className="inline-flex items-center gap-1 text-xs font-bold px-2 py-0.5 rounded-full bg-[#FFF7ED] text-[#C2410C] border border-[#C2410C]/40 shrink-0 uppercase tracking-wide">
                  Express
                </span>
              </>
            ) : null}
            <span className="text-[#D9E1EA]">·</span>
            <span className="text-xs font-semibold text-[#486581] shrink-0">{staffCaseStatusLabel}</span>
            <span className={cn("text-xs font-semibold shrink-0", caseData?.slaBreached ? "text-[#B42318]" : "text-[#006F57]")}>
              SLA {formatSlaTimerDate(
                (caseData as PipelineCase & { applicationDate?: string; createdAt?: string })?.applicationDate,
                details?.application_date,
                details?.created_at,
                (caseData as PipelineCase & { createdAt?: string })?.createdAt,
              )}
            </span>
          </div>
        </div>

        <div className="shrink-0 border-b border-[#E5EAF0] bg-white px-6 py-2">
          <div className="inline-flex rounded-lg border border-[#D9E1EA] bg-[#F8FAFC] p-1">
            {(["overview", "messages", "audit", "documents", "charges"] as const).map((tab) => (
              <button
                key={tab}
                onClick={() => setActiveTab(tab)}
                className={cn(
                  "px-3 py-1.5 text-xs font-semibold rounded-md transition-colors uppercase inline-flex items-center gap-1.5",
                  activeTab === tab ? "bg-white text-[#102A43] shadow-sm" : "text-[#627D98] hover:text-[#334E68]"
                )}
              >
                {tab === "audit" ? "assessment" : tab}
                {tab === "messages" && (threadUnreadCount > 0 || customerMessageTimeline.some((m) => m.sender === "customer") || internalMessages.length > 0) ? (
                  <span className="inline-flex min-w-[16px] h-4 items-center justify-center rounded-full bg-[#0B69B7] px-1 text-[10px] font-bold text-white">
                    {threadUnreadCount > 0
                      ? threadUnreadCount
                      : Math.max(
                          customerMessageTimeline.filter((m) => m.sender === "customer").length,
                          internalMessages.length,
                        )}
                  </span>
                ) : null}
                {tab === "charges" && miscCharges.filter((c) => c.status === "draft" || c.status === "sent").length > 0 ? (
                  <span className="inline-flex min-w-[16px] h-4 items-center justify-center rounded-full bg-amber-500 px-1 text-[10px] font-bold text-white">
                    {miscCharges.filter((c) => c.status === "draft" || c.status === "sent").length}
                  </span>
                ) : null}
              </button>
            ))}
          </div>
        </div>

        <div>
          <div className="flex flex-col w-full">
            <div className="px-5 pb-3 space-y-4">
              {activeTab === "overview" && (
                <>
                  <div className="bg-white rounded-[12px] border border-[#E5EAF0] p-3">
                    <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-2">Case Details</h3>
                    {detailsLoading && <p className="text-sm text-[#486581]">Loading full details...</p>}
                    {!detailsLoading && detailsError && <p className="text-sm text-[#B42318]">{detailsError}</p>}
                    {!detailsLoading && !detailsError && (
                      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-2">
                        {[
                          ["Reference", details?.reference_number || caseData?.id || "-"],
                          ["Customer", details?.customer_name || caseData?.customer || "-"],
                          ["Service", details?.service_name || details?.service_type || caseData?.serviceType || "-"],
                          [
                            "Fee plan",
                            caseData?.isExpress || details?.is_express || isExpressOrUrgentPlan(details?.fee_plan_code)
                              ? "Express"
                              : "Standard",
                          ],
                          ["Status", staffCaseStatusLabel],
                          ["Payment status", paymentStatusLabel],
                          ["SLA timer", formatSlaTimerDate(
                            caseData?.applicationDate,
                            details?.application_date,
                            details?.created_at,
                            (caseData as (PipelineCase & { createdAt?: string }) | null)?.createdAt,
                          )],
                          ["Assigned staff", assignedStaffLabel],
                          ["Created date", details?.created_at ? new Date(details.created_at).toLocaleString() : "-"],
                          ["Your work", staffCaseStatusLabel],
                          ["Track", caseData?.slaBreached ? "Overdue" : "On track"],
                        ].map(([label, value]) => (
                          <div
                            key={label}
                            className={`min-w-0 rounded-md border px-2.5 py-1.5 ${
                              label === "Fee plan" && value === "Express"
                                ? "border-[#C2410C]/40 bg-[#FFF7ED]"
                                : "border-[#E5EAF0] bg-[#F8FAFC]"
                            }`}
                          >
                            <p className="text-[10px] font-semibold text-[#9AA5B4] uppercase tracking-wide">{label}</p>
                            <p
                              title={String(value || "")}
                              className={`truncate text-sm font-medium ${
                                label === "Fee plan" && value === "Express" ? "text-[#C2410C] font-bold" : "text-[#102A43]"
                              }`}
                            >
                              {label === "Track" ? (
                                <span className={cn(
                                  "text-[11px] font-semibold px-2 py-0.5 rounded-full",
                                  value === "Overdue" ? "bg-[#FEF2F2] text-[#B42318]" : "bg-[#ECFDF5] text-[#006F57]"
                                )}>{value}</span>
                              ) : label === "Your work" ? (
                                <span className="line-clamp-2 text-[11px] leading-tight whitespace-normal">{value}</span>
                              ) : (
                                value
                              )}
                            </p>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

 

                  {warnings.length > 0 ? (
                    <div
                      className={cn(
                        "grid gap-3",
                        effectiveStage === "DOCUMENT_UPLOAD_PENDING" ? "grid-cols-1 sm:grid-cols-2" : "grid-cols-1",
                      )}
                    >
                      <SlideOverWarningsCard warnings={warnings} />
                      {effectiveStage === "DOCUMENT_UPLOAD_PENDING" ? (
                        <DocumentUploadPendingBanner
                          findingDocumentTypes={findingDocumentTypes}
                          documents={latestdocuments}
                          onReminder={() => {
                            void handleReminder("upload");
                          }}
                        />
                      ) : null}
                    </div>
                  ) : null}

                  {actionBanner && (
                    <div className="rounded-lg border border-[#B7D7F7] bg-[#EFF7FF] px-3 py-2 text-sm text-[#0B69B7]">{actionBanner}</div>
                  )}
                </>
              )}

              {activeTab === "messages" && (
                <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                  <div className="bg-white p-4 rounded-xl border border-blue-200 flex flex-col min-h-[320px]">
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider">Messages</h3>
                      <p className="text-[10px] text-[#627D98]">Customer ↔ FlyOCI</p>
                    </div>

                    <div className="mt-3 flex-1 max-h-[min(48vh,380px)] space-y-3 overflow-y-auto pr-0.5">
                      {customerMessageTimeline.length > 0 ? (
                        customerMessageTimeline.map((message, index) => (
                          <div
                            key={`${message.createdAt}-${message.sender}-${message.message.slice(0, 24)}-${index}`}
                            className={cn(
                              "rounded-lg border p-3",
                              message.sender === "customer"
                                ? "border-[#B7D7F7] bg-[#EFF7FF]"
                                : "border-[#D9E1EA] bg-[#F8FAFC]",
                            )}
                          >
                            <div className="flex items-start justify-between gap-2">
                              <div>
                                <p className="text-xs font-semibold text-[#102A43]">{message.subject}</p>
                                <p className="text-[10px] text-[#627D98] mt-1">
                                  {message.createdAt ? new Date(message.createdAt).toLocaleString() : "Date unknown"}
                                </p>
                              </div>
                              <span
                                className={cn(
                                  "text-[10px] font-semibold px-2 py-0.5 rounded-full border",
                                  message.sender === "customer"
                                    ? "bg-white text-[#0B69B7] border-[#B7D7F7]"
                                    : "bg-white text-[#486581] border-[#D9E1EA]",
                                )}
                              >
                                {message.sender === "customer" ? "Customer" : "FlyOCI"}
                              </span>
                            </div>
                            <p className="mt-2 text-sm text-[#334E68] whitespace-pre-wrap">{message.message}</p>
                          </div>
                        ))
                      ) : (
                        <p className="text-sm text-[#9AA5B4] text-center py-6">No messages yet.</p>
                      )}
                    </div>

                    <div className="mt-3 space-y-2 border-t border-[#E5EAF0] pt-3">
                      <p className="text-[11px] font-semibold text-[#486581] uppercase tracking-wide">Reply to customer</p>
                      <textarea
                        value={staffMessage}
                        onChange={(event) => setStaffMessage(event.target.value)}
                        placeholder="Type your reply to the customer…"
                        className="w-full min-h-[72px] rounded-[10px] border border-[#D9E1EA] px-3 py-2 text-sm"
                      />
                      <button
                        type="button"
                        onClick={() => {
                          void handleSendMessage();
                        }}
                        disabled={isSendingCustomerMessage || !staffMessage.trim() || !details?.reference_number}
                        className="inline-flex items-center gap-1.5 rounded-[10px] bg-[#0B69B7] text-white px-3 py-2 text-xs font-semibold hover:bg-[#095a9c] disabled:opacity-50"
                      >
                        <Send className="w-3.5 h-3.5" />
                        {isSendingCustomerMessage ? "Sending…" : "Send to customer"}
                      </button>
                    </div>
                  </div>

                  <div className="bg-white p-4 rounded-xl border border-[#D9E1EA] flex flex-col min-h-[320px]">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider">Team chat</h3>
                        <p className="mt-0.5 text-[11px] text-[#627D98]">
                          Private notes on this case. Your messages appear on the right.
                        </p>
                      </div>
                      <span className="inline-flex items-center gap-1 rounded-full border border-[#D9E1EA] bg-[#F8FAFC] px-2 py-0.5 text-[10px] font-semibold text-[#486581]">
                        <MessageSquare className="h-3 w-3" />
                        {internalMessages.length}
                      </span>
                    </div>

                    <div className="mt-3 flex-1 max-h-[min(48vh,380px)] overflow-y-auto rounded-[12px] border border-[#EEF2F6] bg-[#F5F7FA] px-3 py-3 space-y-3">
                      {isLoadingInternalMessages ? (
                        <p className="text-sm text-[#627D98]">Loading notes…</p>
                      ) : internalThread.length === 0 ? (
                        <p className="text-sm text-[#9AA5B4] text-center py-6">
                          No team notes yet. Need help requests and replies show up here.
                        </p>
                      ) : (
                        internalThread.map((message) => {
                          const mine = Number(message.sender_id) === Number(adminUser?.id);
                          const toMe = Number(message.recipient_id) === Number(adminUser?.id);
                          const { isNeedHelp, body } = parseInternalNoteText(message.message_text);
                          const fromLabel = mine ? "You" : message.sender_name || "Staff";
                          const toLabel =
                            message.recipient_name === "All team"
                              ? "Everyone"
                              : toMe
                                ? "You"
                                : message.recipient_name || "Team";
                          return (
                            <div
                              key={message.id}
                              className={cn("flex w-full", mine ? "justify-end" : "justify-start")}
                            >
                              <div
                                className={cn(
                                  "max-w-[92%] rounded-[14px] px-3 py-2.5 shadow-sm",
                                  mine
                                    ? "bg-[#009877] text-white rounded-br-md"
                                    : isNeedHelp
                                      ? "bg-white border border-[#F6C177] text-[#102A43] rounded-bl-md"
                                      : "bg-white border border-[#D9E1EA] text-[#102A43] rounded-bl-md",
                                )}
                              >
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <p
                                    className={cn(
                                      "text-[11px] font-semibold",
                                      mine ? "text-white/90" : "text-[#486581]",
                                    )}
                                  >
                                    {fromLabel}
                                    <span className={mine ? "text-white/70" : "text-[#829AB1]"}> → {toLabel}</span>
                                  </p>
                                  {isNeedHelp ? (
                                    <span className="rounded-full bg-[#FFF4E5] px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wide text-[#9C4F17]">
                                      Need help
                                    </span>
                                  ) : null}
                                </div>
                                <p
                                  className={cn(
                                    "mt-1 text-sm whitespace-pre-wrap leading-relaxed",
                                    mine ? "text-white" : "text-[#334E68]",
                                  )}
                                >
                                  {body}
                                </p>
                                <p
                                  className={cn(
                                    "mt-1.5 text-[10px]",
                                    mine ? "text-white/70 text-right" : "text-[#829AB1]",
                                  )}
                                >
                                  {formatInternalNoteTime(message.created_at)}
                                </p>
                              </div>
                            </div>
                          );
                        })
                      )}
                    </div>

                    <div className="mt-3 space-y-2 border-t border-[#E5EAF0] pt-3">
                      <InternalNoteRecipientSearch
                        staffRecipients={staffRecipients}
                        allowAllTeam={canSendToAllTeam}
                        value={internalNoteRecipientId}
                        onChange={setInternalNoteRecipientId}
                      />
                      <textarea
                        value={internalNoteDraft}
                        onChange={(event) => setInternalNoteDraft(event.target.value)}
                        placeholder="Type your reply…"
                        className="w-full min-h-[72px] rounded-[10px] border border-[#D9E1EA] px-3 py-2 text-sm"
                      />
                      <button
                        type="button"
                        onClick={() => {
                          void handleSendInternalNote();
                        }}
                        disabled={isSendingInternalNote || !internalNoteDraft.trim() || !internalNoteRecipientId}
                        className="inline-flex items-center gap-1.5 rounded-[10px] bg-[#009877] text-white px-3 py-2 text-xs font-semibold hover:bg-[#007B61] disabled:opacity-50"
                      >
                        <Send className="w-3.5 h-3.5" />
                        {isSendingInternalNote ? "Sending…" : "Send reply"}
                      </button>
                    </div>
                  </div>
                </div>
              )}

              {activeTab === "audit" && isAuditPending && String(details?.audit_result || "").toLowerCase() === "green" && !stageResting && (
                <div className="space-y-4">
                  <div className="bg-white p-4 rounded-xl border border-emerald-200 space-y-3">
                    <h3 className="text-xs font-bold text-emerald-700 uppercase tracking-wider">Assessment Passed</h3>
                    <p className="text-sm text-[#334E68]">Result saved. Click the button below when ready.</p>
                  </div>
                </div>
              )}

              {activeTab === "audit" && (isAuditPending && String(details?.audit_result || "").toLowerCase() !== "green") && (
            <div className="space-y-4">
              <div className="bg-white p-4 rounded-xl border border-blue-200 space-y-3">
                <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider">Assessment Review</h3>
                {auditTabDocuments.map((document) => (
                  <div key={document.id} className="rounded-lg border border-[#D9E1EA] bg-[#F8FAFC] p-3">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <p className="text-sm font-semibold text-[#102A43]">{toDocumentTypeLabel(document.document_type)}</p>
                        <p className="text-xs text-[#627D98]">{document.original_filename || toDocumentDisplayTitle(document)}</p>
                        <p className="text-xs text-[#627D98]">{document.upload_date ? new Date(document.upload_date).toLocaleString() : "-"}</p>
                      </div>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => {
                            void openDocumentFile(document, false);
                          }}
                          className="text-xs px-2 py-1 rounded border border-[#D9E1EA] bg-white text-[#334E68]"
                        >
                          View
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            void openDocumentFile(document, true);
                          }}
                          className="inline-flex items-center gap-1 text-xs px-2 py-1 rounded border border-[#D9E1EA] bg-white text-[#334E68]"
                        >
                          <Download className="w-3.5 h-3.5" />
                          Download
                        </button>
                        <span
                          className={`text-[11px] px-2 py-0.5 rounded-full border uppercase ${
                            typeof document.id === "number" && viewedDocumentIds.has(document.id)
                              ? "bg-emerald-50 border-emerald-200 text-emerald-800"
                              : "bg-white border-[#D9E1EA] text-[#627D98]"
                          }`}
                        >
                          {typeof document.id === "number" && viewedDocumentIds.has(document.id)
                            ? "Viewed"
                            : document.verification_status || "pending"}
                        </span>
                      </div>
                    </div>
                  </div>
                ))}

                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <h4 className="text-xs font-bold text-slate-500 uppercase tracking-wider">Findings</h4>
                    <button onClick={addFinding} className="text-xs px-2.5 py-1 rounded border border-[#D9E1EA] bg-white text-[#334E68]">
                      + Add Finding
                    </button>
                  </div>
                  {findings.map((finding, index) => (
                    <div key={`${index}-${finding.document_type}`} className="rounded-lg border border-[#D9E1EA] p-3 bg-[#F8FAFC] space-y-2">
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                        <select
                          value={finding.document_type}
                          onChange={(event) => updateFinding(index, { document_type: event.target.value })}
                          className="rounded border border-[#D9E1EA] px-2 py-1.5 text-xs"
                        >
                          <option value="">Select document type</option>
                          {findingDocumentTypes.map((type) => (
                            <option key={type} value={type}>
                              {toDocumentTypeLabel(type)}
                            </option>
                          ))}
                        </select>
                        <select
                          value={finding.priority}
                          onChange={(event) => updateFinding(index, { priority: event.target.value as AdminAuditFindingInput["priority"] })}
                          className="rounded border border-[#D9E1EA] px-2 py-1.5 text-xs"
                        >
                          <option value="high">high</option>
                          <option value="medium">medium</option>
                          <option value="low">low</option>
                        </select>
                      </div>
                      <input
                        value={finding.finding_description}
                        onChange={(event) => updateFinding(index, { finding_description: event.target.value })}
                        placeholder="Issue description"
                        className="w-full rounded border border-[#D9E1EA] px-2 py-1.5 text-xs"
                      />
                      <input
                        value={finding.required_action}
                        onChange={(event) => updateFinding(index, { required_action: event.target.value })}
                        placeholder="Required action"
                        className="w-full rounded border border-[#D9E1EA] px-2 py-1.5 text-xs"
                      />
                      <button onClick={() => removeFinding(index)} className="text-xs px-2 py-1 rounded border border-[#E5EAF0] bg-white text-[#B42318]">
                        Remove
                      </button>
                    </div>
                  ))}
                </div>

                <textarea
                  value={auditorNotes}
                  onChange={(event) => setAuditorNotes(event.target.value)}
                  placeholder="Assessment notes"
                  className="w-full min-h-[96px] rounded-lg border border-[#D9E1EA] px-3 py-2 text-sm text-[#102A43]"
                />

                <label className="flex items-start gap-2 rounded-lg border border-[#D9E1EA] bg-[#F8FAFC] px-3 py-2.5 cursor-pointer">
                  <input
                    type="checkbox"
                    className="mt-0.5 h-4 w-4 rounded border-[#D9E1EA] text-[#009877] focus:ring-[#009877]"
                    checked={allDocsViewedConfirmed}
                    onChange={(event) => tryConfirmAllDocumentsViewed(event.target.checked)}
                  />
                  <span className="text-sm text-[#102A43]">
                    I have viewed all documents
                    <span className="block text-xs text-[#627D98] mt-0.5">
                      Pass, Minor issues and Reject stay locked until this is confirmed.
                    </span>
                  </span>
                </label>

                <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
                  <button
                    type="button"
                    disabled={isSubmittingAudit || !allDocsViewedConfirmed}
                    onClick={() => { void handleSubmitAudit("green"); }}
                    className="text-xs px-3 py-2 rounded-lg bg-[#009877] text-white font-semibold disabled:opacity-40 disabled:cursor-not-allowed"
                  >
                    ✓ PASS
                  </button>
                  <button
                    type="button"
                    disabled={isSubmittingAudit || !allDocsViewedConfirmed}
                    onClick={() => { void handleSubmitAudit("amber"); }}
                    className="text-xs px-3 py-2 rounded-lg bg-[#B87333] text-white font-semibold disabled:opacity-40 disabled:cursor-not-allowed"
                  >
                    ⚠ MINOR ISSUES
                  </button>
                  <button
                    type="button"
                    disabled={isSubmittingAudit || !allDocsViewedConfirmed}
                    onClick={() => { void handleSubmitAudit("red"); }}
                    className="text-xs px-3 py-2 rounded-lg bg-[#B42318] text-white font-semibold disabled:opacity-40 disabled:cursor-not-allowed"
                  >
                    ✗ REJECT
                  </button>
                </div>
              </div>
            </div>
          )}

              {activeTab === "audit" && isDocumentsRequired && isAmberCorrection && (
            <div className="space-y-4">
              <div className="bg-white p-4 rounded-xl border border-blue-200 space-y-3">
                <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider">Re-review After Corrections</h3>
                <p className="text-sm text-[#334E68]">Customer corrections received. Review updated documents on the Assessment tab workflow in overview.</p>
              </div>
            </div>
          )}

              {activeTab === "documents" && (
              <div className="bg-white p-4 rounded-xl border border-blue-200">
              <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-3">Documents</h3>
              {documentsLoading && <p className="text-sm text-[#486581]">Loading documents...</p>}
              {!documentsLoading && documentsError && !(isApostilleCase && apostilleDocuments.length > 0) && <p className="text-sm text-[#B42318]">{documentsError}</p>}
              {!documentsLoading && latestdocuments.length === 0 && (!isApostilleCase || apostilleDocuments.length === 0) && !documentsError && (
                <p className="text-sm text-[#627D98]">No uploaded documents available.</p>
              )}
              {!documentsLoading && !documentsError && latestdocuments.length > 0 && (
                <div className="space-y-2">
                  {latestdocuments.map((document) => (
                    <div key={document.id} className="rounded-lg border border-[#D9E1EA] bg-[#F8FAFC] p-3">
                      <div className="flex items-start justify-between gap-3">
                        <div>
                          {(() => {
                            const evisaMeta = evisaUploadedMetaById.get(document.id);
                            const isRequestedDoc = Boolean(evisaMeta?.isRequested);
                            const isReuploadDoc = Boolean(evisaMeta?.isReupload || correctedDocumentIds.has(document.id));
                            return (
                              <div className="mb-1 flex flex-wrap items-center gap-1.5">
                                {isRequestedDoc ? (
                                  <span className="inline-flex text-[10px] px-2 py-0.5 rounded-full bg-[#FFF4E5] border border-[#FCD9B0] text-[#9C4F17] uppercase">
                                    Requested by Admin
                                  </span>
                                ) : null}
                                {isReuploadDoc ? (
                                  <span className="inline-flex text-[10px] px-2 py-0.5 rounded-full bg-[#ECFFF1] border border-[#B8E6C2] text-[#1F6B35] uppercase">
                                    Re-uploaded
                                  </span>
                                ) : null}
                              </div>
                            );
                          })()}
                          {(() => {
                            const evisaMeta = evisaUploadedMetaById.get(document.id);
                            const typeLabel = toDocumentTypeLabel(evisaMeta?.displayType || document.document_type);
                            const title = evisaMeta?.displayName || toDocumentDisplayTitle(document);
                            const fileLabel = evisaMeta?.originalFilename || document.original_filename || document.stored_filename || "";
                            return (
                              <>
                                <p className="text-sm font-semibold text-[#102A43]">{title}</p>
                                <p className="text-xs text-[#627D98]">Type: {typeLabel}</p>
                                {fileLabel && fileLabel !== title ? (
                                  <p className="text-xs text-[#627D98]">File: {fileLabel}</p>
                                ) : null}
                              </>
                            );
                          })()}
                          <p className="text-xs text-[#627D98]">Uploaded: {document.upload_date ? new Date(document.upload_date).toLocaleString() : "-"}</p>
                          {correctedDocumentIds.has(document.id) ? (
                            <span className="mt-1 inline-flex text-[10px] px-2 py-0.5 rounded-full bg-[#ECFFF1] border border-[#B8E6C2] text-[#1F6B35] uppercase">
                              Corrected Upload
                            </span>
                          ) : null}
                        </div>
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => {
                              void openDocumentFile(document, false);
                            }}
                            className="text-xs px-2 py-1 rounded border border-[#D9E1EA] bg-white text-[#334E68]"
                          >
                            View
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              void openDocumentFile(document, true);
                            }}
                            className="inline-flex items-center gap-1 text-xs px-2 py-1 rounded border border-[#D9E1EA] bg-white text-[#334E68]"
                          >
                            <Download className="w-3.5 h-3.5" />
                            Download
                          </button>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
              {!documentsLoading && latestdocuments.length === 0 && isApostilleCase && (() => {
                if (apostilleDocuments.length === 0) {
                  return null;
                }
                return (
                  <div className="space-y-2">
                    {apostilleDocuments.map((document) => {
                      const docLabel = toApostilleDocumentLabel(document);
                      const typeLabel = toDocumentTypeLabel(document.document_type || "other");
                      const statusLabel = (document.verification_status || "pending").replace(/_/g, " ");
                      return (
                      <div key={`apostille-doc-${document.id}`} className="rounded-lg border border-[#D9E1EA] bg-[#F8FAFC] p-3">
                        <div className="flex items-center justify-between gap-3">
                          <div className="min-w-0">
                            <p className="text-sm font-semibold text-[#102A43] truncate">{docLabel}</p>
                            <p className="text-xs text-[#627D98]">
                              {typeLabel !== docLabel ? `${typeLabel} · ` : ""}
                              Status: {statusLabel}
                            </p>
                          </div>
                          <button
                            type="button"
                            onClick={async () => {
                              try {
                                const blob = await downloadAdminApostilleDocumentBlob(document.id);
                                const url = URL.createObjectURL(blob);
                                const link = window.document.createElement("a");
                                link.href = url;
                                link.download = (document.original_filename || document.document_name || `apostille-document-${document.id}`).trim();
                                link.style.display = "none";
                                window.document.body.appendChild(link);
                                link.click();
                                link.remove();
                                window.setTimeout(() => URL.revokeObjectURL(url), 60000);
                              } catch (error) {
                                toast.error(error instanceof Error ? error.message : "Download failed");
                              }
                            }}
                            className="inline-flex items-center gap-1 text-xs px-2 py-1 rounded border border-[#D9E1EA] bg-white text-[#334E68]"
                          >
                            <Download className="w-3.5 h-3.5" />
                            Download
                          </button>
                        </div>
                      </div>
                    );
                    })}
                  </div>
                );
              })()}
            </div>
              )}

              {activeTab === "charges" && (
                <div className="bg-white p-4 rounded-xl border border-[#D9E1EA] space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <div>
                      <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider">Miscellaneous Charges</h3>
                      <p className="mt-1 text-xs text-[#627D98]">
                        Email a dashboard payment link to the customer, or mark paid if they paid offline.
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => setShowAddChargeModal(true)}
                      className="inline-flex items-center gap-1 rounded-lg border border-[#0B69B7]/30 bg-[#EEF4FF] px-2.5 py-1.5 text-xs font-semibold text-[#0B69B7]"
                    >
                      <Plus className="w-3 h-3" /> Add Charge
                    </button>
                  </div>
                  {miscChargesLoading ? (
                    <p className="text-sm text-[#627D98]">Loading charges…</p>
                  ) : miscCharges.length === 0 ? (
                    <p className="text-sm text-[#627D98]">No miscellaneous charges for this case.</p>
                  ) : (
                    <ul className="space-y-2">
                      {miscCharges.map((charge) => {
                        const createdLabel = formatChargeWhen(charge.created_at);
                        const sentLabel = formatChargeWhen(charge.sent_at);
                        const paidLabel = formatChargeWhen(charge.paid_at);
                        return (
                          <li key={charge.id} className="rounded-lg border border-[#E5EAF0] bg-[#F8FAFC] p-3 space-y-2">
                            <div className="flex items-start justify-between gap-3">
                              <div className="min-w-0 space-y-1.5">
                                <p className="text-sm font-semibold text-[#102A43]">{charge.description}</p>
                                <span
                                  className={cn(
                                    "inline-flex rounded-full border px-2 py-0.5 text-[10px] font-semibold",
                                    miscChargeStatusClass(charge.status),
                                  )}
                                >
                                  {miscChargeStatusLabel(charge.status)}
                                </span>
                                <div className="text-[11px] text-[#627D98] space-y-0.5">
                                  {createdLabel ? <p>Created {createdLabel}</p> : null}
                                  {sentLabel ? <p>Payment email sent {sentLabel}</p> : null}
                                  {paidLabel ? <p>Paid {paidLabel}</p> : null}
                                </div>
                              </div>
                              <p className="shrink-0 text-sm font-bold text-[#0B69B7]">GBP {toPounds(charge.amount_pence)}</p>
                            </div>
                            <div className="flex flex-wrap gap-1.5">
                              {charge.status === "draft" || charge.status === "sent" ? (
                                <button
                                  type="button"
                                  disabled={chargeBusy}
                                  title={
                                    charge.status === "sent"
                                      ? "Send the payment-link email to the customer again"
                                      : "Email the customer a link to pay this charge from their dashboard"
                                  }
                                  onClick={() => void handleMiscChargeAction(charge.id, "send")}
                                  className="rounded-md border border-[#009877]/35 bg-[#009877]/10 px-2.5 py-1.5 text-[11px] font-semibold text-[#006F57] disabled:opacity-50"
                                >
                                  {charge.status === "sent" ? "Resend payment email" : "Email payment link"}
                                </button>
                              ) : null}
                              {charge.status !== "paid" && charge.status !== "cancelled" ? (
                                <>
                                  <button
                                    type="button"
                                    disabled={chargeBusy}
                                    title="Customer paid outside Stripe (bank transfer, cash, etc.)"
                                    onClick={() => void handleMiscChargeAction(charge.id, "mark-paid")}
                                    className="rounded-md border border-[#D9E1EA] bg-white px-2.5 py-1.5 text-[11px] font-semibold text-[#334E68] disabled:opacity-50"
                                  >
                                    Mark paid manually
                                  </button>
                                  <button
                                    type="button"
                                    disabled={chargeBusy}
                                    title="Void this charge so the customer can no longer pay it"
                                    onClick={() => void handleMiscChargeAction(charge.id, "cancel")}
                                    className="rounded-md border border-[#F1A7A0]/45 bg-[#FDECEC] px-2.5 py-1.5 text-[11px] font-semibold text-[#B42318] disabled:opacity-50"
                                  >
                                    Void charge
                                  </button>
                                </>
                              ) : null}
                            </div>
                          </li>
                        );
                      })}
                    </ul>
                  )}
                </div>
              )}

              {activeTab === "overview" && (
              <div className="space-y-4">
              {isReuploadPendingReview || isApostilleCase ? (
              <div className="bg-white p-4 rounded-xl border border-blue-200 space-y-3">
                {isReuploadPendingReview ? (
                  <span className="inline-flex text-[11px] px-2 py-0.5 rounded-full bg-[#EFF7FF] border border-[#B7D7F7] text-[#0B69B7] uppercase">
                    Re-upload Pending Review
                  </span>
                ) : null}
                {isApostilleCase ? (
                  (() => {
                    const feeText = apostilleQuotedFee.trim()
                      ? `GBP ${apostilleQuotedFee.trim()}`
                      : details?.quoted_fee
                        ? `${details.quote_currency || "GBP"} ${details.quoted_fee}`
                        : "";
                    if (!feeText) return null;
                    return (
                      <p className="mt-2 text-sm text-[#334E68]">
                        Quoted fee: <span className="font-semibold text-[#102A43]">{feeText}</span>
                      </p>
                    );
                  })()
                ) : null}
              </div>
              ) : null}

              {isApostilleCase && (
                <div className="bg-white rounded-xl border border-blue-200 overflow-hidden">
                  <button
                    type="button"
                    onClick={() => setApostilleControlsOpen((prev) => !prev)}
                    className="w-full flex items-center justify-between gap-2 px-4 py-3 text-left hover:bg-[#F8FAFC] transition-colors"
                    aria-expanded={apostilleControlsOpen}
                  >
                    <span className="text-xs font-bold text-slate-500 uppercase tracking-wider">Apostille Case Controls</span>
                    <ChevronDown
                      className={cn(
                        "w-4 h-4 text-[#627D98] transition-transform duration-200",
                        apostilleControlsOpen ? "rotate-180" : "rotate-0",
                      )}
                    />
                  </button>

                  {apostilleControlsOpen ? (
                    <div className="px-4 pb-4 space-y-3 border-t border-[#E5EAF0]">
                      <label className="block text-xs font-semibold text-slate-600">Quoted fee (GBP)</label>
                      <input
                        type="text"
                        value={apostilleQuotedFee}
                        onChange={(event) => setApostilleQuotedFee(event.target.value)}
                        className="w-full rounded-lg border border-[#D9E1EA] px-2 py-2 text-sm"
                        placeholder="e.g. 85.00"
                      />

                      <label className="block text-xs font-semibold text-slate-600">Review note (customer-visible)</label>
                      <textarea
                        value={apostilleReviewNote}
                        onChange={(event) => setApostilleReviewNote(event.target.value)}
                        className="w-full rounded-lg border border-[#D9E1EA] px-2 py-2 text-sm"
                        rows={3}
                      />

                      <button
                        type="button"
                        onClick={() => { void handleSaveApostille(); }}
                        disabled={isSavingApostille}
                        className="inline-flex items-center rounded-lg bg-[#102A43] px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
                      >
                        {isSavingApostille ? "Saving..." : "Save Apostille Changes"}
                      </button>
                    </div>
                  ) : null}
                </div>
              )}

              {isDocumentsRequired && (isAmberCorrection || isEVisaCorrectionFlow || isApostilleCorrectionFlow) && (
                <div className="bg-white p-4 rounded-xl border border-blue-200 space-y-3">
                  <span className="inline-flex rounded-full bg-[#FFF4E5] px-2.5 py-1 text-xs font-semibold text-[#B45309] border border-[#FCD9B0]">Corrections Requested</span>
                  {(details?.latest_audit_findings || []).map((finding) => (
                    <div key={finding.id} className="rounded-lg border border-[#D9E1EA] bg-[#F8FAFC] p-3">
                      <p className="text-sm font-semibold text-[#102A43]">{finding.document_name || toDocumentTypeLabel(finding.document_type)}</p>
                      <p className="text-xs text-[#486581] mt-1">Issue: {finding.finding_description}</p>
                      <p className="text-xs text-[#486581]">Required action: {finding.required_action}</p>
                      <p className="text-xs text-[#486581]">Priority: {finding.priority}</p>
                    </div>
                  ))}

                  {requestedDocumentStatuses.length > 0 ? (
                    <div className="rounded-lg border border-[#D9E1EA] bg-[#F8FAFC] p-3 space-y-2">
                      <p className="text-xs font-bold text-slate-500 uppercase tracking-wider">Requested Files</p>
                      {requestedDocumentStatuses.map((item, index) => (
                        <div key={`${item.document_type || item.document_name}-${index}`} className="rounded-md border border-[#D9E1EA] bg-white px-2.5 py-2">
                          <p className="text-sm font-semibold text-[#102A43]">{(item.reuploaded && item.uploadedDocumentName) ? item.uploadedDocumentName : (item.document_name || toDocumentTypeLabel(item.document_type))}</p>
                          {(item.reuploaded && item.uploadedDocumentName && item.document_name) ? (
                            <p className="text-xs text-[#627D98]">Requested: {item.document_name}</p>
                          ) : null}
                          <p className="text-xs text-[#486581] mt-1">Issue: {item.issue_reason || "Correction required."}</p>
                          <p className="text-xs text-[#486581]">Required action: {item.required_action || "Please upload corrected document."}</p>
                          <p className="text-xs text-[#486581]">{item.reuploaded ? "✓" : "⏳"} {item.uploadStatusLabel}</p>
                          {item.reuploaded && item.uploadedDocumentName ? (
                            <p className="text-xs text-[#486581]">Uploaded file: {item.uploadedDocumentName}</p>
                          ) : null}
                        </div>
                      ))}
                    </div>
                  ) : null}

                  <div className="space-y-2 text-xs text-[#486581]">
                    {requestedDocumentStatuses.map((item) => (
                      <div key={`${item.document_type}-${item.document_name}`} className="rounded-md border border-[#D9E1EA] bg-white px-2.5 py-2">
                        <p className="font-semibold text-[#334E68]">{(item.reuploaded && item.uploadedDocumentName) ? item.uploadedDocumentName : (item.document_name || toDocumentTypeLabel(item.document_type))}</p>
                        {(item.reuploaded && item.uploadedDocumentName && item.document_name) ? <p>Requested: {item.document_name}</p> : null}
                        <p>Issue: {item.issue_reason || "Correction required."}</p>
                        <p>Required action: {item.required_action || "Please upload corrected document."}</p>
                        <p>{item.reuploaded ? "✓" : "⏳"} {item.uploadStatusLabel}</p>
                        {item.reuploaded && item.uploadedDocumentName ? <p>Uploaded file: {item.uploadedDocumentName}</p> : null}
                      </div>
                    ))}
                  </div>

                  {allFlaggedReuploaded && (
                    <button
                      type="button"
                      onClick={() => { void handleMoveToAuditReview(); }}
                      className="inline-flex items-center rounded-lg bg-[#0B69B7] text-white px-3 py-1.5 text-xs font-semibold hover:bg-[#095a9c] transition-colors"
                    >
                      Move to Assessment Review
                    </button>
                  )}

                  <p className="text-xs text-[#627D98]">Email has been sent to customer requesting corrections.</p>
                </div>
              )}

              {isEVisaCase && (overviewRequestedDocuments.length > 0 || overviewUploadedDocuments.length > 0) && (
                <div className="bg-white rounded-xl border border-blue-200 overflow-hidden">
                  <button
                    type="button"
                    onClick={() => setEvisaDocOverviewOpen((prev) => !prev)}
                    className="w-full flex items-center justify-between gap-2 px-4 py-3 text-left hover:bg-[#F8FAFC] transition-colors"
                    aria-expanded={evisaDocOverviewOpen}
                  >
                    <span className="text-xs font-bold text-slate-500 uppercase tracking-wider">EVisa Document Overview</span>
                    <span className="inline-flex items-center gap-1.5 shrink-0">
                      <span className="text-[10px] font-semibold text-[#627D98] normal-case">
                        {overviewRequestedDocuments.length + overviewUploadedDocuments.length} doc(s)
                      </span>
                      <ChevronDown
                        className={cn(
                          "w-4 h-4 text-[#627D98] transition-transform duration-200",
                          evisaDocOverviewOpen ? "rotate-180" : "rotate-0",
                        )}
                      />
                    </span>
                  </button>

                  {evisaDocOverviewOpen ? (
                  <div className="px-4 pb-4 space-y-3 border-t border-[#E5EAF0]">
                  {overviewRequestedDocuments.length > 0 ? (
                    <div className="rounded-lg border border-[#D9E1EA] bg-[#F8FAFC] p-3 space-y-2">
                      <p className="text-xs font-bold text-slate-500 uppercase tracking-wider">Requested by Admin</p>
                      {requestedDocumentStatuses.map((item, index) => (
                        <div key={`${item.document_type || item.document_name}-overview-${index}`} className="rounded-md border border-[#D9E1EA] bg-white px-2.5 py-2">
                          <p className="text-sm font-semibold text-[#102A43]">{(item.reuploaded && item.uploadedDocumentName) ? item.uploadedDocumentName : (item.document_name || toDocumentTypeLabel(item.document_type))}</p>
                          {(item.reuploaded && item.uploadedDocumentName && item.document_name) ? (
                            <p className="text-xs text-[#627D98]">Requested: {item.document_name}</p>
                          ) : null}
                          <p className="text-xs text-[#486581] mt-1">{item.issue_reason || "Correction required."}</p>
                          <p className="text-xs text-[#486581]">{item.reuploaded ? "✓ Re-uploaded" : "⏳ Awaiting re-upload"}</p>
                          {item.reuploaded && item.uploadedDocumentName ? (
                            <p className="text-xs text-[#486581]">Uploaded file: {item.uploadedDocumentName}</p>
                          ) : null}
                        </div>
                      ))}
                    </div>
                  ) : null}

                  {overviewUploadedDocuments.length > 0 ? (
                    <div className="rounded-lg border border-[#D9E1EA] bg-[#F8FAFC] p-3 space-y-2">
                      <p className="text-xs font-bold text-slate-500 uppercase tracking-wider">Uploaded by Customer</p>
                      {overviewUploadedDocuments.map((item, index) => {
                        const typeLabel = toDocumentTypeLabel(item.document_type || "");
                        const originalFilename = String((item as { original_filename?: string }).original_filename || "");
                        return (
                        <div key={`${item.document_type || item.document_name}-uploaded-${index}`} className="rounded-md border border-[#D9E1EA] bg-white px-2.5 py-2">
                          <p className="text-sm font-semibold text-[#102A43]">{item.document_name || typeLabel}</p>
                          <p className="text-xs text-[#486581]">Type: {typeLabel}</p>
                          {originalFilename && originalFilename !== item.document_name ? (
                            <p className="text-xs text-[#486581]">File: {originalFilename}</p>
                          ) : null}
                          <p className="text-xs text-[#486581]">Uploaded: {item.uploaded_at ? new Date(item.uploaded_at).toLocaleString() : "-"}</p>
                          <div className="mt-1 flex flex-wrap gap-1.5">
                            {item.is_requested ? (
                              <span className="inline-flex text-[10px] px-2 py-0.5 rounded-full bg-[#FFF4E5] border border-[#FCD9B0] text-[#9C4F17] uppercase">
                                Requested File
                              </span>
                            ) : null}
                            {item.is_reupload ? (
                              <span className="inline-flex text-[10px] px-2 py-0.5 rounded-full bg-[#ECFFF1] border border-[#B8E6C2] text-[#1F6B35] uppercase">
                                Re-uploaded
                              </span>
                            ) : (
                              <span className="inline-flex text-[10px] px-2 py-0.5 rounded-full bg-[#EEF4FF] border border-[#B7D7F7] text-[#0B69B7] uppercase">
                                Initial Upload
                              </span>
                            )}
                          </div>
                        </div>
                        );
                      })}
                    </div>
                  ) : null}
                  </div>
                  ) : null}
                </div>
              )}

              {isRejected && (
                <div className="bg-white p-4 rounded-xl border border-blue-200 space-y-3">
                  <span className="inline-flex rounded-full bg-[#FEE4E2] px-2.5 py-1 text-xs font-semibold text-[#B42318] border border-[#FECDCA]">Rejected</span>
                  <p className="text-sm text-[#486581]">{details?.auditor_notes || "Application rejected."}</p>
                  <button
                    type="button"
                    onClick={() => {
                      void handleReopenCase();
                    }}
                    className="inline-flex items-center rounded-lg bg-[#0B69B7] text-white px-3 py-1.5 text-xs font-semibold hover:bg-[#095a9c] transition-colors"
                  >
                    Reopen Case
                  </button>
                </div>
              )}

              {(effectiveStage === "ASSESSMENT_COMPLETED" || effectiveStage === "PAYMENT_PENDING") &&
              !isApplicationFullyPaid(details || {}) ? (
                <div className="bg-white p-4 rounded-xl border border-blue-200 space-y-3">
                  <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider">
                    {effectiveStage === "PAYMENT_PENDING" ? "Payment Monitoring" : "Assessment Completed — Payment"}
                  </h3>
                  <p className="text-sm text-[#334E68]">
                    Amount due:{" "}
                    {isApostilleCase ? `GBP ${apostilleAmountDue}` : `GBP ${toPounds(details?.amount_due_pence)}`}
                  </p>
                  {effectiveStage === "ASSESSMENT_COMPLETED" ? (
                    <>
                      <p className="text-sm text-[#334E68]">
                        Assessment credit applied: GBP {toPounds(details?.audit_credit_pence)}
                      </p>
                      <p className="text-sm text-[#334E68]">
                        Full service fee: GBP {toPounds(details?.service_total_pence)}
                      </p>
                    </>
                  ) : null}
                  <span className="inline-flex rounded-full bg-[#EEF4FF] px-2.5 py-1 text-xs font-semibold text-[#0B69B7] border border-[#B7D7F7]">
                    Awaiting customer payment
                  </span>
                  <p className="text-sm text-[#334E68]">Status: Customer has not yet paid</p>
                  <p className="text-xs text-[#627D98]">
                    Send a payment reminder or open Charges to email a dashboard payment link. Move the case forward once payment clears.
                  </p>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        void handleReminder("payment");
                      }}
                      className="inline-flex items-center gap-1 rounded-lg bg-[#0B69B7] text-white px-3 py-1.5 text-xs font-semibold hover:bg-[#095a9c] transition-colors"
                    >
                      <Send className="w-3 h-3" /> Send Payment Reminder
                    </button>
                    <button
                      type="button"
                      onClick={() => setActiveTab("charges")}
                      className="inline-flex items-center gap-1 rounded-lg border border-[#0B69B7]/30 bg-[#EEF4FF] px-3 py-1.5 text-xs font-semibold text-[#0B69B7]"
                    >
                      <Plus className="w-3 h-3" /> Charges / payment link
                    </button>
                  </div>
                </div>
              ) : null}

              {isApostilleCase && (details?.payment_confirmed || String(details?.full_payment_status || "").toLowerCase() === "paid") ? (
                <div className="bg-white p-4 rounded-xl border border-emerald-200 space-y-2">
                  <h3 className="text-xs font-bold text-emerald-700 uppercase tracking-wider">Payment Received</h3>
                  <p className="text-sm text-[#334E68]">
                    Paid: GBP {apostilleAmountDue}
                    {details?.full_payment_id ? ` · Payment ID: ${details.full_payment_id}` : ""}
                  </p>
                </div>
              ) : null}

              {isApostilleCase && details?.final_submission_completed ? (
                <div className="bg-white p-4 rounded-xl border border-blue-200 space-y-2">
                  <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider">Final Submission Details</h3>
                  {(() => {
                    const delivery = (details as AdminApplication & { delivery?: Record<string, string> }).delivery || {};
                    const lines = [
                      delivery.delivery_name && `Name: ${delivery.delivery_name}`,
                      delivery.delivery_address_line1 && `Address: ${delivery.delivery_address_line1}`,
                      delivery.delivery_address_line2 && `Line 2: ${delivery.delivery_address_line2}`,
                      delivery.delivery_city && `City: ${delivery.delivery_city}`,
                      delivery.delivery_postcode && `Postcode: ${delivery.delivery_postcode}`,
                      delivery.delivery_country && `Country: ${delivery.delivery_country}`,
                      delivery.delivery_special_instructions && `Instructions: ${delivery.delivery_special_instructions}`,
                    ].filter(Boolean);
                    return lines.length ? (
                      <div className="space-y-1 text-sm text-[#334E68]">
                        {lines.map((line) => <p key={line}>{line}</p>)}
                      </div>
                    ) : (
                      <p className="text-sm text-[#627d98]">Final details submitted. Open Documents tab for uploaded files.</p>
                    );
                  })()}
                </div>
              ) : null}

              {effectiveStage === "DOCUMENT_UPLOAD_PENDING" &&
              !(activeTab === "overview" && warnings.length > 0) ? (
                <DocumentUploadPendingBanner
                  findingDocumentTypes={findingDocumentTypes}
                  documents={latestdocuments}
                  onReminder={() => {
                    void handleReminder("upload");
                  }}
                />
              ) : null}

              {effectiveStage === "FORM_FILLING" && (
                <div className="bg-white p-3 rounded-xl border border-blue-200 space-y-2.5">
                  {(() => {
                    const checklistKeys = [
                      "government_form_completed",
                      "all_documents_verified",
                      "applicant_details_confirmed",
                      "payment_receipt_attached",
                      "declaration_completed",
                    ];

                    const completedCount = checklistKeys.filter((key) => Boolean(formChecklist[key])).length;

                    return (
                      <>
                        <div className="rounded-lg border border-[#D9E1EA] bg-[#F8FAFC] p-2.5 space-y-2">
                          <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider">Documents</h3>
                          {documentsLoading ? (
                            <p className="text-sm text-[#486581]">Loading documents...</p>
                          ) : documentsError ? (
                            <p className="text-sm text-[#B42318]">{documentsError}</p>
                          ) : latestdocuments.length === 0 ? (
                            <p className="text-sm text-[#627D98]">No documents uploaded yet.</p>
                          ) : (
                            <div className="grid grid-cols-1 xl:grid-cols-2 gap-1.5">
                              {latestdocuments.map((document, idx) => (
                                <SlideOverDocumentCard
                                  key={`${document.id || document.document_type || "doc"}-${idx}`}
                                  document={document}
                                  compact
                                  onView={() => {
                                    void openDocumentFile(document, false);
                                  }}
                                  onDownload={() => {
                                    void openDocumentFile(document, true);
                                  }}
                                />
                              ))}
                            </div>
                          )}
                        </div>

                        {!stageResting ? (
                        <div className="rounded-lg border border-[#D9E1EA] bg-[#F8FAFC] p-2.5">
                          <div className="flex flex-col gap-2.5 lg:flex-row lg:items-end">
                            <div className="min-w-0 flex-1 space-y-2">
                              <div className="flex items-center justify-between gap-2">
                                <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider">Checklist</h3>
                                <span className="text-xs font-semibold text-[#486581]">{completedCount} / 5</span>
                              </div>
                              <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                              {checklistKeys.map((key) => (
                                <label key={key} className="flex items-center gap-2 text-xs text-[#334E68] rounded-md border border-[#E5EAF0] bg-white px-2 py-1.5 hover:bg-white cursor-pointer">
                                  <input
                                    type="checkbox"
                                    checked={Boolean(formChecklist[key])}
                                    onChange={(event) => {
                                      setFormChecklist((prev) => ({ ...prev, [key]: event.target.checked }));
                                    }}
                                    className="rounded border-slate-300 text-[#0B69B7] focus:ring-[#0B69B7]"
                                  />
                                  <span className="line-clamp-1 font-medium">{key.replaceAll("_", " ")}</span>
                                </label>
                              ))}
                              </div>
                            </div>
                            <StaffStageCompleteButton
                              side
                              stageResting={stageResting}
                              buttonLabel={staffCompleteButtonLabel}
                              canPerformCurrentStep={canPerformCurrentStep}
                              stepLockMessage={stepLockMessage}
                              disabled={staffStageMoveDisabled?.disabled}
                              disabledReason={staffStageMoveDisabled?.reason}
                              onComplete={handleMoveToCompletedStage}
                            />
                          </div>
                        </div>
                        ) : (
                          <p className="text-sm text-[#627D98]">Checklist done.</p>
                        )}
                      </>
                    );
                  })()}
                </div>
              )}

              {effectiveStage === "REVIEW_PENDING" && (
                <div className="bg-white p-3.5 sm:p-4 rounded-xl border border-blue-200 space-y-2.5">
                  <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider">Review Application</h3>
                  <div className="rounded-lg border border-blue-100 bg-blue-50/80 px-3 py-2 text-xs text-[#334E68] space-y-1">
                    <p className="font-semibold text-[#102A43]">What you need to do</p>
                    <p className="text-[12px] leading-relaxed text-[#486581]">
                      1. Open & check each document below. &nbsp;·&nbsp; 2. If wrong, send back to Form Filling. &nbsp;·&nbsp; 3. If correct, click <strong>Mark review complete</strong>.
                    </p>
                  </div>

                  <div className="rounded-lg border border-[#D9E1EA] bg-[#F8FAFC] p-2.5 sm:p-3 space-y-2">
                    <p className="text-xs font-bold text-slate-500 uppercase tracking-wider">Upload Status</p>
                    {panelDocuments.length === 0 ? (
                      <p className="text-xs text-[#627D98]">No uploaded documents found.</p>
                    ) : (
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                        {panelDocuments
                          .slice()
                          .sort((left, right) => {
                            const leftTs = new Date(left.upload_date || left.created_at || "").getTime();
                            const rightTs = new Date(right.upload_date || right.created_at || "").getTime();
                            return rightTs - leftTs;
                          })
                          .map((document) => (
                            <SlideOverDocumentCard
                              key={`review-doc-${document.id}`}
                              document={document}
                              compact
                              onView={() => {
                                void openDocumentFile(document, false);
                              }}
                              onDownload={() => {
                                void openDocumentFile(document, true);
                              }}
                            />
                          ))}
                      </div>
                    )}
                  </div>

                  {!canPerformCurrentStep && !stageResting ? (
                    <div className="rounded-lg border border-[#F1A7A0] bg-[#FEF2F2] px-3 py-2 text-xs text-[#B42318]">
                      <p className="font-semibold">You cannot action this step</p>
                      <p className="mt-0.5 text-xs">{stepLockMessage}</p>
                    </div>
                  ) : null}

                  {!stageResting ? (
                    <>
                      <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2 pt-0.5">
                        <input
                          type="text"
                          value={reviewSendBackReason}
                          onChange={(event) => setReviewSendBackReason(event.target.value)}
                          placeholder="Reason if sending back"
                          disabled={!canPerformCurrentStep}
                          className="flex-1 min-w-0 h-9 rounded-lg border border-[#D9E1EA] px-3 text-xs focus:outline-none focus:border-[#1A56DB] disabled:opacity-50 disabled:cursor-not-allowed"
                        />
                        <button
                          type="button"
                          onClick={() => { void handleSendBackToForm(); }}
                          disabled={!canPerformCurrentStep}
                          title={!canPerformCurrentStep ? stepLockMessage : undefined}
                          className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-[#B87333]/40 bg-[#B87333] hover:bg-[#9E5F27] text-white px-3.5 h-9 text-xs font-semibold shadow-xs transition-colors disabled:opacity-40 disabled:cursor-not-allowed whitespace-nowrap shrink-0"
                        >
                          <AlertTriangle className="w-3.5 h-3.5" /> Send Back to Form Filling
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            void handleMoveToCompletedStage();
                          }}
                          disabled={!canPerformCurrentStep || Boolean(staffStageMoveDisabled?.disabled)}
                          title={
                            !canPerformCurrentStep
                              ? stepLockMessage
                              : staffStageMoveDisabled?.reason || undefined
                          }
                          className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-[#102A43] hover:bg-[#0B1D2E] text-white px-4 h-9 text-xs font-semibold shadow-xs transition-colors disabled:opacity-40 disabled:cursor-not-allowed whitespace-nowrap shrink-0"
                        >
                          {staffCompleteButtonLabel || "Mark Review Complete"}
                        </button>
                      </div>
                      {!canPerformCurrentStep ? (
                        <p className="text-xs text-[#B42318]">{stepLockMessage}</p>
                      ) : staffStageMoveDisabled?.disabled && staffStageMoveDisabled.reason ? (
                        <p className="text-xs text-[#627D98]">{staffStageMoveDisabled.reason}</p>
                      ) : null}
                    </>
                  ) : (
                    <StaffStageCompleteButton
                      stageResting={stageResting}
                      buttonLabel={staffCompleteButtonLabel}
                      canPerformCurrentStep={canPerformCurrentStep}
                      stepLockMessage={stepLockMessage}
                      disabled={staffStageMoveDisabled?.disabled}
                      disabledReason={staffStageMoveDisabled?.reason}
                      onComplete={handleMoveToCompletedStage}
                    />
                  )}
                </div>
              )}

              {effectiveStage === "READY_FOR_SUBMISSION" && (
                <div className="bg-white p-4 rounded-xl border border-blue-200 space-y-3">
                  <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider">Submit Application</h3>
                  {!stageResting ? (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                      <input
                        value={submissionGovRef}
                        onChange={(event) => setSubmissionGovRef(event.target.value)}
                        placeholder="Government submission reference"
                        className="w-full rounded-lg border border-[#D9E1EA] px-3 py-2 text-xs focus:outline-none focus:border-[#1A56DB]"
                      />
                      <input
                        type="date"
                        value={submissionDate}
                        onChange={(event) => setSubmissionDate(event.target.value)}
                        max={new Date().toISOString().split("T")[0]}
                        className="w-full rounded-lg border border-[#D9E1EA] px-3 py-2 text-xs focus:outline-none focus:border-[#1A56DB]"
                      />
                    </div>
                  ) : (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 rounded-lg border border-[#D9E1EA] bg-[#F8FAFC] p-2.5 text-xs text-[#334E68]">
                      <p><span className="font-semibold text-[#627D98] block text-[10px] uppercase">Government ref</span> {submissionGovRef || "—"}</p>
                      <p><span className="font-semibold text-[#627D98] block text-[10px] uppercase">Submission date</span> {submissionDate || "—"}</p>
                    </div>
                  )}
                  <StaffStageCompleteButton
                    stageResting={stageResting}
                    buttonLabel={staffCompleteButtonLabel}
                    canPerformCurrentStep={canPerformCurrentStep}
                    stepLockMessage={stepLockMessage}
                    disabled={staffStageMoveDisabled?.disabled}
                    disabledReason={staffStageMoveDisabled?.reason}
                    onComplete={handleMoveToCompletedStage}
                  />
                </div>
              )}

              {effectiveStage === "SUBMITTED" && (
                <div className="bg-white p-4 rounded-xl border border-blue-200 space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider">Awaiting Decision</h3>
                    <span className="inline-flex items-center gap-1 rounded-full bg-blue-50 border border-blue-200 px-2.5 py-0.5 text-[11px] font-semibold text-[#0B69B7]">
                      Under Embassy / Govt Review
                    </span>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 rounded-lg border border-[#D9E1EA] bg-[#F8FAFC] p-3 text-xs text-[#334E68]">
                    <div>
                      <span className="font-semibold text-[#829AB1] block text-[10px] uppercase tracking-wide">Gov ref</span>
                      <span className="font-medium text-[#102A43] text-xs">{extractGovRef(details?.notes)}</span>
                    </div>
                    <div>
                      <span className="font-semibold text-[#829AB1] block text-[10px] uppercase tracking-wide">Submitted date</span>
                      <span className="font-medium text-[#102A43] text-xs">{details?.submission_date ? new Date(details.submission_date).toLocaleDateString() : "—"}</span>
                    </div>
                    <div>
                      <span className="font-semibold text-[#829AB1] block text-[10px] uppercase tracking-wide">Est. Processing</span>
                      <span className="font-medium text-[#102A43] text-xs">8–10 weeks</span>
                    </div>
                  </div>

                  {!stageResting ? (
                    <div className="space-y-2 pt-1">
                      <p className="text-xs font-semibold text-[#486581]">Record Decision Outcome</p>
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                        <label className="block text-xs font-medium text-[#627D98]">
                          Decision date *
                          <input
                            type="date"
                            value={decisionDate}
                            onChange={(event) => setDecisionDate(event.target.value)}
                            max={new Date().toISOString().split("T")[0]}
                            className="mt-1 w-full rounded-lg border border-[#D9E1EA] px-3 py-2 text-xs text-[#102A43] focus:outline-none focus:border-[#1A56DB]"
                          />
                        </label>
                        <label className="block text-xs font-medium text-[#627D98]">
                          Government / grant reference
                          <input
                            value={decisionReference}
                            onChange={(event) => setDecisionReference(event.target.value)}
                            placeholder="e.g. Visa grant or OCI number"
                            className="mt-1 w-full rounded-lg border border-[#D9E1EA] px-3 py-2 text-xs text-[#102A43] focus:outline-none focus:border-[#1A56DB]"
                          />
                        </label>
                      </div>
                    </div>
                  ) : (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 rounded-lg border border-[#D9E1EA] bg-[#F8FAFC] p-2.5 text-xs text-[#334E68]">
                      <p><span className="font-semibold text-[#627D98] block text-[10px] uppercase">Decision date</span> {decisionDate || "—"}</p>
                      {decisionReference ? <p><span className="font-semibold text-[#627D98] block text-[10px] uppercase">Reference</span> {decisionReference}</p> : null}
                    </div>
                  )}

                  <StaffStageCompleteButton
                    stageResting={stageResting}
                    buttonLabel={staffCompleteButtonLabel || "Mark decision recorded"}
                    canPerformCurrentStep={canPerformCurrentStep}
                    stepLockMessage={stepLockMessage}
                    disabled={staffStageMoveDisabled?.disabled}
                    disabledReason={staffStageMoveDisabled?.reason}
                    onComplete={handleMoveToCompletedStage}
                  />
                </div>
              )}

              <div className="grid grid-cols-2 gap-3">
              <div className="rounded-[12px] border border-[#E5EAF0] bg-[#F8FAFC] p-4">
                <p className="text-[10px] font-semibold text-[#9AA5B4] uppercase tracking-wide mb-3">Allowed Actions</p>
                <ul className="space-y-2">
                  {getAllowedActions(effectiveStage).map((action) => (
                    <li key={action} className="text-xs text-[#486581] flex items-start gap-1.5">
                      <span className="w-1.5 h-1.5 rounded-full bg-[#009877] shrink-0 mt-1" />
                      {action}
                    </li>
                  ))}
                </ul>
              </div>

              <div className="rounded-[12px] border border-[#E5EAF0] bg-white p-4 space-y-2">
                <p className="text-[10px] font-semibold text-[#9AA5B4] uppercase tracking-wide mb-3">Quick Actions</p>
                <div className="grid grid-cols-2 gap-2 mb-3">
                  <button onClick={() => { setShowRequestDocs((prev) => !prev); if (showRequestDocs) { setPendingDocRequests([]); setRequestDocDescription(""); } }} className="flex items-center justify-center gap-2 bg-white border border-blue-200 text-slate-700 py-2 px-3 rounded-lg text-xs font-medium">
                    <FileText className="w-4 h-4 text-[#33A1FD]" /> Request Documents
                  </button>
                  <button onClick={() => setShowSendMessage((prev) => !prev)} className="flex items-center justify-center gap-2 bg-white border border-blue-200 text-slate-700 py-2 px-3 rounded-lg text-xs font-medium">
                    <MessageSquare className="w-4 h-4 text-[#0B69B7]" /> Send Message
                  </button>
                  <button onClick={() => setActiveTab("documents")} className="flex items-center justify-center gap-2 bg-white border border-blue-200 text-slate-700 py-2 px-3 rounded-lg text-xs font-medium">
                    <FileText className="w-4 h-4 text-[#009877]" /> View Documents
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setShowMoveStage((prev) => !prev);
                      setShowRequestDocs(false);
                      setShowSendMessage(false);
                      setTargetStage(effectiveStage);
                    }}
                    className="flex items-center justify-center gap-2 bg-white border border-[#FCD9B0] text-[#9C4F17] py-2 px-3 rounded-lg text-xs font-semibold"
                  >
                    <MoveRight className="w-4 h-4" /> Move to Stage
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      toast("Escalate to admin feature coming soon.", { icon: "🔔" });
                    }}
                    className="col-span-2 flex items-center justify-center gap-2 rounded-lg border border-[#D9E1EA] bg-white px-3 py-2 text-xs font-semibold text-[#486581] hover:border-[#B42318]/40 hover:text-[#B42318] transition-colors"
                  >
                    Escalate to Admin
                  </button>
                </div>

                {showMoveStage && (
                  <div className="fixed inset-0 z-[200] flex items-center justify-center bg-black/40 p-4">
                    <div className="w-full max-w-md rounded-xl bg-white shadow-xl p-5 space-y-4 relative">
                      <button onClick={() => setShowMoveStage(false)} className="absolute top-3 right-3 text-slate-400 hover:text-slate-600"><X className="w-5 h-5" /></button>
                      <p className="text-base font-bold text-[#102A43]">Move to Stage / Update Status</p>
                      <p className="text-sm text-[#627D98]">
                        Current: <span className="font-semibold text-[#102A43]">{toStageLabel(effectiveStage)}</span>
                      </p>
                      <p className="text-xs text-[#486581]">
                        Pick a stage, then Update Status (mark work done) or Move Case (change stage). No admin assignment needed when the step is unassigned.
                      </p>
                      {!isCaseManager && !canPerformCurrentStep ? (
                        <p className="text-xs text-[#B42318]">{stepLockMessage}</p>
                      ) : null}
                      <select
                        value={targetStage}
                        onChange={(event) => setTargetStage(event.target.value as PipelineCase["stage"])}
                        className="w-full rounded-lg border border-[#D9E1EA] px-3 py-2 text-sm"
                      >
                        {KANBAN_STAGE_OPTIONS.map((stage) => (
                          <option key={stage} value={stage}>
                            {toStageLabel(stage)}
                          </option>
                        ))}
                      </select>
                      <div className="grid grid-cols-2 gap-3 pt-2">
                        <button
                          type="button"
                          onClick={() => { void handleUpdateStageStatus(); setShowMoveStage(false); }}
                          disabled={!isCaseManager && !canPerformCurrentStep}
                          className="inline-flex items-center justify-center gap-1 rounded-lg border border-[#102A43] bg-white text-[#102A43] px-3 py-2 text-sm font-semibold disabled:opacity-40 disabled:cursor-not-allowed"
                        >
                          Update Status
                        </button>
                        <button
                          type="button"
                          onClick={() => { void handleMoveStage(); setShowMoveStage(false); }}
                          disabled={
                            !targetStage
                            || targetStage === effectiveStage
                            || (!isCaseManager && !canPerformCurrentStep)
                          }
                          className="inline-flex items-center justify-center gap-1 rounded-lg bg-[#102A43] text-white px-3 py-2 text-sm font-semibold disabled:opacity-40 disabled:cursor-not-allowed"
                        >
                          Move Case
                        </button>
                      </div>
                    </div>
                  </div>
                )}

                {showRequestDocs && (
                  <div className="fixed inset-0 z-[200] flex items-center justify-center bg-black/40 p-4">
                    <div className="w-full max-w-md rounded-xl bg-white shadow-xl p-5 space-y-4 relative max-h-[90vh] overflow-y-auto">
                      <button onClick={() => setShowRequestDocs(false)} className="absolute top-3 right-3 text-slate-400 hover:text-slate-600"><X className="w-5 h-5" /></button>
                      <p className="text-base font-bold text-[#102A43]">Request Documents</p>

                      {requestedDocumentStatuses.length > 0 ? (
                        <div className="rounded-lg border border-[#D9E1EA] bg-[#F8FAFC] px-3 py-2 space-y-1.5">
                          <p className="text-xs font-semibold text-[#627D98]">Already Requested</p>
                          {requestedDocumentStatuses.map((item, index) => (
                            <p key={`${item.document_type || item.document_name}-${index}`} className="text-xs text-[#486581]">
                              • {(item.reuploaded && item.uploadedDocumentName) ? item.uploadedDocumentName : (item.document_name || toDocumentTypeLabel(item.document_type))} ({item.uploadStatusLabel})
                            </p>
                          ))}
                        </div>
                      ) : null}

                      {/* Pending requests queue */}
                      {pendingDocRequests.length > 0 ? (
                        <div className="rounded-lg border border-[#D9E1EA] bg-[#F8FAFC] px-3 py-2 space-y-1.5">
                          <p className="text-xs font-semibold text-[#0B69B7]">Queued ({pendingDocRequests.length})</p>
                          {pendingDocRequests.map((r, i) => (
                            <div key={i} className="flex items-start justify-between gap-2">
                              <p className="text-xs text-[#102A43]">• <span className="font-medium">{toDocumentTypeLabel(r.doc_type)}</span>: {r.description}</p>
                              <button
                                type="button"
                                onClick={() => handleRemoveDocRequest(i)}
                                className="text-xs text-[#B42318] font-semibold hover:underline shrink-0"
                              >
                                Remove
                              </button>
                            </div>
                          ))}
                        </div>
                      ) : null}

                      <div className="space-y-3 pt-2">
                        <select value={requestDocType} onChange={(event) => setRequestDocType(event.target.value)} className="w-full rounded-lg border border-[#D9E1EA] px-3 py-2 text-sm">
                          {Object.keys(DOCUMENT_TYPE_LABELS).map((type) => (
                            <option key={type} value={type}>{toDocumentTypeLabel(type)}</option>
                          ))}
                        </select>
                        <div className="flex gap-2">
                          <input
                            value={requestDocDescription}
                            onChange={(event) => setRequestDocDescription(event.target.value)}
                            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); handleAddDocRequest(); } }}
                            placeholder="Describe what is needed"
                            className="flex-1 rounded-lg border border-[#D9E1EA] px-3 py-2 text-sm"
                          />
                          <button
                            type="button"
                            onClick={handleAddDocRequest}
                            className="rounded-lg border border-[#0B69B7] bg-white text-[#0B69B7] px-3 py-2 text-sm font-semibold hover:bg-[#EBF5FF]"
                          >
                            + Add
                          </button>
                        </div>
                      </div>

                      <div className="pt-2">
                        <button
                          onClick={() => { void handleRequestDocuments(); }}
                          disabled={isRequestingDocs || (pendingDocRequests.length === 0 && !requestDocDescription.trim())}
                          className="w-full inline-flex items-center justify-center gap-1 rounded-lg bg-[#102A43] text-white px-3 py-2.5 text-sm font-semibold disabled:opacity-50"
                        >
                          {isRequestingDocs ? "Sending..." : `Send Request${pendingDocRequests.length > 0 ? ` (${pendingDocRequests.length + (requestDocDescription.trim() ? 1 : 0)} doc${pendingDocRequests.length + (requestDocDescription.trim() ? 1 : 0) > 1 ? "s" : ""})` : ""}`}
                        </button>
                      </div>
                    </div>
                  </div>
                )}

                {showSendMessage && (
                  <div className="fixed inset-0 z-[200] flex items-center justify-center bg-black/40 p-4">
                    <div className="w-full max-w-md rounded-xl bg-white shadow-xl p-5 space-y-4 relative">
                      <button onClick={() => setShowSendMessage(false)} className="absolute top-3 right-3 text-slate-400 hover:text-slate-600"><X className="w-5 h-5" /></button>
                      <p className="text-base font-bold text-[#102A43]">Send Message</p>
                      <textarea
                        value={staffMessage}
                        onChange={(event) => setStaffMessage(event.target.value)}
                        placeholder="Write your message..."
                        className="w-full min-h-[120px] rounded-lg border border-[#D9E1EA] px-3 py-2 text-sm resize-y"
                      />
                      <button
                        onClick={() => { void handleSendMessage(); }}
                        disabled={isSendingCustomerMessage}
                        className="w-full inline-flex items-center justify-center gap-1 rounded-lg bg-[#102A43] text-white px-3 py-2.5 text-sm font-semibold disabled:opacity-50"
                      >
                        {isSendingCustomerMessage ? "Sending..." : "Send"}
                      </button>
                    </div>
                  </div>
                )}

              </div>
            </div>
            </div>
              )}
          </div>

        </div>
      </div>
    </div>
  );

  const deliverConfirmModal =
    showDeliverConfirmModal && typeof document !== "undefined"
      ? createPortal(
          <div
            className="fixed inset-0 z-[220] flex items-center justify-center bg-black/50 p-4"
            onClick={() => setShowDeliverConfirmModal(false)}
          >
            <div
              className="w-full max-w-md rounded-2xl border border-[#D9E1EA] bg-white p-5 shadow-2xl space-y-4"
              onClick={(event) => event.stopPropagation()}
            >
              <div className="flex items-start gap-3">
                <div className="w-10 h-10 rounded-full bg-emerald-100 border border-emerald-200 flex items-center justify-center shrink-0">
                  <CheckCircle2 className="w-5 h-5 text-emerald-700" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-[#102A43]">Confirm Case Delivery</h3>
                  <p className="text-xs text-[#627D98] mt-0.5">
                    This will finalize the decision, deliver the case, and close all active workflow tasks.
                  </p>
                </div>
              </div>

              <div className="rounded-xl border border-[#E5EAF0] bg-[#F8FAFC] p-3 space-y-2 text-xs">
                <div className="flex justify-between items-center text-[#486581]">
                  <span className="font-semibold text-[#829AB1]">Application Ref:</span>
                  <span className="font-bold text-[#102A43]">{details?.reference_number || "—"}</span>
                </div>
                <div className="flex justify-between items-center text-[#486581]">
                  <span className="font-semibold text-[#829AB1]">Customer:</span>
                  <span className="font-medium text-[#102A43]">{details?.customer_name || "—"}</span>
                </div>
                <div className="flex justify-between items-center text-[#486581]">
                  <span className="font-semibold text-[#829AB1]">Decision Date:</span>
                  <span className="font-medium text-[#102A43]">{decisionDate || new Date().toISOString().split("T")[0]}</span>
                </div>
                {decisionReference.trim() ? (
                  <div className="flex justify-between items-center text-[#486581]">
                    <span className="font-semibold text-[#829AB1]">Govt / Grant Ref:</span>
                    <span className="font-medium text-[#102A43]">{decisionReference.trim()}</span>
                  </div>
                ) : null}
              </div>

              <div className="flex items-center justify-end gap-2.5 pt-1">
                <button
                  type="button"
                  onClick={() => setShowDeliverConfirmModal(false)}
                  disabled={isDelivering}
                  className="rounded-lg border border-[#D9E1EA] bg-white px-3.5 py-2 text-xs font-semibold text-[#486581] hover:bg-[#F5F7FA] disabled:opacity-50"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={() => { void executeDeliverCase(); }}
                  disabled={isDelivering}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-[#009877] hover:bg-[#007B61] text-white px-4 py-2 text-xs font-semibold shadow-xs transition-colors disabled:opacity-50"
                >
                  {isDelivering ? "Delivering..." : "Confirm & Deliver Case"}
                </button>
              </div>
            </div>
          </div>,
          document.body,
        )
      : null;

  if (typeof document === "undefined") {
    return (
      <>
        {panel}
        {addChargeModal}
        {deliverConfirmModal}
      </>
    );
  }

  return (
    <>
      {createPortal(panel, document.body)}
      {addChargeModal}
      {deliverConfirmModal}
    </>
  );
}
