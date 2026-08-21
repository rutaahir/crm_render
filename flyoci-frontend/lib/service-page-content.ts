import {
  fetchDocumentRequirements,
  type DocumentRequirementRow,
} from "@/lib/document-requirements";
import { faqsForServiceType, faqsFromDocuments, type ServiceFaqItem } from "@/lib/data/service-faqs";

export type ServicePageDoc = {
  code: string;
  name: string;
  description: string;
  is_mandatory: boolean;
  conditional: boolean;
};

const FALLBACK_DOCS: Record<string, ServicePageDoc[]> = {
  new_oci: [
    { code: "passport", name: "Current Passport Bio Page", description: "Clear scan of the current passport photo page.", is_mandatory: true, conditional: false },
    { code: "proof-origin", name: "Proof of Indian Origin", description: "Birth certificate, old Indian passport, or parent proof as applicable.", is_mandatory: true, conditional: false },
    { code: "photo", name: "OCI Photo", description: "Recent photograph meeting OCI specifications.", is_mandatory: true, conditional: false },
    { code: "address", name: "UK / US Address Proof", description: "Utility bill, council tax, or residence document.", is_mandatory: true, conditional: false },
  ],
  oci_renewal: [
    { code: "current-passport", name: "Current Passport Bio Page", description: "Passport page with current details.", is_mandatory: true, conditional: false },
    { code: "old-oci", name: "Old OCI Card / Details", description: "Existing OCI card or reference copy.", is_mandatory: true, conditional: false },
    { code: "new-passport", name: "New Passport Details", description: "New passport biodata page if your passport changed.", is_mandatory: true, conditional: false },
    { code: "photo-renewal", name: "Recent Photo", description: "Current photo according to OCI standards.", is_mandatory: true, conditional: false },
  ],
  oci_update: [
    { code: "oci-card", name: "OCI Card / Reference", description: "Existing OCI card or file reference.", is_mandatory: true, conditional: false },
    { code: "updated-passport", name: "Updated Passport", description: "New passport bio page if the passport changed.", is_mandatory: true, conditional: false },
    { code: "address-update", name: "Address / Status Proof", description: "Residence proof or supporting update document.", is_mandatory: true, conditional: false },
    { code: "update-photo", name: "Passport Size Photo", description: "Current compliant photo for the update.", is_mandatory: true, conditional: false },
  ],
  evisa_1year: [
    { code: "passport_bio_page", name: "Passport bio page", description: "Clear scan of the passport biodata page.", is_mandatory: true, conditional: false },
    { code: "applicant_photograph", name: "Applicant photograph", description: "Recent photograph meeting e-Visa specifications.", is_mandatory: true, conditional: false },
  ],
  evisa_5year: [
    { code: "passport_bio_page", name: "Passport bio page", description: "Clear scan of the passport biodata page.", is_mandatory: true, conditional: false },
    { code: "applicant_photograph", name: "Applicant photograph", description: "Recent photograph meeting e-Visa specifications.", is_mandatory: true, conditional: false },
  ],
  passport_renewal: [
    { code: "current-passport-all-pages", name: "Current Indian passport (all pages)", description: "Full booklet scan to verify identity and stamping history.", is_mandatory: true, conditional: false },
    { code: "old-expired-passport", name: "Old or expired passport (if any)", description: "Previous passport linkage for renewal continuity.", is_mandatory: false, conditional: true },
    { code: "address-proof", name: "Proof of address", description: "UK/US utility bill or bank statement.", is_mandatory: true, conditional: false },
    { code: "recent-photo-35x45", name: "Recent passport photograph", description: "White background, 35mm x 45mm.", is_mandatory: true, conditional: false },
  ],
  apostille: [
    { code: "document-copy", name: "Document copy for Apostille", description: "The document that requires apostille or legalisation.", is_mandatory: true, conditional: false },
    { code: "identity-proof", name: "Applicant ID proof", description: "Passport or national ID of the applicant.", is_mandatory: true, conditional: false },
    { code: "address-proof", name: "Current address proof", description: "Recent utility bill, bank statement, or residence document.", is_mandatory: true, conditional: false },
    { code: "authorization-letter", name: "Authorization letter (if applicable)", description: "Needed when someone applies on the applicant’s behalf.", is_mandatory: false, conditional: true },
  ],
};

function fallbackDocsFor(serviceType: string): ServicePageDoc[] {
  const key = serviceType.trim().toLowerCase().replace(/[\s-]+/g, "_");
  if (FALLBACK_DOCS[key]) return FALLBACK_DOCS[key];
  if (key.includes("oci")) return FALLBACK_DOCS.new_oci;
  if (key.startsWith("evisa")) return FALLBACK_DOCS.evisa_1year;
  if (key.includes("passport")) return FALLBACK_DOCS.passport_renewal;
  if (key.includes("apostille")) return FALLBACK_DOCS.apostille;
  return [];
}

function toPageDoc(row: DocumentRequirementRow): ServicePageDoc {
  return {
    code: row.code,
    name: row.name,
    description: (row.description || "").trim(),
    is_mandatory: Boolean(row.is_mandatory),
    conditional: Boolean(row.show_when_question_code),
  };
}

export async function loadServicePageDocs(serviceTypes: string[]): Promise<ServicePageDoc[]> {
  const types = [...new Set(serviceTypes.map((value) => String(value || "").trim()).filter(Boolean))];
  if (!types.length) return [];

  const nested = await Promise.all(types.map((type) => fetchDocumentRequirements(type)));
  const seen = new Set<string>();
  const docs: ServicePageDoc[] = [];
  for (const row of nested.flat()) {
    if (!row || row.is_active === false) continue;
    const key = `${row.code || ""}|${row.name || ""}`.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    docs.push(toPageDoc(row));
  }
  if (docs.length) return docs;

  const seenFallback = new Set<string>();
  const fallback: ServicePageDoc[] = [];
  for (const type of types) {
    for (const row of fallbackDocsFor(type)) {
      const key = `${row.code}|${row.name}`.toLowerCase();
      if (seenFallback.has(key)) continue;
      seenFallback.add(key);
      fallback.push(row);
    }
  }
  return fallback;
}

export async function loadServicePageExtras(options: {
  serviceType?: string;
  extraServiceTypes?: string[];
  serviceName?: string;
}): Promise<{ docs: ServicePageDoc[]; faqs: ServiceFaqItem[] }> {
  const types = [
    options.serviceType,
    ...(options.extraServiceTypes || []),
  ].filter((value): value is string => Boolean(value));
  const docs = await loadServicePageDocs(types);
  const faqs = [
    ...faqsFromDocuments(docs, options.serviceName),
    ...faqsForServiceType(options.serviceType, options.serviceName),
  ];
  const seen = new Set<string>();
  const unique: ServiceFaqItem[] = [];
  for (const item of faqs) {
    const key = item.question.trim().toLowerCase();
    if (!key || seen.has(key)) continue;
    seen.add(key);
    unique.push(item);
  }
  return { docs, faqs: unique };
}
