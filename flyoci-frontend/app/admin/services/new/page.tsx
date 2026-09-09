"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import toast from "react-hot-toast";
import {
  ArrowDown,
  ArrowUp,
  Bell,
  ChevronLeft,
  HelpCircle,
  Layers,
  ListChecks,
  Plus,
  Trash2,
  X,
} from "lucide-react";
import { useAdminModuleAccess } from "@/hooks/useAdminModuleAccess";
import { useSetAdminPageChrome } from "@/components/console/AdminPageChromeContext";
import {
  createAdminService,
  createAdminServiceCountryPricing,
  createAdminServiceDocument,
  createAdminServiceQuestion,
  createAdminServiceReminder,
  listAdminHubCountries,
  listAdminServices,
  type AdminService,
  type AdminServiceMeta,
} from "@/lib/admin-auth";
import {
  DOCUMENT_FILE_TYPE_OPTIONS,
  clearDocumentRequirementsCache,
  formatFileTypesLabel,
  formatMaxSizeLabel,
  normalizeAllowedFileTypes,
} from "@/lib/document-requirements";
import { clearQuestionnaireCache } from "@/lib/questionnaire";
import { clearPublicPricingCache } from "@/lib/public-pricing";
import { SearchableMultiSelect } from "@/components/admin/SearchableMultiSelect";

const fieldClass =
  "mt-1 w-full rounded-[8px] border border-[#D9E1EA] bg-white px-3 py-2 text-[15px] leading-5 text-[#102A43] placeholder:text-[#9AA8BC] outline-none transition focus:border-[#009877] focus:ring-2 focus:ring-[#009877]/15";

const labelClass = "text-[12px] font-semibold uppercase tracking-[0.03em] text-[#486581]";

const defaultOptionsForType = (type: string): string[] => {
  if (type === "yes_no") return ["Yes", "No"];
  if (type === "text" || type === "date" || type === "country") return [];
  return ["Option 1", "Option 2"];
};

type DraftReminder = {
  key: string;
  title: string;
  delay_days: number;
  email_subject: string;
  email_body: string;
  is_active: boolean;
};

type DraftCountryPrice = {
  key: string;
  country_id: number | null;
  country_name: string;
  new_country_name: string;
  service_fee: string;
  audit_fee: string;
  is_active: boolean;
};

type FormState = {
  service_name: string;
  description: string;
  category: string;
  is_combo: boolean;
  base_fee: string;
  audit_fee: string;
  is_active: boolean;
  show_on_homepage: boolean;
};

type DraftDoc = {
  key: string;
  name: string;
  is_mandatory: boolean;
  is_active: boolean;
  allowed_file_types: string[];
  max_file_size_mb: number | null;
  description: string;
  sample: string;
  mistakes: string;
};
type DraftQuestion = {
  key: string;
  label: string;
  help_text: string;
  options: string[];
  question_type: string;
  is_required: boolean;
  is_active: boolean;
};

function typeFromCategory(category: string) {
  const key = (category || "").toLowerCase();
  if (key.includes("apostille")) return "apostille";
  if (key.includes("passport")) return "passport_renewal";
  if (key.includes("evisa") || key.includes("e-visa") || (key.includes("visa") && !key.includes("passport"))) {
    return "evisa_1year";
  }
  if (key.includes("oci")) return "new_oci";
  if (key === "audit") return "document_audit";
  return "new_oci";
}

export default function AdminNewServicePage() {
  const router = useRouter();
  const { canAccess, accessReady } = useAdminModuleAccess("/admin/services");

  const [meta, setMeta] = useState<AdminServiceMeta>({
    service_types: [],
    categories: [],
    code_keyed_types: [],
  });
  const [availableServices, setAvailableServices] = useState<AdminService[]>([]);
  const [comboComponentIds, setComboComponentIds] = useState<number[]>([]);
  const [saving, setSaving] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [section, setSection] = useState<
    "details" | "questions" | "documents" | "reminders" | "country-pricing"
  >("details");

  const [form, setForm] = useState<FormState>({
    service_name: "",
    description: "",
    category: "",
    is_combo: false,
    base_fee: "0",
    audit_fee: "",
    is_active: true,
    show_on_homepage: false,
  });

  const [draftDocs, setDraftDocs] = useState<DraftDoc[]>([]);
  const [newDocName, setNewDocName] = useState("");
  const [newDocMandatory, setNewDocMandatory] = useState(true);
  const [newDocFileTypes, setNewDocFileTypes] = useState<string[]>(["pdf", "jpg", "png"]);
  const [newDocMaxSizeMb, setNewDocMaxSizeMb] = useState("5");
  const [newDocDescription, setNewDocDescription] = useState("");

  const [draftQuestions, setDraftQuestions] = useState<DraftQuestion[]>([]);
  const [newQuestionLabel, setNewQuestionLabel] = useState("");
  const [newQuestionHelp, setNewQuestionHelp] = useState("");
  const [newQuestionType, setNewQuestionType] = useState("single");
  const [newQuestionOptions, setNewQuestionOptions] = useState<string[]>(["Yes", "No"]);
  const [newOptionInput, setNewOptionInput] = useState("");
  const [newQuestionRequired, setNewQuestionRequired] = useState(true);
  const [optionDraftByKey, setOptionDraftByKey] = useState<Record<string, string>>({});

  const [draftReminders, setDraftReminders] = useState<DraftReminder[]>([]);
  const [newReminderTitle, setNewReminderTitle] = useState("");
  const [newReminderDays, setNewReminderDays] = useState("3");
  const [newReminderSubject, setNewReminderSubject] = useState("");
  const [newReminderBody, setNewReminderBody] = useState("");
  const [expandedReminderKey, setExpandedReminderKey] = useState<string | null>(null);

  const [draftCountryPrices, setDraftCountryPrices] = useState<DraftCountryPrice[]>([]);
  const [hubCountries, setHubCountries] = useState<Array<{ id: number; name: string }>>([]);
  const [newCountryId, setNewCountryId] = useState("");
  const [newCountryServiceFee, setNewCountryServiceFee] = useState("");
  const [newCountryAuditFee, setNewCountryAuditFee] = useState("");
  const [newCountryName, setNewCountryName] = useState("");
  const [countryMode, setCountryMode] = useState<"existing" | "new">("existing");

  const loadMeta = useCallback(async () => {
    try {
      const payload = await listAdminServices({ page: 1, page_size: 200, active: "all" });
      const nextMeta = payload.meta || { service_types: [], categories: [], code_keyed_types: [] };
      setMeta(nextMeta);
      setAvailableServices(payload.services || []);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to load categories.");
    }
  }, []);

  const loadHubCountries = useCallback(async () => {
    try {
      const rows = await listAdminHubCountries();
      setHubCountries(rows.map((row) => ({ id: row.id, name: row.name })));
    } catch {
      setHubCountries([]);
    }
  }, []);

  useEffect(() => {
    if (canAccess) {
      void loadMeta();
      void loadHubCountries();
    }
  }, [canAccess, loadMeta, loadHubCountries]);

  useSetAdminPageChrome(
    canAccess
      ? {
          title: "New service",
          subtitle: "Details, questions, documents, reminders & country prices",
          icon: Layers,
          syncKey: `new-service|${form.category}|${draftQuestions.length}|${draftDocs.length}|${draftReminders.length}|${draftCountryPrices.length}|${canAccess ? 1 : 0}`,
          actions: (
            <button
              type="button"
              onClick={() => router.push("/admin/services")}
              className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#D9E1EA] bg-white px-2.5 py-1.5 text-xs font-semibold text-[#102A43] hover:bg-[#F5F7FA]"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
              Back to catalog
            </button>
          ),
        }
      : { title: "New service", icon: Layers },
  );

  const validate = () => {
    const errors: Record<string, string> = {};
    if (!form.service_name.trim()) errors.service_name = "Name is required.";
    if (form.base_fee === "" || Number.isNaN(Number(form.base_fee))) {
      errors.base_fee = "Enter a valid number.";
    }
    // Assessment fee is optional — empty means 0.
    if (form.audit_fee.trim() !== "" && Number.isNaN(Number(form.audit_fee))) {
      errors.audit_fee = "Enter a valid number.";
    }
    setFieldErrors(errors);
    if (Object.keys(errors).length) {
      setSection("details");
      return false;
    }
    return true;
  };

  const pushComposerOption = () => {
    const value = newOptionInput.trim();
    if (!value) return;
    setNewQuestionOptions((prev) => (prev.includes(value) ? prev : [...prev, value]));
    setNewOptionInput("");
  };

  const addDraftQuestion = () => {
    const label = newQuestionLabel.trim();
    if (!label) {
      toast.error("Question text is required.");
      return;
    }
    const options =
      newQuestionType === "text" || newQuestionType === "date"
        ? []
        : newQuestionType === "yes_no"
          ? ["Yes", "No"]
          : newQuestionOptions.map((item) => item.trim()).filter(Boolean);
    if (newQuestionType === "single" && options.length < 2) {
      toast.error("Add at least two choices for a multiple-choice question.");
      return;
    }
    if (newQuestionType === "country" && options.length < 1) {
      toast.error("Add at least one country.");
      return;
    }
    setDraftQuestions((prev) => [
      ...prev,
      {
        key: `draft-q-${Date.now()}-${prev.length}`,
        label,
        help_text: newQuestionHelp.trim(),
        options,
        question_type: newQuestionType,
        is_required: newQuestionRequired,
        is_active: true,
      },
    ]);
    setNewQuestionLabel("");
    setNewQuestionHelp("");
    setNewQuestionType("single");
    setNewQuestionOptions(["Yes", "No"]);
    setNewOptionInput("");
    setNewQuestionRequired(true);
  };

  const toggleNewDocFileType = (value: string) => {
    setNewDocFileTypes((prev) => {
      if (prev.includes(value)) {
        return prev.filter((item) => item !== value);
      }
      return [...prev, value];
    });
  };

  const addDraftDoc = () => {
    const name = newDocName.trim();
    if (!name) {
      toast.error("Document name is required.");
      return;
    }
    if (newDocFileTypes.length === 0) {
      toast.error("Select at least one file type.");
      return;
    }
    const maxSizeRaw = newDocMaxSizeMb.trim();
    let maxFileSizeMb: number | null = null;
    if (maxSizeRaw) {
      const parsed = Number(maxSizeRaw);
      if (!Number.isFinite(parsed) || parsed <= 0) {
        toast.error("Max size must be a positive number (MB).");
        return;
      }
      maxFileSizeMb = parsed;
    }
    setDraftDocs((prev) => [
      ...prev,
      {
        key: `draft-d-${Date.now()}-${prev.length}`,
        name,
        is_mandatory: newDocMandatory,
        is_active: true,
        allowed_file_types: [...newDocFileTypes],
        max_file_size_mb: maxFileSizeMb,
        description: newDocDescription.trim(),
        sample: "",
        mistakes: "",
      },
    ]);
    setNewDocName("");
    setNewDocMandatory(true);
    setNewDocFileTypes(["pdf", "jpg", "png"]);
    setNewDocMaxSizeMb("5");
    setNewDocDescription("");
  };

  const addDraftReminder = () => {
    const title = newReminderTitle.trim();
    const emailSubject = newReminderSubject.trim();
    const emailBody = newReminderBody.trim();
    const delayDays = Number.parseInt(newReminderDays, 10);
    if (!title) {
      toast.error("Title is required.");
      return;
    }
    if (!Number.isFinite(delayDays) || delayDays < 1) {
      toast.error("Send after (days) must be at least 1.");
      return;
    }
    if (!emailSubject) {
      toast.error("Email subject is required.");
      return;
    }
    if (!emailBody) {
      toast.error("Email message is required.");
      return;
    }
    const key = `draft-r-${Date.now()}`;
    setDraftReminders((prev) => [
      ...prev,
      {
        key,
        title,
        delay_days: delayDays,
        email_subject: emailSubject,
        email_body: emailBody,
        is_active: true,
      },
    ]);
    setExpandedReminderKey(key);
    setNewReminderTitle("");
    setNewReminderDays("3");
    setNewReminderSubject("");
    setNewReminderBody("");
  };

  const addDraftCountryPrice = () => {
    if (countryMode === "existing" && !newCountryId) {
      toast.error("Choose a country, or pick “+ New country…”.");
      return;
    }
    if (countryMode === "new" && !newCountryName.trim()) {
      toast.error("Type the country name.");
      return;
    }
    if (newCountryServiceFee.trim() === "" || Number.isNaN(Number(newCountryServiceFee))) {
      toast.error("Enter a valid service fee.");
      return;
    }
    const selected = hubCountries.find((row) => String(row.id) === newCountryId);
    const countryName =
      countryMode === "new" ? newCountryName.trim() : selected?.name || "Country";
    if (
      draftCountryPrices.some((row) =>
        countryMode === "existing"
          ? row.country_id === Number(newCountryId)
          : row.country_name.toLowerCase() === countryName.toLowerCase(),
      )
    ) {
      toast.error("That country already has a special price in this draft.");
      return;
    }
    setDraftCountryPrices((prev) => [
      ...prev,
      {
        key: `draft-c-${Date.now()}`,
        country_id: countryMode === "existing" ? Number(newCountryId) : null,
        country_name: countryName,
        new_country_name: countryMode === "new" ? newCountryName.trim() : "",
        service_fee: newCountryServiceFee,
        audit_fee: newCountryAuditFee,
        is_active: true,
      },
    ]);
    setNewCountryId("");
    setNewCountryName("");
    setNewCountryServiceFee("");
    setNewCountryAuditFee("");
    setCountryMode("existing");
  };

  const moveList = <T extends { key: string }>(
    list: T[],
    key: string,
    direction: -1 | 1,
  ): T[] => {
    const index = list.findIndex((item) => item.key === key);
    const swapWith = index + direction;
    if (index < 0 || swapWith < 0 || swapWith >= list.length) return list;
    const next = [...list];
    const tmp = next[index];
    next[index] = next[swapWith];
    next[swapWith] = tmp;
    return next;
  };

  const save = async () => {
    if (!validate()) return;
    setSaving(true);
    try {
      const created = await createAdminService({
        service_name: form.service_name.trim(),
        description: form.description.trim(),
        service_type: form.is_combo ? "combo" : typeFromCategory(form.category),
        category: form.category || null,
        combo_component_ids: form.is_combo ? comboComponentIds : [],
        base_fee: form.base_fee,
        government_fee: "0",
        total_fee: form.base_fee,
        audit_fee: form.audit_fee.trim() === "" ? "0" : form.audit_fee,
        is_active: form.is_active,
        show_on_homepage: form.show_on_homepage,
      });
      if (!created?.id) {
        throw new Error("Service was created but no id was returned.");
      }

      for (const draft of draftDocs) {
        await createAdminServiceDocument(created.id, {
          name: draft.name,
          is_mandatory: draft.is_mandatory,
          is_active: draft.is_active,
          allowed_file_types: draft.allowed_file_types,
          max_file_size_mb: draft.max_file_size_mb,
          description: draft.description,
          sample: draft.sample,
          mistakes: draft.mistakes,
        });
      }
      for (const draft of draftQuestions) {
        await createAdminServiceQuestion(created.id, {
          label: draft.label,
          help_text: draft.help_text,
          question_type: draft.question_type,
          options: draft.options,
          is_required: draft.is_required,
          is_active: draft.is_active,
        });
      }
      for (const draft of draftReminders) {
        await createAdminServiceReminder(created.id, {
          title: draft.title,
          delay_days: draft.delay_days,
          email_subject: draft.email_subject,
          email_body: draft.email_body,
          is_active: draft.is_active,
        });
      }
      for (const draft of draftCountryPrices) {
        await createAdminServiceCountryPricing(created.id, {
          ...(draft.country_id
            ? { country_id: draft.country_id }
            : { new_country_name: draft.new_country_name || draft.country_name }),
          service_fee: draft.service_fee,
          audit_fee: draft.audit_fee.trim() === "" ? null : draft.audit_fee,
          is_active: draft.is_active,
        });
      }

      clearDocumentRequirementsCache();
      clearQuestionnaireCache();
      clearPublicPricingCache();

      const extras = [
        draftQuestions.length
          ? `${draftQuestions.length} question${draftQuestions.length === 1 ? "" : "s"}`
          : "",
        draftDocs.length ? `${draftDocs.length} document${draftDocs.length === 1 ? "" : "s"}` : "",
        draftReminders.length
          ? `${draftReminders.length} reminder${draftReminders.length === 1 ? "" : "s"}`
          : "",
        draftCountryPrices.length
          ? `${draftCountryPrices.length} country price${draftCountryPrices.length === 1 ? "" : "s"}`
          : "",
      ].filter(Boolean);
      toast.success(extras.length ? `Service created with ${extras.join(" and ")}.` : "Service created.");
      router.push("/admin/services");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to create service.");
    } finally {
      setSaving(false);
    }
  };

  if (!accessReady) {
    return (
      <div className="mx-auto max-w-3xl rounded-[12px] border border-[#D9E1EA] bg-white p-6 font-body">
        <p className="text-sm text-[#627D98]">Checking access…</p>
      </div>
    );
  }

  if (!canAccess) {
    return (
      <div className="mx-auto max-w-3xl rounded-[12px] border border-[#D9E1EA] bg-white p-6 font-body">
        <h1 className="text-xl font-heading font-semibold text-[#102A43]">New service</h1>
        <p className="mt-2 text-sm text-[#627D98]">
          Access restricted. Ask an admin to grant the Services or Categories module for your role.
        </p>
      </div>
    );
  }

  const sectionOrder = ["details", "questions", "documents", "reminders", "country-pricing"] as const;
  const sectionIndex = sectionOrder.indexOf(section);

  return (
    <div className="w-full space-y-3 font-body">
      <div className="overflow-hidden rounded-[12px] border border-[#E5EAF0] bg-white">
        <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[#E5EAF0] bg-[#F8FBFA] px-4 py-3.5 lg:px-5">
          <div className="min-w-0">
            <p className="text-[12px] font-semibold uppercase tracking-[0.05em] text-[#009877]">Service catalog</p>
            <h1 className="mt-0.5 font-heading text-xl font-semibold text-[#102A43] lg:text-[22px]">
              Create a new service
            </h1>
            <p className="mt-0.5 text-[14px] text-[#627D98]">
              Same as edit: details, questions, documents, reminders, and country prices.
            </p>
          </div>
          <div className="flex flex-wrap gap-1 rounded-[10px] border border-[#E5EAF0] bg-white p-1">
            {(
              [
                { id: "details" as const, label: "Details" },
                { id: "questions" as const, label: `Questions (${draftQuestions.length})` },
                { id: "documents" as const, label: `Documents (${draftDocs.length})` },
                { id: "reminders" as const, label: `Reminders (${draftReminders.length})` },
                { id: "country-pricing" as const, label: `Country prices (${draftCountryPrices.length})` },
              ] as const
            ).map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setSection(tab.id)}
                className={`rounded-[8px] px-3 py-1.5 text-[13px] font-semibold transition ${
                  section === tab.id
                    ? "bg-[#009877] text-white"
                    : "text-[#627D98] hover:bg-[#F5F7FA] hover:text-[#334E68]"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        <div className="px-4 py-4 lg:px-5 lg:py-5">
          {section === "details" ? (
            <div className="space-y-3">
              <div className="grid gap-3 lg:grid-cols-12">
                <label className="block lg:col-span-5">
                  <span className={labelClass}>Service name</span>
                  <input
                    value={form.service_name}
                    onChange={(e) => setForm((f) => ({ ...f, service_name: e.target.value }))}
                    placeholder="e.g. New OCI Card"
                    className={fieldClass}
                  />
                  {fieldErrors.service_name ? (
                    <span className="mt-1 block text-xs text-[#B42318]">{fieldErrors.service_name}</span>
                  ) : null}
                </label>

                <label className="block lg:col-span-3">
                  <span className={labelClass}>Category <span className="font-normal text-[#829AB1]">(optional)</span></span>
                  <select
                    value={form.category}
                    onChange={(e) => setForm((f) => ({ ...f, category: e.target.value }))}
                    className={fieldClass}
                  >
                    <option value="">No category</option>
                    {meta.categories.map((row) => (
                      <option key={row.id} value={row.id}>
                        {row.label}
                      </option>
                    ))}
                  </select>
                  {fieldErrors.category ? (
                    <span className="mt-1 block text-xs text-[#B42318]">{fieldErrors.category}</span>
                  ) : null}
                </label>

                <label className="flex items-end gap-2 pb-2 lg:col-span-4">
                  <input
                    type="checkbox"
                    checked={form.is_active}
                    onChange={(e) => setForm((f) => ({ ...f, is_active: e.target.checked }))}
                    className="h-4 w-4 rounded border-[#D9E1EA]"
                  />
                  <span className="text-[14px] font-semibold text-[#334E68]">Active on site</span>
                </label>
              </div>

              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={form.is_combo}
                  onChange={(e) => setForm((f) => ({ ...f, is_combo: e.target.checked }))}
                  className="h-4 w-4 rounded border-[#D9E1EA]"
                />
                <span className="text-[14px] font-semibold text-[#334E68]">This is a Combo Package</span>
              </label>

              {form.is_combo ? (
                <label className="block">
                  <span className={labelClass}>Combo components</span>
                  <SearchableMultiSelect
                    options={availableServices
                      .filter((row) => row.service_type !== "combo")
                      .map((row) => ({ id: row.id, label: row.service_name }))}
                    selectedIds={comboComponentIds}
                    onChange={setComboComponentIds}
                  />
                </label>
              ) : null}

              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={form.show_on_homepage}
                  onChange={(e) => setForm((f) => ({ ...f, show_on_homepage: e.target.checked }))}
                  className="h-4 w-4 rounded border-[#D9E1EA]"
                />
                <span className="text-[14px] font-semibold text-[#334E68]">
                  Show on homepage pricing teaser
                </span>
              </label>

              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block">
                  <span className={labelClass}>Service fee (£)</span>
                  <input
                    type="number"
                    step="0.01"
                    value={form.base_fee}
                    onChange={(e) => setForm((f) => ({ ...f, base_fee: e.target.value }))}
                    className={fieldClass}
                  />
                  {fieldErrors.base_fee ? (
                    <span className="mt-1 block text-xs text-[#B42318]">{fieldErrors.base_fee}</span>
                  ) : null}
                </label>
                <label className="block">
                  <span className={labelClass}>Assessment fee (£)</span>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    placeholder="0"
                    value={form.audit_fee}
                    onChange={(e) => setForm((f) => ({ ...f, audit_fee: e.target.value }))}
                    className={fieldClass}
                  />
                  {fieldErrors.audit_fee ? (
                    <span className="mt-1 block text-xs text-[#B42318]">{fieldErrors.audit_fee}</span>
                  ) : (
                    <span className="mt-1 block text-xs text-[#627D98]">
                      Leave empty for £0. If set above £0, customers pay assessment first; otherwise they pay the full service fee.
                    </span>
                  )}
                </label>
              </div>

              <label className="block">
                <span className={labelClass}>Description</span>
                <textarea
                  value={form.description}
                  onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))}
                  rows={2}
                  placeholder="Short description shown to staff and customers"
                  className={fieldClass}
                />
              </label>
            </div>
          ) : null}

          {section === "questions" ? (
            <div className="grid gap-4 xl:grid-cols-12">
              <div className="space-y-3 xl:col-span-7">
                <div className="rounded-[10px] border border-[#D7E8E2] bg-[#F4FBF8] px-3.5 py-2.5">
                  <div className="flex items-start gap-2.5">
                    <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-[8px] bg-[#009877]/12 text-[#006F57]">
                      <ListChecks className="h-4 w-4" />
                    </div>
                    <div>
                      <p className="text-[15px] font-semibold text-[#102A43]">Smart questionnaire</p>
                      <p className="mt-0.5 text-[13px] leading-snug text-[#627D98]">
                        Draft questions here — saved when you create the service.
                      </p>
                    </div>
                  </div>
                </div>

                {draftQuestions.length === 0 ? (
                  <div className="rounded-[10px] border border-dashed border-[#D9E1EA] bg-[#FBFCFD] px-4 py-8 text-center">
                    <HelpCircle className="mx-auto h-5 w-5 text-[#9AA8BC]" />
                    <p className="mt-2 text-sm font-semibold text-[#334E68]">No questions yet</p>
                    <p className="mt-0.5 text-[13px] text-[#627D98]">Optional — add from the panel on the right.</p>
                  </div>
                ) : (
                  <div className="space-y-2.5">
                    {draftQuestions.map((row, index) => (
                      <div
                        key={row.key}
                        className="rounded-[10px] border border-[#E5EAF0] bg-white px-3.5 py-3"
                      >
                        <div className="flex items-start gap-2.5">
                          <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-[#EFF7F4] text-[11px] font-bold text-[#006F57]">
                            {index + 1}
                          </div>
                          <div className="min-w-0 flex-1 space-y-2.5">
                            <div>
                              <label className={labelClass}>Question text</label>
                              <textarea
                                value={row.label}
                                onChange={(e) => {
                                  const next = e.target.value;
                                  setDraftQuestions((prev) =>
                                    prev.map((item) => (item.key === row.key ? { ...item, label: next } : item)),
                                  );
                                }}
                                rows={2}
                                className={fieldClass}
                              />
                            </div>
                            <div>
                              <label className={labelClass}>Helper details</label>
                              <textarea
                                value={row.help_text}
                                onChange={(e) => {
                                  const next = e.target.value;
                                  setDraftQuestions((prev) =>
                                    prev.map((item) =>
                                      item.key === row.key ? { ...item, help_text: next } : item,
                                    ),
                                  );
                                }}
                                rows={1}
                                placeholder="Optional guidance under the question"
                                className={fieldClass}
                              />
                            </div>
                            <div className="grid gap-2.5 sm:grid-cols-2">
                              <div>
                                <label className={labelClass}>Type</label>
                                <select
                                  value={row.question_type}
                                  onChange={(e) => {
                                    const nextType = e.target.value;
                                    setDraftQuestions((prev) =>
                                      prev.map((item) =>
                                        item.key === row.key
                                          ? {
                                              ...item,
                                              question_type: nextType,
                                              options: defaultOptionsForType(nextType),
                                            }
                                          : item,
                                      ),
                                    );
                                  }}
                                  className={fieldClass}
                                >
                                  <option value="single">Multiple choice</option>
                                  <option value="yes_no">Yes / No</option>
                                  <option value="text">Free text</option>
                                  <option value="date">Date picker</option>
                                  <option value="country">Country → State</option>
                                </select>
                              </div>
                              <div className="flex items-end">
                                <button
                                  type="button"
                                  onClick={() =>
                                    setDraftQuestions((prev) =>
                                      prev.map((item) =>
                                        item.key === row.key
                                          ? { ...item, is_required: !item.is_required }
                                          : item,
                                      ),
                                    )
                                  }
                                  className={`w-full rounded-[8px] border px-3 py-2 text-sm font-semibold ${
                                    row.is_required
                                      ? "border-[#009877]/30 bg-[#E8F7F2] text-[#006F57]"
                                      : "border-[#E5EAF0] bg-white text-[#627D98]"
                                  }`}
                                >
                                  {row.is_required ? "Required" : "Optional"}
                                </button>
                              </div>
                            </div>
                            {row.question_type !== "text" && row.question_type !== "date" ? (
                              <div>
                                <label className={labelClass}>Answer choices</label>
                                <div className="mt-1 flex flex-wrap gap-1.5">
                                  {row.options.map((option, optionIndex) => (
                                    <span
                                      key={`${row.key}-${option}-${optionIndex}`}
                                      className="inline-flex items-center gap-1.5 rounded-full border border-[#D9E1EA] bg-[#F8FAFC] px-2.5 py-1 text-[13px] font-medium text-[#334E68]"
                                    >
                                      {option}
                                      {row.question_type !== "yes_no" ? (
                                        <button
                                          type="button"
                                          onClick={() =>
                                            setDraftQuestions((prev) =>
                                              prev.map((item) =>
                                                item.key === row.key
                                                  ? {
                                                      ...item,
                                                      options: item.options.filter((_, i) => i !== optionIndex),
                                                    }
                                                  : item,
                                              ),
                                            )
                                          }
                                          className="text-[#829AB1] hover:text-[#B42318]"
                                        >
                                          <X className="h-3 w-3" />
                                        </button>
                                      ) : null}
                                    </span>
                                  ))}
                                </div>
                                {row.question_type === "single" ? (
                                  <div className="mt-2">
                                    <input
                                      value={optionDraftByKey[row.key] || ""}
                                      onChange={(e) =>
                                        setOptionDraftByKey((prev) => ({ ...prev, [row.key]: e.target.value }))
                                      }
                                      onKeyDown={(e) => {
                                        if (e.key !== "Enter") return;
                                        e.preventDefault();
                                        const value = String(optionDraftByKey[row.key] || "").trim();
                                        if (!value) return;
                                        setDraftQuestions((prev) =>
                                          prev.map((item) =>
                                            item.key === row.key && !item.options.includes(value)
                                              ? { ...item, options: [...item.options, value] }
                                              : item,
                                          ),
                                        );
                                        setOptionDraftByKey((prev) => ({ ...prev, [row.key]: "" }));
                                      }}
                                      placeholder="Add choice and press Enter"
                                      className={fieldClass}
                                    />
                                  </div>
                                ) : null}
                              </div>
                            ) : null}
                          </div>
                          <div className="flex shrink-0 flex-col gap-1">
                            <button
                              type="button"
                              disabled={index === 0}
                              onClick={() => setDraftQuestions((prev) => moveList(prev, row.key, -1))}
                              className="rounded-[8px] border border-[#E5EAF0] p-1.5 disabled:opacity-30"
                            >
                              <ArrowUp className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              disabled={index === draftQuestions.length - 1}
                              onClick={() => setDraftQuestions((prev) => moveList(prev, row.key, 1))}
                              className="rounded-[8px] border border-[#E5EAF0] p-1.5 disabled:opacity-30"
                            >
                              <ArrowDown className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                setDraftQuestions((prev) => prev.filter((item) => item.key !== row.key))
                              }
                              className="rounded-[8px] border border-[#F2C7C3] p-1.5 text-[#B42318]"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="rounded-[10px] border border-[#D9E1EA] bg-[#FBFCFD] p-3.5 xl:col-span-5 xl:sticky xl:top-16 xl:self-start">
                <p className="mb-2.5 text-[15px] font-semibold text-[#102A43]">Add a question</p>
                <div className="space-y-2.5">
                  <div>
                    <label className={labelClass}>Question text</label>
                    <textarea
                      value={newQuestionLabel}
                      onChange={(e) => setNewQuestionLabel(e.target.value)}
                      rows={2}
                      placeholder="e.g. Any name changes?"
                      className={fieldClass}
                    />
                  </div>
                  <div>
                    <label className={labelClass}>Helper details</label>
                    <textarea
                      value={newQuestionHelp}
                      onChange={(e) => setNewQuestionHelp(e.target.value)}
                      rows={1}
                      placeholder="Optional tip"
                      className={fieldClass}
                    />
                  </div>
                  <div className="grid gap-2.5 sm:grid-cols-2">
                    <div>
                      <label className={labelClass}>Answer type</label>
                      <select
                        value={newQuestionType}
                        onChange={(e) => {
                          const nextType = e.target.value;
                          setNewQuestionType(nextType);
                          setNewQuestionOptions(defaultOptionsForType(nextType));
                          setNewOptionInput("");
                        }}
                        className={fieldClass}
                      >
                        <option value="single">Multiple choice</option>
                        <option value="yes_no">Yes / No</option>
                        <option value="text">Free text</option>
                        <option value="date">Date picker</option>
                        <option value="country">Country → State</option>
                      </select>
                    </div>
                    <div className="flex items-end pb-2">
                      <label className="inline-flex items-center gap-2 text-sm font-medium text-[#334E68]">
                        <input
                          type="checkbox"
                          checked={newQuestionRequired}
                          onChange={(e) => setNewQuestionRequired(e.target.checked)}
                          className="h-4 w-4 rounded border-[#D9E1EA] text-[#009877] focus:ring-[#009877]"
                        />
                        Required
                      </label>
                    </div>
                  </div>
                  {newQuestionType !== "text" && newQuestionType !== "date" ? (
                    <div>
                      <label className={labelClass}>Choices</label>
                      <div className="mt-1 mb-2 flex flex-wrap gap-1.5">
                        {newQuestionOptions.map((option, optionIndex) => (
                          <span
                            key={`${option}-${optionIndex}`}
                            className="inline-flex items-center gap-1.5 rounded-full border border-[#D9E1EA] bg-white px-2.5 py-1 text-[13px] font-medium text-[#334E68]"
                          >
                            {option}
                            {newQuestionType !== "yes_no" ? (
                              <button
                                type="button"
                                onClick={() =>
                                  setNewQuestionOptions((prev) => prev.filter((_, i) => i !== optionIndex))
                                }
                                className="text-[#829AB1] hover:text-[#B42318]"
                              >
                                <X className="h-3 w-3" />
                              </button>
                            ) : null}
                          </span>
                        ))}
                      </div>
                      {newQuestionType === "single" ? (
                        <div className="flex gap-2">
                          <input
                            value={newOptionInput}
                            onChange={(e) => setNewOptionInput(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key !== "Enter") return;
                              e.preventDefault();
                              pushComposerOption();
                            }}
                            placeholder="Choice, then Add"
                            className={fieldClass}
                          />
                          <button
                            type="button"
                            onClick={pushComposerOption}
                            disabled={!newOptionInput.trim()}
                            className="inline-flex shrink-0 items-center gap-1 rounded-[8px] border border-[#D9E1EA] bg-white px-3 py-2 text-sm font-semibold text-[#102A43] disabled:opacity-40"
                          >
                            <Plus className="h-3.5 w-3.5" /> Add
                          </button>
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                  <button
                    type="button"
                    onClick={addDraftQuestion}
                    className="inline-flex w-full items-center justify-center gap-2 rounded-[8px] bg-[#102A43] px-4 py-2.5 text-sm font-semibold text-white hover:bg-[#243B53]"
                  >
                    <Plus className="h-4 w-4" />
                    Add to draft
                  </button>
                </div>
              </div>
            </div>
          ) : null}

          {section === "documents" ? (
            <div className="space-y-3">
              <p className="text-xs text-[#627D98]">
                Optional upload specs — applicants will be validated against file type and max size.
              </p>
              <div className="space-y-3 rounded-[10px] border border-dashed border-[#D9E1EA] bg-[#FBFCFD] p-3">
                <div className="flex flex-wrap items-end gap-2">
                  <label className="min-w-[220px] flex-[2]">
                    <span className={labelClass}>Document name</span>
                    <input
                      value={newDocName}
                      onChange={(e) => setNewDocName(e.target.value)}
                      placeholder="e.g. Passport bio page"
                      className={fieldClass}
                    />
                  </label>
                  <label className="w-[120px]">
                    <span className={labelClass}>Max size (MB)</span>
                    <input
                      type="number"
                      min="0.1"
                      step="0.1"
                      value={newDocMaxSizeMb}
                      onChange={(e) => setNewDocMaxSizeMb(e.target.value)}
                      placeholder="e.g. 5"
                      className={fieldClass}
                    />
                  </label>
                  <label className="flex items-center gap-2 pb-2 text-[14px] font-semibold text-[#334E68]">
                    <input
                      type="checkbox"
                      checked={newDocMandatory}
                      onChange={(e) => setNewDocMandatory(e.target.checked)}
                      className="h-4 w-4 rounded border-[#D9E1EA]"
                    />
                    Mandatory
                  </label>
                  <button
                    type="button"
                    onClick={addDraftDoc}
                    className="inline-flex items-center gap-1 rounded-[8px] bg-[#102A43] px-3 py-2 text-sm font-semibold text-white"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    Add document
                  </button>
                </div>
                <div>
                  <span className={labelClass}>Allowed file types</span>
                  <div className="mt-1.5 flex flex-wrap gap-2">
                    {DOCUMENT_FILE_TYPE_OPTIONS.map((option) => {
                      const checked = newDocFileTypes.includes(option.value);
                      return (
                        <label
                          key={option.value}
                          className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full border px-2.5 py-1 text-[12px] font-semibold ${
                            checked
                              ? "border-[#009877]/40 bg-[#E8F7F2] text-[#006F57]"
                              : "border-[#E5EAF0] bg-white text-[#627D98]"
                          }`}
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleNewDocFileType(option.value)}
                            className="sr-only"
                          />
                          {option.label}
                        </label>
                      );
                    })}
                  </div>
                </div>
                <div>
                  <span className={labelClass}>Description</span>
                  <p className="mb-1.5 text-[11px] text-[#829AB1]">
                    Shown to the applicant on the upload page. Keep it short and clear.
                  </p>
                  <textarea
                    value={newDocDescription}
                    onChange={(e) => setNewDocDescription(e.target.value)}
                    rows={3}
                    placeholder="e.g. Clear scan of the full passport bio page with all corners visible"
                    className={fieldClass}
                  />
                </div>
              </div>

              <div className="overflow-hidden rounded-[10px] border border-[#E5EAF0]">
                <table className="w-full text-[15px]">
                  <thead className="bg-[#F5F7FA] text-[#486581]">
                    <tr>
                      <th className="px-3 py-2 text-left text-[12px] font-semibold">Name &amp; specs</th>
                      <th className="px-3 py-2 text-left text-[12px] font-semibold">Mandatory</th>
                      <th className="px-3 py-2 text-right text-[12px] font-semibold">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E5EAF0]">
                    {draftDocs.length === 0 ? (
                      <tr>
                        <td colSpan={3} className="px-3 py-6 text-center text-sm text-[#627D98]">
                          No documents yet — add one above.
                        </td>
                      </tr>
                    ) : (
                      draftDocs.map((row, index) => {
                        const rowTypes = normalizeAllowedFileTypes(row.allowed_file_types);
                        const sizeLabel = formatMaxSizeLabel(row.max_file_size_mb);
                        return (
                          <tr key={row.key}>
                            <td className="px-3 py-2">
                              <input
                                value={row.name}
                                onChange={(e) => {
                                  const next = e.target.value;
                                  setDraftDocs((prev) =>
                                    prev.map((item) => (item.key === row.key ? { ...item, name: next } : item)),
                                  );
                                }}
                                className="w-full rounded-[8px] border border-[#D9E1EA] px-2.5 py-1.5 text-[15px]"
                              />
                              <div className="mt-2 flex flex-wrap gap-1.5">
                                {DOCUMENT_FILE_TYPE_OPTIONS.map((option) => {
                                  const checked = rowTypes.includes(option.value);
                                  return (
                                    <button
                                      key={`${row.key}-${option.value}`}
                                      type="button"
                                      onClick={() => {
                                        setDraftDocs((prev) =>
                                          prev.map((item) => {
                                            if (item.key !== row.key) return item;
                                            const next = checked
                                              ? item.allowed_file_types.filter((t) => t !== option.value)
                                              : [...item.allowed_file_types, option.value];
                                            if (!next.length) {
                                              toast.error("Keep at least one file type.");
                                              return item;
                                            }
                                            return { ...item, allowed_file_types: next };
                                          }),
                                        );
                                      }}
                                      className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                                        checked
                                          ? "bg-[#009877]/12 text-[#006F57]"
                                          : "bg-[#F5F7FA] text-[#8A9BB0]"
                                      }`}
                                    >
                                      {option.label}
                                    </button>
                                  );
                                })}
                              </div>
                              <div className="mt-2 flex flex-wrap items-center gap-2">
                                <label className="inline-flex items-center gap-1.5 text-[12px] text-[#486581]">
                                  Max MB
                                  <input
                                    type="number"
                                    min="0.1"
                                    step="0.1"
                                    value={row.max_file_size_mb ?? ""}
                                    onChange={(e) => {
                                      const raw = e.target.value.trim();
                                      setDraftDocs((prev) =>
                                        prev.map((item) => {
                                          if (item.key !== row.key) return item;
                                          if (!raw) return { ...item, max_file_size_mb: null };
                                          const parsed = Number(raw);
                                          if (!Number.isFinite(parsed) || parsed <= 0) return item;
                                          return { ...item, max_file_size_mb: parsed };
                                        }),
                                      );
                                    }}
                                    className="w-[72px] rounded-[8px] border border-[#D9E1EA] px-2 py-1 text-[13px]"
                                    placeholder="—"
                                  />
                                </label>
                                <span className="text-[11px] text-[#8A9BB0]">
                                  {formatFileTypesLabel(rowTypes)}
                                  {sizeLabel ? ` · max ${sizeLabel}` : " · no size limit"}
                                </span>
                              </div>
                              <div className="mt-2">
                                <label>
                                  <span className="text-[10px] font-semibold uppercase tracking-[0.03em] text-[#8A9BB0]">
                                    Description
                                  </span>
                                  <textarea
                                    value={row.description}
                                    onChange={(e) => {
                                      const next = e.target.value;
                                      setDraftDocs((prev) =>
                                        prev.map((item) =>
                                          item.key === row.key ? { ...item, description: next } : item,
                                        ),
                                      );
                                    }}
                                    rows={3}
                                    className="mt-0.5 w-full rounded-[8px] border border-[#D9E1EA] px-2.5 py-2 text-[13px]"
                                    placeholder="Guidance shown to the applicant"
                                  />
                                </label>
                              </div>
                            </td>
                            <td className="px-3 py-2 align-top">
                              <button
                                type="button"
                                onClick={() =>
                                  setDraftDocs((prev) =>
                                    prev.map((item) =>
                                      item.key === row.key
                                        ? { ...item, is_mandatory: !item.is_mandatory }
                                        : item,
                                    ),
                                  )
                                }
                                className={`rounded-full px-2.5 py-1 text-[12px] font-semibold ${
                                  row.is_mandatory
                                    ? "bg-[#009877]/12 text-[#006F57]"
                                    : "bg-[#F5F7FA] text-[#627D98]"
                                }`}
                              >
                                {row.is_mandatory ? "Yes" : "No"}
                              </button>
                            </td>
                            <td className="px-3 py-2 align-top">
                              <div className="flex items-center justify-end gap-1">
                                <button
                                  type="button"
                                  disabled={index === 0}
                                  onClick={() => setDraftDocs((prev) => moveList(prev, row.key, -1))}
                                  className="rounded-[8px] border border-[#E5EAF0] p-1.5 disabled:opacity-30"
                                >
                                  <ArrowUp className="h-3.5 w-3.5" />
                                </button>
                                <button
                                  type="button"
                                  disabled={index === draftDocs.length - 1}
                                  onClick={() => setDraftDocs((prev) => moveList(prev, row.key, 1))}
                                  className="rounded-[8px] border border-[#E5EAF0] p-1.5 disabled:opacity-30"
                                >
                                  <ArrowDown className="h-3.5 w-3.5" />
                                </button>
                                <button
                                  type="button"
                                  onClick={() =>
                                    setDraftDocs((prev) => prev.filter((item) => item.key !== row.key))
                                  }
                                  className="rounded-[8px] border border-[#F2C7C3] p-1.5 text-[#B42318]"
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </button>
                              </div>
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

          {section === "reminders" ? (
            <div className="grid gap-4 xl:grid-cols-12">
              <div className="space-y-3 xl:col-span-7">
                <div className="rounded-[10px] border border-[#D7E8E2] bg-[#F4FBF8] px-3.5 py-2.5">
                  <div className="flex items-start gap-2.5">
                    <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-[8px] bg-[#009877]/12 text-[#006F57]">
                      <Bell className="h-4 w-4" />
                    </div>
                    <div>
                      <p className="text-[15px] font-semibold text-[#102A43]">Customer reminders</p>
                      <p className="mt-0.5 text-[13px] leading-snug text-[#627D98]">
                        Email goes this many days after the application is started. Each reminder sends once.
                        Placeholders: {"{reference_number}"}, {"{file_number}"}, {"{amount_due}"}, {"{sent_at}"}, {"{service_name}"}, {"{customer_name}"}.
                      </p>
                    </div>
                  </div>
                </div>

                {draftReminders.length === 0 ? (
                  <div className="rounded-[10px] border border-dashed border-[#D9E1EA] bg-[#FBFCFD] px-4 py-8 text-center">
                    <Bell className="mx-auto h-5 w-5 text-[#9AA8BC]" />
                    <p className="mt-2 text-sm font-semibold text-[#334E68]">No reminders yet</p>
                    <p className="mt-0.5 text-[13px] text-[#627D98]">Add one from the panel on the right.</p>
                  </div>
                ) : (
                  <div className="space-y-2.5">
                    {draftReminders.map((row, index) => {
                      const expanded = expandedReminderKey === row.key;
                      return (
                        <div
                          key={row.key}
                          className={`overflow-hidden rounded-[10px] border bg-white transition ${
                            expanded ? "border-[#009877]/40 ring-1 ring-[#009877]/15" : "border-[#E5EAF0]"
                          }`}
                        >
                          <div className="flex items-start gap-2.5 px-3.5 py-3">
                            <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-[#EFF7F4] text-[11px] font-bold text-[#006F57]">
                              {index + 1}
                            </div>
                            <div className="min-w-0 flex-1">
                              <button
                                type="button"
                                onClick={() => setExpandedReminderKey(expanded ? null : row.key)}
                                className="w-full text-left"
                              >
                                <p className="text-[14px] font-semibold leading-snug text-[#102A43]">{row.title}</p>
                                <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                                  <span className="rounded-full bg-[#F0F4F8] px-2 py-0.5 text-[11px] font-medium text-[#486581]">
                                    After {row.delay_days} day{row.delay_days === 1 ? "" : "s"}
                                  </span>
                                  <span
                                    className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                                      row.is_active ? "bg-[#E8F7F2] text-[#006F57]" : "bg-[#F5F7FA] text-[#829AB1]"
                                    }`}
                                  >
                                    {row.is_active ? "Active" : "Off"}
                                  </span>
                                </div>
                                <p className="mt-1 truncate text-[12px] text-[#829AB1]">{row.email_subject}</p>
                              </button>
                            </div>
                            <button
                              type="button"
                              onClick={() =>
                                setDraftReminders((prev) => prev.filter((item) => item.key !== row.key))
                              }
                              className="rounded-[8px] border border-[#F2C7C3] p-1.5 text-[#B42318] hover:bg-[#FFF1F0]"
                              aria-label="Delete"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </div>
                          {expanded ? (
                            <div className="space-y-3 border-t border-[#EEF2F6] bg-[#FBFCFD] px-3.5 py-3.5">
                              <div>
                                <label className={labelClass}>Title</label>
                                <input
                                  value={row.title}
                                  onChange={(e) =>
                                    setDraftReminders((prev) =>
                                      prev.map((item) =>
                                        item.key === row.key ? { ...item, title: e.target.value } : item,
                                      ),
                                    )
                                  }
                                  className={fieldClass}
                                />
                              </div>
                              <div>
                                <label className={labelClass}>Send after (days)</label>
                                <input
                                  type="number"
                                  min={1}
                                  value={row.delay_days}
                                  onChange={(e) =>
                                    setDraftReminders((prev) =>
                                      prev.map((item) =>
                                        item.key === row.key
                                          ? { ...item, delay_days: Number.parseInt(e.target.value, 10) || 1 }
                                          : item,
                                      ),
                                    )
                                  }
                                  className={fieldClass}
                                />
                              </div>
                              <div>
                                <label className={labelClass}>Email subject</label>
                                <input
                                  value={row.email_subject}
                                  onChange={(e) =>
                                    setDraftReminders((prev) =>
                                      prev.map((item) =>
                                        item.key === row.key ? { ...item, email_subject: e.target.value } : item,
                                      ),
                                    )
                                  }
                                  className={fieldClass}
                                />
                              </div>
                              <div>
                                <label className={labelClass}>Email message</label>
                                <textarea
                                  value={row.email_body}
                                  rows={5}
                                  onChange={(e) =>
                                    setDraftReminders((prev) =>
                                      prev.map((item) =>
                                        item.key === row.key ? { ...item, email_body: e.target.value } : item,
                                      ),
                                    )
                                  }
                                  className={fieldClass}
                                />
                              </div>
                              <button
                                type="button"
                                onClick={() =>
                                  setDraftReminders((prev) =>
                                    prev.map((item) =>
                                      item.key === row.key ? { ...item, is_active: !item.is_active } : item,
                                    ),
                                  )
                                }
                                className={`rounded-[8px] border px-3 py-2 text-sm font-semibold ${
                                  row.is_active
                                    ? "border-[#009877]/30 bg-[#E8F7F2] text-[#006F57]"
                                    : "border-[#E5EAF0] bg-white text-[#627D98]"
                                }`}
                              >
                                {row.is_active ? "Active" : "Off"}
                              </button>
                            </div>
                          ) : null}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className="rounded-[10px] border border-[#D9E1EA] bg-[#FBFCFD] p-3.5 xl:col-span-5 xl:sticky xl:top-16 xl:self-start">
                <p className="mb-2.5 text-[15px] font-semibold text-[#102A43]">Add a reminder</p>
                <div className="space-y-2.5">
                  <div>
                    <label className={labelClass}>Title</label>
                    <input
                      value={newReminderTitle}
                      onChange={(e) => setNewReminderTitle(e.target.value)}
                      placeholder="e.g. Upload nudge"
                      className={fieldClass}
                    />
                  </div>
                  <div>
                    <label className={labelClass}>Send after (days)</label>
                    <input
                      type="number"
                      min={1}
                      value={newReminderDays}
                      onChange={(e) => setNewReminderDays(e.target.value)}
                      className={fieldClass}
                    />
                    <p className="mt-1 text-[11px] text-[#829AB1]">
                      Email goes this many days after the application is started.
                    </p>
                  </div>
                  <div>
                    <label className={labelClass}>Email subject</label>
                    <input
                      value={newReminderSubject}
                      onChange={(e) => setNewReminderSubject(e.target.value)}
                      placeholder="What the customer sees in their inbox"
                      className={fieldClass}
                    />
                  </div>
                  <div>
                    <label className={labelClass}>Email message</label>
                    <textarea
                      value={newReminderBody}
                      onChange={(e) => setNewReminderBody(e.target.value)}
                      rows={5}
                      placeholder="Use {customer_name}, {service_name}, {reference_number}, {file_number}, {amount_due}, {sent_at}."
                      className={fieldClass}
                    />
                  </div>
                  <button
                    type="button"
                    onClick={addDraftReminder}
                    className="inline-flex w-full items-center justify-center gap-1.5 rounded-[8px] bg-[#009877] px-3 py-2.5 text-sm font-semibold text-white hover:bg-[#007B61]"
                  >
                    <Plus className="h-4 w-4" />
                    Add reminder
                  </button>
                </div>
              </div>
            </div>
          ) : null}

          {section === "country-pricing" ? (
            <div className="space-y-4">
              <div className="rounded-[10px] border border-[#D7EFE8] bg-[#F3FBF8] px-4 py-3">
                <p className="text-sm font-semibold text-[#102A43]">
                  Default price (everyone): £{form.base_fee || "—"}
                  {Number(form.audit_fee) > 0 ? ` · assessment £${form.audit_fee}` : ""}
                </p>
                <p className="mt-1 text-sm text-[#486581]">
                  Want a different price for one country? Add it below. Customers from that country see that price;
                  everyone else keeps the default.
                </p>
              </div>

              <div className="overflow-x-auto rounded-[10px] border border-[#E5EAF0]">
                <table className="min-w-full text-left text-sm">
                  <thead className="bg-[#F8FAFC] text-[12px] font-semibold uppercase tracking-wide text-[#829AB1]">
                    <tr>
                      <th className="px-3 py-2">Country</th>
                      <th className="px-3 py-2">Price (£)</th>
                      <th className="px-3 py-2">Assessment (£)</th>
                      <th className="px-3 py-2">On</th>
                      <th className="px-3 py-2" />
                    </tr>
                  </thead>
                  <tbody>
                    {draftCountryPrices.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="px-3 py-6 text-center text-[#829AB1]">
                          No special country prices yet.
                        </td>
                      </tr>
                    ) : (
                      draftCountryPrices.map((row) => (
                        <tr key={row.key} className="border-t border-[#E5EAF0]">
                          <td className="px-3 py-2 font-semibold text-[#102A43]">{row.country_name}</td>
                          <td className="px-3 py-2">
                            <input
                              type="number"
                              step="0.01"
                              value={row.service_fee}
                              onChange={(e) =>
                                setDraftCountryPrices((prev) =>
                                  prev.map((item) =>
                                    item.key === row.key ? { ...item, service_fee: e.target.value } : item,
                                  ),
                                )
                              }
                              className={fieldClass}
                            />
                          </td>
                          <td className="px-3 py-2">
                            <input
                              type="number"
                              step="0.01"
                              placeholder="Same as default"
                              value={row.audit_fee}
                              onChange={(e) =>
                                setDraftCountryPrices((prev) =>
                                  prev.map((item) =>
                                    item.key === row.key ? { ...item, audit_fee: e.target.value } : item,
                                  ),
                                )
                              }
                              className={fieldClass}
                            />
                          </td>
                          <td className="px-3 py-2">
                            <input
                              type="checkbox"
                              checked={row.is_active}
                              onChange={(e) =>
                                setDraftCountryPrices((prev) =>
                                  prev.map((item) =>
                                    item.key === row.key ? { ...item, is_active: e.target.checked } : item,
                                  ),
                                )
                              }
                              className="h-4 w-4 rounded border-[#D9E1EA]"
                              title="Turn this country price on or off"
                            />
                          </td>
                          <td className="px-3 py-2">
                            <button
                              type="button"
                              onClick={() =>
                                setDraftCountryPrices((prev) => prev.filter((item) => item.key !== row.key))
                              }
                              className="rounded-[8px] border border-[#F2C7C3] px-2.5 py-1.5 text-xs font-semibold text-[#B42318]"
                            >
                              Remove
                            </button>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>

              <div className="rounded-[10px] border border-[#E5EAF0] bg-white p-4">
                <p className="text-sm font-semibold text-[#102A43]">Add a country price</p>
                <p className="mt-1 text-xs text-[#829AB1]">
                  Pick a country from the list, or type a new country name.
                </p>
                <div className="mt-3 space-y-3">
                  <div className="grid gap-3 md:grid-cols-2">
                    <label className="block">
                      <span className={labelClass}>Pick country</span>
                      <select
                        value={countryMode === "existing" ? newCountryId : "__new__"}
                        onChange={(e) => {
                          const value = e.target.value;
                          if (value === "__new__") {
                            setCountryMode("new");
                            setNewCountryId("");
                          } else {
                            setCountryMode("existing");
                            setNewCountryId(value);
                            setNewCountryName("");
                          }
                        }}
                        className={fieldClass}
                      >
                        <option value="">Choose…</option>
                        {hubCountries
                          .filter((country) => !draftCountryPrices.some((row) => row.country_id === country.id))
                          .map((country) => (
                            <option key={country.id} value={country.id}>
                              {country.name}
                            </option>
                          ))}
                        <option value="__new__">+ New country…</option>
                      </select>
                    </label>
                    {countryMode === "new" ? (
                      <label className="block">
                        <span className={labelClass}>Country name</span>
                        <input
                          type="text"
                          value={newCountryName}
                          onChange={(e) => setNewCountryName(e.target.value)}
                          placeholder="e.g. United Arab Emirates"
                          className={fieldClass}
                        />
                      </label>
                    ) : (
                      <div className="hidden md:block" />
                    )}
                  </div>
                  <div className="grid gap-3 md:grid-cols-2">
                    <label className="block">
                      <span className={labelClass}>Price for this country (£)</span>
                      <input
                        type="number"
                        step="0.01"
                        value={newCountryServiceFee}
                        onChange={(e) => setNewCountryServiceFee(e.target.value)}
                        placeholder={form.base_fee || "0"}
                        className={fieldClass}
                      />
                    </label>
                    <label className="block">
                      <span className={labelClass}>Assessment fee (£) — optional</span>
                      <input
                        type="number"
                        step="0.01"
                        placeholder="Leave blank = use default"
                        value={newCountryAuditFee}
                        onChange={(e) => setNewCountryAuditFee(e.target.value)}
                        className={fieldClass}
                      />
                    </label>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={addDraftCountryPrice}
                  className="mt-4 inline-flex items-center gap-1.5 rounded-[8px] bg-[#009877] px-3 py-2 text-sm font-semibold text-white hover:bg-[#007B61]"
                >
                  <Plus className="h-4 w-4" />
                  Add country price
                </button>
              </div>
            </div>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#E5EAF0] bg-[#F8FAFC] px-4 py-3 lg:px-5">
          <button
            type="button"
            onClick={() => router.push("/admin/services")}
            className="rounded-[8px] border border-[#D9E1EA] bg-white px-4 py-2 text-sm font-semibold text-[#102A43] hover:bg-[#F5F7FA]"
          >
            Cancel
          </button>
          <div className="flex flex-wrap items-center gap-2">
            {sectionIndex > 0 ? (
              <button
                type="button"
                onClick={() => setSection(sectionOrder[sectionIndex - 1])}
                className="rounded-[8px] border border-[#D9E1EA] bg-white px-4 py-2 text-sm font-semibold text-[#102A43]"
              >
                Back
              </button>
            ) : null}
            {sectionIndex < sectionOrder.length - 1 ? (
              <button
                type="button"
                onClick={() => setSection(sectionOrder[sectionIndex + 1])}
                className="rounded-[8px] border border-[#009877]/30 bg-[#E8F7F2] px-4 py-2 text-sm font-semibold text-[#006F57]"
              >
                Continue
              </button>
            ) : null}
            <button
              type="button"
              disabled={saving}
              onClick={() => void save()}
              className="rounded-[8px] bg-[#009877] px-4 py-2 text-sm font-semibold text-white hover:bg-[#007B61] disabled:opacity-60"
            >
              {saving ? "Creating…" : "Create service"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
