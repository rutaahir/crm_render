import type { FaqItem } from "@/lib/data/faqs";
import { FAQ_ITEMS } from "@/lib/data/faqs";
import { apostilleFaqItems } from "@/lib/data/apostille";
import { categoryForServiceType } from "@/lib/public-pricing";

export type ServiceFaqItem = FaqItem;

const GENERIC_FAQS: ServiceFaqItem[] = [
  FAQ_ITEMS[0],
  {
    question: "How do I start this application?",
    answer:
      "Open the service page, review the checklist and fee, then click Start application. You will log in or create an account, answer a few questions, upload documents, and follow guided next steps.",
  },
  FAQ_ITEMS[8],
  FAQ_ITEMS[9],
];

const OCI_SHARED: ServiceFaqItem[] = [
  {
    question: "Who can apply for OCI from the UK or US?",
    answer:
      "OCI is for foreign nationals of Indian origin and eligible family members. We confirm eligibility during your checklist — including children born abroad and some spouse routes.",
  },
  {
    question: "Are government and VFS fees included?",
    answer:
      "No. FlyOCI’s published service fee covers our support. Government, VFS, appointment and courier fees are paid separately as per current official rules.",
  },
  {
    question: "How long does an OCI application take?",
    answer:
      "Timelines vary by case type, appointment availability and official processing. We prepare your file quickly so delays are less likely at submission.",
  },
];

const BY_SERVICE_TYPE: Record<string, ServiceFaqItem[]> = {
  new_oci: [
    {
      question: "What is a New OCI application?",
      answer:
        "A first-time OCI card application for eligible people of Indian origin who hold foreign nationality. FlyOCI handles forms, document checks and process guidance from start to finish.",
    },
    {
      question: "Do children born abroad need a New OCI?",
      answer:
        "Often yes, if they are eligible through a parent. We check parent documents, birth records and name spellings before you file.",
    },
    ...OCI_SHARED,
  ],
  oci_renewal: [
    {
      question: "When do I need OCI renewal or transfer?",
      answer:
        "Usually when your passport has changed or your OCI card needs re-issue. Choosing the wrong route is a common delay — we check renewal vs transfer first.",
    },
    {
      question: "Do I need my old OCI card?",
      answer:
        "Yes. Upload a clear copy of your existing OCI card or file details so we can match names, numbers and the new passport.",
    },
    ...OCI_SHARED,
  ],
  oci_update: [
    {
      question: "What is an OCI update (gratis)?",
      answer:
        "A portal update for changes such as a new passport, address or personal details. Government fee is often nil, but the process is still technical — we complete it with you.",
    },
    {
      question: "Is a photo still required for an OCI update?",
      answer:
        "Usually yes. Photo and signature format errors are a common rejection. We check specifications before upload.",
    },
    ...OCI_SHARED,
  ],
  evisa_1year: [
    {
      question: "What is included in Indian e-Visa support?",
      answer:
        "We confirm the right visa type, complete the online form, check your passport scan and photograph, and guide you through approval and entry conditions.",
    },
    {
      question: "Why are e-Visa photos rejected?",
      answer:
        "Common issues are background colour, crop, glasses, shadows or file size. We check your photograph against current specs before submission.",
    },
    {
      question: "Do you include the government fee?",
      answer:
        "Published e-Visa totals typically include our service fee plus government fee guidance. Exact government charges can change — we confirm at application time.",
    },
  ],
  evisa_5year: [
    {
      question: "Who should choose the 5-year Indian e-Visa?",
      answer:
        "Frequent travellers who want longer validity. We still check eligibility, passport remaining validity and photo specs before filing.",
    },
    {
      question: "Can I switch between 1-year and 5-year?",
      answer:
        "Yes — we confirm the better option from your travel plan before you pay. Start from this page and select the e-Visa type in the application.",
    },
    {
      question: "Do you include the government fee?",
      answer:
        "Published e-Visa totals typically include our service fee plus government fee guidance. Exact government charges can change — we confirm at application time.",
    },
  ],
  passport_renewal: [
    {
      question: "Can you renew an Indian passport from the UK or US?",
      answer:
        "Yes. We help with the correct category, document set, photo/signature checks and VFS or consulate guidance for UK and US residents.",
    },
    {
      question: "Do I need to scan every passport page?",
      answer:
        "Usually yes for the current booklet. Missing pages are a common delay. We give you a clear upload checklist for your category.",
    },
    {
      question: "Is Tatkal available?",
      answer:
        "Tatkal depends on eligibility and centre rules. We confirm the right category before you pay extra official fees.",
    },
  ],
  apostille: apostilleFaqItems,
  apostille_marriage: [
    {
      question: "Do I need an apostille on my marriage certificate?",
      answer:
        "Often yes if you will use it in another country for OCI, visa or legal processes. We confirm the route from the issuing country and destination.",
    },
    ...apostilleFaqItems,
  ],
  apostille_birth: [
    {
      question: "Why apostille a birth certificate?",
      answer:
        "Birth certificates are commonly apostilled for children’s OCI, dependent visas and overseas registrations. A full, clear copy is required.",
    },
    ...apostilleFaqItems,
  ],
  apostille_death: [
    {
      question: "When is a death certificate apostille needed?",
      answer:
        "When the certificate must be accepted for legal, succession or overseas paperwork. We check the copy and applicant ID before filing.",
    },
    ...apostilleFaqItems,
  ],
  uk_passport_renewal: [
    {
      question: "Do you renew UK passports yourselves?",
      answer:
        "We provide guided support and document checks. Official UK passport fees and HM Passport Office rules still apply.",
    },
  ],
  morocco_turkey_evisa: [
    {
      question: "Can you help with both Morocco and Turkey e-Visas?",
      answer:
        "Yes. Start this service and we confirm which country you are travelling to, then complete the matching form and photo checks.",
    },
  ],
  pan_card: [
    {
      question: "Can NRIs apply for a PAN card from the UK or US?",
      answer:
        "Yes. We guide the overseas PAN route, including identity and address documents. Official processing is still done by the issuing authority.",
    },
  ],
};

const BY_CATEGORY: Record<string, ServiceFaqItem[]> = {
  oci: [
    {
      question: "Which OCI service do I need?",
      answer:
        "New OCI is for first-time cards. Renewal/transfer is for a new passport or re-issue. Update is for portal changes such as address or passport particulars. We confirm the route in your checklist.",
    },
    ...OCI_SHARED,
  ],
  evisa: [
    {
      question: "What is included in Indian e-Visa support?",
      answer:
        "We confirm the right visa type, complete the online form, check your passport scan and photograph, and guide you through approval.",
    },
    {
      question: "Why are e-Visa photos rejected?",
      answer:
        "Common issues are background colour, crop, glasses, shadows or file size. We check your photograph against current specs before submission.",
    },
  ],
  passport: [
    {
      question: "Can you help with Indian passport work from the UK or US?",
      answer:
        "Yes. We support passport renewal and related document routes with a published service fee and a guided checklist.",
    },
  ],
  apostille: apostilleFaqItems,
};

function normalizeType(serviceType?: string): string {
  return String(serviceType || "")
    .trim()
    .toLowerCase()
    .replace(/[\s-]+/g, "_");
}

function uniqueFaqs(items: ServiceFaqItem[]): ServiceFaqItem[] {
  const seen = new Set<string>();
  const result: ServiceFaqItem[] = [];
  for (const item of items) {
    const key = item.question.trim().toLowerCase();
    if (!key || seen.has(key)) continue;
    seen.add(key);
    result.push(item);
  }
  return result;
}

export function faqsForServiceType(serviceType?: string, serviceName?: string): ServiceFaqItem[] {
  const key = normalizeType(serviceType);
  const named = (serviceName || "").trim();
  const specific = (key && BY_SERVICE_TYPE[key]) || [];
  const category = key ? BY_CATEGORY[categoryForServiceType(key)] || [] : [];
  const intro =
    named && !specific.length
      ? [
          {
            question: `What does FlyOCI do for ${named}?`,
            answer: `We handle forms, document checks and next-step guidance for ${named} so UK and US applicants avoid delays and back-and-forth.`,
          },
        ]
      : [];

  return uniqueFaqs([...intro, ...specific, ...category, ...GENERIC_FAQS]);
}

export function faqsFromDocuments(
  docs: Array<{ name: string; is_mandatory: boolean }>,
  serviceName?: string,
): ServiceFaqItem[] {
  if (!docs.length) return [];
  const name = (serviceName || "this service").trim() || "this service";
  const required = docs.filter((row) => row.is_mandatory).map((row) => row.name);
  const optional = docs.filter((row) => !row.is_mandatory).map((row) => row.name);
  const items: ServiceFaqItem[] = [];
  if (required.length) {
    items.push({
      question: `What documents are required for ${name}?`,
      answer: `Typical required documents include: ${required.join(", ")}. We confirm the exact checklist for your case when you start the application.`,
    });
  }
  if (optional.length) {
    items.push({
      question: "Are any documents optional?",
      answer: `Some documents are only needed in certain cases, such as: ${optional.join(", ")}. A few questions at the start tell us which of these apply to you.`,
    });
  }
  return items;
}
