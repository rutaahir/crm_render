"use client";

import { useState, useEffect, useMemo } from "react";
import { X, AlertCircle, ShieldAlert, CheckCircle2 } from "lucide-react";

export type PriorEVisaDisclosure = {
  hasPriorEVisa: boolean;
  priorType?: string;
  startDate?: string;
  endDate?: string;
  disclosedAt?: string;
};

export const DURATION_EVISA_TYPES = ["evisa_30days", "evisa_1year", "evisa_5year"];

export const EVISA_TYPE_LABELS: Record<string, string> = {
  evisa_30days: "30 days e-Visa",
  evisa_1year: "1 year e-Visa",
  evisa_5year: "5 year e-Visa",
};

export function normalizeEVisaType(typeOrName: string): string {
  const norm = String(typeOrName || "").toLowerCase().replace(/[\s-]+/g, "_");
  if (norm.includes("30") || norm.includes("30days") || norm.includes("30_days")) return "evisa_30days";
  if (norm.includes("1year") || norm.includes("1_year") || norm.includes("1yr")) return "evisa_1year";
  if (norm.includes("5year") || norm.includes("5_year") || norm.includes("5yr")) return "evisa_5year";
  return norm;
}

export function calculateEVisaEndDate(startDateStr: string, evisaType: string): string {
  if (!startDateStr) return "";
  const date = new Date(startDateStr);
  if (isNaN(date.getTime())) return "";

  const normType = normalizeEVisaType(evisaType);
  if (normType === "evisa_30days") {
    date.setDate(date.getDate() + 30);
  } else if (normType === "evisa_1year") {
    date.setDate(date.getDate() + 365);
  } else if (normType === "evisa_5year") {
    date.setFullYear(date.getFullYear() + 5);
  }
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const d = String(date.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function isEVisaBlocked(
  existingType: string,
  newType: string,
  existingEndDateStr: string,
  todayDate?: Date,
): boolean {
  const normExisting = normalizeEVisaType(existingType);
  const normNew = normalizeEVisaType(newType);

  if (!DURATION_EVISA_TYPES.includes(normExisting)) return false;
  if (!DURATION_EVISA_TYPES.includes(normNew)) return false;

  if (!existingEndDateStr) return false;
  const endDate = new Date(existingEndDateStr);
  if (isNaN(endDate.getTime())) return false;
  endDate.setHours(23, 59, 59, 999);

  const today = todayDate ? new Date(todayDate) : new Date();
  today.setHours(0, 0, 0, 0);

  if (endDate < today) {
    return false; // Expired visa has no conflict
  }
  return normExisting !== normNew;
}

interface PriorEVisaCheckModalProps {
  isOpen: boolean;
  applicantName: string;
  targetServiceType: string;
  targetServiceName: string;
  initialDisclosure?: PriorEVisaDisclosure | null;
  onClose: () => void;
  onSubmit: (disclosure: PriorEVisaDisclosure) => void;
}

export function PriorEVisaCheckModal({
  isOpen,
  applicantName,
  targetServiceType,
  targetServiceName,
  initialDisclosure,
  onClose,
  onSubmit,
}: PriorEVisaCheckModalProps) {
  const [step, setStep] = useState<"question" | "details">("question");
  const [priorType, setPriorType] = useState<string>("evisa_30days");
  const [startDate, setStartDate] = useState<string>("");
  const [inlineError, setInlineError] = useState<string | null>(null);

  useEffect(() => {
    if (isOpen) {
      setInlineError(null);
      if (initialDisclosure?.hasPriorEVisa) {
        setStep("details");
        setPriorType(initialDisclosure.priorType || "evisa_30days");
        setStartDate(initialDisclosure.startDate || "");
      } else {
        setStep("question");
        setPriorType("evisa_30days");
        setStartDate("");
      }
    }
  }, [isOpen, initialDisclosure]);

  const calculatedEndDate = useMemo(() => {
    return calculateEVisaEndDate(startDate, priorType);
  }, [startDate, priorType]);

  if (!isOpen) return null;

  const handleAnswerNo = () => {
    onSubmit({
      hasPriorEVisa: false,
      disclosedAt: new Date().toISOString(),
    });
  };

  const handleAnswerYes = () => {
    setInlineError(null);
    setStep("details");
  };

  const handleSubmitDetails = (e: React.FormEvent) => {
    e.preventDefault();
    setInlineError(null);

    if (!startDate) {
      setInlineError("Please select the start date of your current e-Visa.");
      return;
    }

    const normTarget = normalizeEVisaType(targetServiceType);
    const normExisting = normalizeEVisaType(priorType);

    const blocked = isEVisaBlocked(normExisting, normTarget, calculatedEndDate);
    if (blocked) {
      const existingLabel = EVISA_TYPE_LABELS[normExisting] || normExisting;
      const targetLabel = EVISA_TYPE_LABELS[normTarget] || targetServiceName || normTarget;
      const formattedEndDate = new Date(calculatedEndDate).toLocaleDateString("en-GB", {
        day: "numeric",
        month: "short",
        year: "numeric",
      });

      setInlineError(
        `You currently hold a valid ${existingLabel} until ${formattedEndDate}. You cannot apply for ${targetLabel} while it is still active.`,
      );
      return;
    }

    onSubmit({
      hasPriorEVisa: true,
      priorType: normExisting,
      startDate,
      endDate: calculatedEndDate,
      disclosedAt: new Date().toISOString(),
    });
  };

  return (
    <div
      className="fixed inset-0 z-[1000] flex items-center justify-center bg-[#0F1F3D]/60 p-3 sm:p-6 backdrop-blur-xs overflow-y-auto"
      onClick={onClose}
    >
      <div
        className="relative w-full max-w-lg max-h-[90vh] flex flex-col rounded-2xl bg-white shadow-2xl overflow-hidden border border-[#E2E8F0] my-auto transition-all"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-3 p-4 sm:p-5 border-b border-[#E8EEF5] shrink-0 bg-white">
          <div>
            <span className="inline-block rounded-md bg-[#EFF6FF] px-2.5 py-0.5 text-[11px] font-semibold text-[#1A56DB]">
              Indian e-Visa Verification
            </span>
            <h3 className="mt-1 text-[16px] sm:text-[18px] font-bold text-[#0F1F3D]">
              Existing e-Visa Check
            </h3>
            {applicantName ? (
              <p className="text-[12px] text-[#627D98]">
                For applicant: <span className="font-semibold text-[#102A43]">{applicantName}</span>
              </p>
            ) : null}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-[#829AB1] hover:bg-[#F0F4F8] hover:text-[#102A43] transition-colors"
            aria-label="Close"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Content */}
        <div className="p-4 sm:p-6 overflow-y-auto flex-1">
          {step === "question" ? (
            <div className="py-3 sm:py-4 text-center space-y-4">
              <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-[#EBF4FF] text-[#1A56DB]">
                <AlertCircle className="h-6 w-6" />
              </div>
              <div>
                <p className="text-[15px] sm:text-[16px] font-semibold text-[#0F1F3D]">
                  Do you currently hold a valid Indian e-Visa?
                </p>
                <p className="mt-1.5 text-[13px] text-[#627D98] max-w-sm mx-auto leading-relaxed">
                  Indian government rules prohibit holding multiple active duration-based e-Visas of different types simultaneously.
                </p>
              </div>

              <div className="pt-2 flex flex-col sm:flex-row items-center justify-center gap-3">
                <button
                  type="button"
                  onClick={handleAnswerNo}
                  className="w-full sm:w-1/2 rounded-xl border border-[#D7E4F4] bg-white px-4 py-2.5 text-sm font-semibold text-[#102A43] hover:bg-[#F8FAFC] hover:border-[#B8C9DE] transition-all"
                >
                  No, I do not
                </button>
                <button
                  type="button"
                  onClick={handleAnswerYes}
                  className="w-full sm:w-1/2 rounded-xl bg-[#1A56DB] px-4 py-2.5 text-sm font-semibold text-white hover:bg-[#1545B3] shadow-xs transition-all"
                >
                  Yes, I hold one
                </button>
              </div>
            </div>
          ) : (
            <form onSubmit={handleSubmitDetails} className="space-y-4">
              {inlineError ? (
                <div className="flex items-start gap-2.5 rounded-xl border border-[#FCA5A5] bg-[#FEF2F2] p-3 text-[13px] text-[#991B1B]">
                  <ShieldAlert className="h-5 w-5 shrink-0 text-[#DC2626] mt-0.5" />
                  <div className="leading-snug">{inlineError}</div>
                </div>
              ) : null}

              <div>
                <label className="block text-[12px] font-semibold uppercase tracking-wider text-[#486581]">
                  Which e-Visa do you currently hold?
                </label>
                <select
                  value={priorType}
                  onChange={(e) => {
                    setPriorType(e.target.value);
                    setInlineError(null);
                  }}
                  className="mt-1.5 w-full rounded-xl border border-[#D7E4F4] bg-white px-3.5 py-2.5 text-sm font-medium text-[#102A43] focus:border-[#1A56DB] focus:outline-none focus:ring-1 focus:ring-[#1A56DB]"
                >
                  <option value="evisa_30days">30 days e-Visa</option>
                  <option value="evisa_1year">1 year e-Visa</option>
                  <option value="evisa_5year">5 year e-Visa</option>
                </select>
              </div>

              <div>
                <label className="block text-[12px] font-semibold uppercase tracking-wider text-[#486581]">
                  Start date of current e-Visa
                </label>
                <input
                  type="date"
                  value={startDate}
                  onChange={(e) => {
                    setStartDate(e.target.value);
                    setInlineError(null);
                  }}
                  className="mt-1.5 w-full rounded-xl border border-[#D7E4F4] bg-white px-3.5 py-2.5 text-sm font-medium text-[#102A43] focus:border-[#1A56DB] focus:outline-none focus:ring-1 focus:ring-[#1A56DB]"
                />
              </div>

              {startDate && calculatedEndDate ? (
                <div className="rounded-xl border border-[#D7E4F4] bg-[#F8FAFC] p-3">
                  <div className="flex items-center justify-between text-[13px]">
                    <span className="font-semibold text-[#486581]">Calculated End Date:</span>
                    <span className="font-bold text-[#102A43]">
                      {new Date(calculatedEndDate).toLocaleDateString("en-GB", {
                        day: "numeric",
                        month: "short",
                        year: "numeric",
                      })}
                    </span>
                  </div>
                  <p className="mt-1 text-[11px] text-[#829AB1]">
                    Auto-derived from start date + {priorType === "evisa_30days" ? "30 days" : priorType === "evisa_1year" ? "365 days" : "5 years"}.
                  </p>
                </div>
              ) : null}

              <div className="flex flex-col sm:flex-row items-center justify-between gap-3 pt-3 border-t border-[#E8EEF5]">
                <button
                  type="button"
                  onClick={() => {
                    setInlineError(null);
                    setStep("question");
                  }}
                  className="w-full sm:w-auto text-xs font-semibold text-[#627D98] hover:text-[#102A43] py-1 text-center"
                >
                  ← Back to question
                </button>

                <div className="flex w-full sm:w-auto items-center gap-2">
                  <button
                    type="button"
                    onClick={onClose}
                    className="flex-1 sm:flex-none rounded-xl border border-[#D7E4F4] bg-white px-3.5 py-2 text-xs font-semibold text-[#486581] hover:bg-[#F8FAFC] text-center"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    className="flex-1 sm:flex-none rounded-xl bg-[#1A56DB] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1545B3] text-center whitespace-nowrap"
                  >
                    Confirm & Check Eligibility
                  </button>
                </div>
              </div>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
