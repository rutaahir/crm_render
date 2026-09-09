import type { CatalogService } from "@/lib/public-pricing";
import { formatGbp, hrefForServiceType, startHrefForCatalogService, startHrefForServiceType } from "@/lib/public-pricing";

export type ServiceLandingCopy = {
  eyebrow: string;
  title: string;
  description: string;
  highlights: Array<{ label: string; value: string }>;
  bulletPoints?: string[];
  whoFor: { title: string; items: string[]; footnote?: string };
  whatYouGet: { title: string; items: string[] };
  whatWeDo?: { title: string; items: string[]; footnote?: string };
  processSteps: string[];
  seoTitle: string;
  seoDescription: string;
  keywords: string[];
};

function normalizeType(serviceType?: string): string {
  return String(serviceType || "")
    .trim()
    .toLowerCase()
    .replace(/[\s-]+/g, "_");
}

const DEFAULT_HIGHLIGHTS = [
  { label: "Region", value: "UK & US Applicants" },
  { label: "Support", value: "Guided end-to-end" },
  { label: "Process", value: "Start directly online" },
];

const COPY: Record<string, Partial<ServiceLandingCopy> & { title: string; description: string }> = {
  apostille_marriage: {
    eyebrow: "Apostille Service",
    title: "Marriage Certificate Apostille",
    description:
      "Get a marriage certificate apostilled for use in India, OCI, visa or overseas legal processes. FlyOCI checks the document, confirms the route and handles the guided filing.",
    highlights: [
      { label: "Document", value: "Marriage certificate" },
      { label: "Use", value: "OCI, visa, legal" },
      { label: "Region", value: "UK & US" },
    ],
    bulletPoints: [
      "Confirm whether notarisation is needed for your certificate",
      "Clear scan and identity checklist before you pay",
      "Same guided journey as other FlyOCI apostille services",
    ],
    whoFor: {
      title: "Who this is for",
      items: [
        "Couples using a marriage certificate for OCI or visa files",
        "UK or US residents who need the certificate accepted in India",
        "Applicants who want the legalisation route confirmed before filing",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "Marriage certificate apostille guidance",
        "Document readiness checks",
        "Published catalog fee at checkout",
        "Dashboard tracking after you start",
      ],
    },
    processSteps: [
      "Open the marriage certificate apostille page",
      "Start the application and upload the certificate",
      "Optional early assessment, then pay the catalog fee",
      "We process and you track status from your dashboard",
    ],
    seoTitle: "Marriage Certificate Apostille UK & US",
    seoDescription:
      "Apostille a marriage certificate with FlyOCI. Document checks, catalog fees and guided legalisation for OCI, visa and overseas use from the UK or US.",
    keywords: ["marriage certificate apostille", "apostille marriage certificate UK", "OCI marriage certificate"],
  },
  apostille_birth: {
    eyebrow: "Apostille Service",
    title: "Birth Certificate Apostille",
    description:
      "Apostille a birth certificate for children, OCI, dependent applications or overseas use. We check the copy, confirm the legalisation route and guide you through checkout.",
    highlights: [
      { label: "Document", value: "Birth certificate" },
      { label: "Use", value: "OCI, children, visa" },
      { label: "Region", value: "UK & US" },
    ],
    bulletPoints: [
      "Used often for children born abroad and OCI files",
      "We flag missing pages, poor scans or name mismatches",
      "Catalog fee shown before you pay",
    ],
    whoFor: {
      title: "Who this is for",
      items: [
        "Parents apostilling a child’s birth certificate",
        "OCI or visa files that need a legalised birth record",
        "UK and US residents sending the certificate for use in India",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "Birth certificate apostille support",
        "Scan and identity checklist",
        "Clear published pricing",
        "Progress updates from your file",
      ],
    },
    processSteps: [
      "Choose birth certificate apostille",
      "Upload a full, clear certificate copy",
      "Pay the published fee after optional assessment",
      "Track legalisation progress in your dashboard",
    ],
    seoTitle: "Birth Certificate Apostille UK & US",
    seoDescription:
      "Apostille a birth certificate with FlyOCI for OCI, visa or overseas use. Document checks and catalog fees for UK and US applicants.",
    keywords: ["birth certificate apostille", "apostille birth certificate UK", "OCI birth certificate"],
  },
  apostille_death: {
    eyebrow: "Apostille Service",
    title: "Death Certificate Apostille",
    description:
      "Apostille a death certificate for legal, succession or overseas paperwork. FlyOCI confirms the document route and helps you file with a clear checklist.",
    highlights: [
      { label: "Document", value: "Death certificate" },
      { label: "Use", value: "Legal & overseas" },
      { label: "Region", value: "UK & US" },
    ],
    bulletPoints: [
      "Full certificate copy and applicant ID required",
      "We confirm if extra legalisation steps apply",
      "Tracked from start through completion",
    ],
    whoFor: {
      title: "Who this is for",
      items: [
        "Families needing a death certificate accepted overseas",
        "Legal or succession files that require apostille",
        "UK and US residents who want a guided legalisation process",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "Death certificate apostille guidance",
        "Document and ID checks",
        "Catalog fee at checkout",
        "Secure handling and status tracking",
      ],
    },
    processSteps: [
      "Start the death certificate apostille application",
      "Upload the certificate and ID proof",
      "Pay the published service fee",
      "Follow progress from your FlyOCI dashboard",
    ],
    seoTitle: "Death Certificate Apostille UK & US",
    seoDescription:
      "Apostille a death certificate with FlyOCI. Guided document checks and catalog fees for legal and overseas use from the UK or US.",
    keywords: ["death certificate apostille", "apostille death certificate UK"],
  },
  uk_passport_renewal: {
    eyebrow: "Other Services",
    title: "UK Passport Renewal Support",
    description:
      "Guidance for UK passport renewal when you also need India-related documents or travel paperwork. FlyOCI helps you prepare the right supporting set and next steps.",
    whoFor: {
      title: "Who this is for",
      items: [
        "UK passport holders renewing from the UK or abroad",
        "Families handling UK and India documents together",
        "Applicants who want a checklist before they file",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "Renewal category and document guidance",
        "Photo and ID checks where relevant",
        "Clear published fee when listed",
        "Support alongside other FlyOCI services",
      ],
    },
    processSteps: [
      "Open UK passport renewal support",
      "Share your current passport details",
      "Upload supporting documents",
      "We guide the official next step",
    ],
    seoTitle: "UK Passport Renewal Help",
    seoDescription:
      "UK passport renewal support from FlyOCI, with document checks and guided next steps for UK and US-based applicants.",
    keywords: ["UK passport renewal", "British passport renewal help"],
  },
  morocco_turkey_evisa: {
    eyebrow: "Other Services",
    title: "Morocco or Turkey e-Visa",
    description:
      "e-Visa support for Morocco or Turkey travel — form filling, passport and photo checks, and clear next steps so you submit with fewer rejections.",
    whoFor: {
      title: "Who this is for",
      items: [
        "Travellers applying for a Morocco or Turkey e-Visa",
        "UK and US residents who want form and photo checks",
        "Applicants who prefer one guided process",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "Right visa type confirmation",
        "Passport and photograph review",
        "Online form support",
        "Status guidance after submission",
      ],
    },
    processSteps: [
      "Choose Morocco or Turkey e-Visa",
      "Confirm travel dates and passport validity",
      "Upload photo and passport scan",
      "We complete and guide submission",
    ],
    seoTitle: "Morocco & Turkey e-Visa Application Help",
    seoDescription:
      "FlyOCI helps UK and US travellers with Morocco or Turkey e-Visa forms, passport scans and photo checks.",
    keywords: ["Morocco e-Visa", "Turkey e-Visa", "e visa Morocco UK"],
  },
  pan_card: {
    eyebrow: "Other Services",
    title: "PAN Card Application Support",
    description:
      "PAN card application help for NRIs and UK/US residents who need an Indian PAN. We guide documents, form details and the correct filing route.",
    whoFor: {
      title: "Who this is for",
      items: [
        "NRIs applying for a PAN card from the UK or US",
        "Applicants who need document and form checks",
        "People combining PAN with OCI or tax paperwork",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "PAN application document checklist",
        "Form filling support",
        "ID and address proof checks",
        "Clear next steps after filing",
      ],
    },
    processSteps: [
      "Start the PAN card service",
      "Upload ID, photo and address proof",
      "We prepare the application",
      "You complete official payment or signatures as required",
    ],
    seoTitle: "PAN Card Application Service for NRIs",
    seoDescription:
      "NRI PAN card application support from FlyOCI — document checklist, form help and guided filing for UK and US residents.",
    keywords: ["PAN card NRI", "PAN card application UK", "Indian PAN card overseas"],
  },
  express_file: {
    eyebrow: "Other Services",
    title: "Express File Support",
    description:
      "Faster handling as an add-on where offered. Express is confirmed at checkout for eligible services — we tell you if it applies to your file.",
    whoFor: {
      title: "Who this is for",
      items: [
        "Applicants with a tight travel or appointment deadline",
        "Cases where catalog express handling is available",
        "Customers who want priority preparation",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "Priority file preparation where offered",
        "Same document checks as the standard journey",
        "Fee confirmed at checkout",
        "Clear timeline expectations",
      ],
    },
    processSteps: [
      "Start your main service application",
      "Choose express at checkout if offered",
      "Upload documents promptly",
      "We prioritise preparation of your file",
    ],
    seoTitle: "Express File Handling — FlyOCI",
    seoDescription:
      "Express file handling with FlyOCI where offered at checkout. Faster preparation for eligible OCI, visa and document services.",
    keywords: ["express OCI", "priority visa processing"],
  },
  e_oci: {
    eyebrow: "OCI Service",
    title: "e-OCI Application Support",
    description:
      "e-OCI support for eligible applicants using the online OCI route. We check documents, complete portal work and guide you through submission.",
    whoFor: {
      title: "Who this is for",
      items: [
        "Applicants using the e-OCI / online OCI route",
        "UK and US residents who want portal and photo checks",
        "People unsure whether e-OCI or a full new OCI applies",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "Route confirmation (e-OCI vs other OCI types)",
        "Document and photo specification checks",
        "Portal form support",
        "Ongoing help until the next official step",
      ],
    },
    processSteps: [
      "Start e-OCI from this page",
      "Answer a few eligibility questions",
      "Upload the checklist documents",
      "We complete portal work and guide submission",
    ],
    seoTitle: "e-OCI Application Help UK & US",
    seoDescription:
      "e-OCI application support from FlyOCI. Document checks, portal guidance and clear fees for UK and US residents.",
    keywords: ["e-OCI", "e OCI application", "online OCI UK"],
  },
  oci_through_spouse: {
    eyebrow: "OCI Service",
    title: "OCI Through Spouse",
    description:
      "OCI through a foreign spouse of an Indian origin / OCI holder. We check marriage evidence, eligibility and the document set before you file.",
    whoFor: {
      title: "Who this is for",
      items: [
        "Foreign spouses of Indian origin or OCI holders",
        "Couples applying from the UK or US",
        "Applicants who need marriage and identity documents checked",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "Spouse-route eligibility check",
        "Marriage certificate and ID checklist",
        "Form and portal support",
        "Guidance until submission",
      ],
    },
    processSteps: [
      "Start OCI through spouse",
      "Share spouse and marriage details",
      "Upload certificates and passports",
      "We prepare and guide the OCI filing",
    ],
    seoTitle: "OCI Through Spouse Application UK & US",
    seoDescription:
      "Apply for OCI through spouse with FlyOCI. Marriage document checks and guided filing for UK and US applicants.",
    keywords: ["OCI through spouse", "OCI for foreign spouse", "OCI marriage"],
  },
  oci_link_passport: {
    eyebrow: "OCI Service",
    title: "OCI Link Current Passport",
    description:
      "Link your current passport to an existing OCI record. We handle the portal update, document checks and common photo or number mismatches.",
    whoFor: {
      title: "Who this is for",
      items: [
        "OCI holders with a new or current passport to link",
        "Applicants told to update passport particulars online",
        "UK and US residents who want the portal work done correctly",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "Passport-to-OCI linking support",
        "Old OCI and new passport checks",
        "Portal completion",
        "Avoidable error prevention",
      ],
    },
    processSteps: [
      "Start OCI link current passport",
      "Upload current passport and OCI details",
      "We complete the portal update",
      "You receive confirmation of next steps",
    ],
    seoTitle: "OCI Link Current Passport",
    seoDescription:
      "Link your current passport to your OCI with FlyOCI. Portal updates and document checks for UK and US OCI holders.",
    keywords: ["OCI link passport", "OCI new passport", "update OCI passport"],
  },
  oci_surrender_bundle: {
    eyebrow: "OCI Service",
    title: "Surrender and OCI Bundle",
    description:
      "Indian passport surrender together with a new OCI application, as a bundled process. We sequence both so documents and names stay consistent.",
    whoFor: {
      title: "Who this is for",
      items: [
        "People who still hold an Indian passport and need to surrender it",
        "Applicants moving to OCI after acquiring foreign nationality",
        "Families who want both steps handled in one file",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "Surrender certificate guidance",
        "New OCI document set",
        "Coordinated forms so names match",
        "End-to-end support for both steps",
      ],
    },
    processSteps: [
      "Start the surrender and OCI bundle",
      "Upload Indian and foreign passports",
      "We prepare surrender then OCI steps",
      "You complete official fees as required",
    ],
    seoTitle: "Surrender Indian Passport and OCI Bundle",
    seoDescription:
      "Surrender your Indian passport and apply for OCI in one FlyOCI bundle. Coordinated documents and forms for UK and US applicants.",
    keywords: ["surrender Indian passport", "OCI after naturalisation", "surrender certificate OCI"],
  },
  police_clearance: {
    eyebrow: "Passport & Consular",
    title: "Police Clearance Certificate",
    description:
      "Police clearance / PCC support for visa, residency or background checks. We confirm the issuing route and the document set before you apply.",
    whoFor: {
      title: "Who this is for",
      items: [
        "Applicants who need an Indian PCC from the UK or US",
        "Visa or residency files that request a police certificate",
        "People who want the application category confirmed first",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "PCC route and centre guidance",
        "Passport and address proof checks",
        "Form filling support",
        "Clear catalog or checkout fee",
      ],
    },
    processSteps: [
      "Start police clearance support",
      "Confirm why you need the PCC",
      "Upload passport and address proof",
      "We prepare the application path",
    ],
    seoTitle: "Indian Police Clearance Certificate (PCC)",
    seoDescription:
      "Indian police clearance certificate support from FlyOCI for UK and US residents — documents, forms and filing guidance.",
    keywords: ["Indian PCC", "police clearance certificate India", "PCC UK"],
  },
  birth_reg_minor_passport: {
    eyebrow: "Passport Service",
    title: "Birth Registration and Minor Passport",
    description:
      "Birth registration for a child born abroad plus a minor Indian passport where eligible. We check parent documents, the birth record and the passport set.",
    whoFor: {
      title: "Who this is for",
      items: [
        "Parents registering a child’s birth with Indian authorities",
        "Families applying for a minor Indian passport",
        "UK and US residents who need both steps coordinated",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "Birth registration checklist",
        "Minor passport document set",
        "Parent ID and marriage document checks",
        "Guided filing sequence",
      ],
    },
    processSteps: [
      "Start birth registration and minor passport",
      "Upload the birth certificate and parent passports",
      "We confirm the correct sequence",
      "You follow appointment or courier steps as advised",
    ],
    seoTitle: "Birth Registration and Minor Indian Passport",
    seoDescription:
      "Register a child’s birth and apply for a minor Indian passport with FlyOCI. Coordinated documents for UK and US families.",
    keywords: ["birth registration India", "minor Indian passport", "child passport NRI"],
  },
  surrender_indian_passport: {
    eyebrow: "Passport Service",
    title: "Surrender of Indian Passport",
    description:
      "Surrender of an Indian passport after acquiring foreign nationality. We prepare the surrender file, match names and guide you to the surrender certificate.",
    whoFor: {
      title: "Who this is for",
      items: [
        "New UK, US or other foreign citizens who still hold an Indian passport",
        "Applicants who need a surrender certificate for OCI",
        "People who want the booklet and naturalisation papers checked",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "Surrender application checklist",
        "Naturalisation and passport checks",
        "Form filling support",
        "Guidance until the surrender certificate is issued",
      ],
    },
    processSteps: [
      "Start Indian passport surrender",
      "Upload Indian passport and naturalisation proof",
      "We prepare the surrender file",
      "You complete the official submission step",
    ],
    seoTitle: "Surrender of Indian Passport",
    seoDescription:
      "Surrender your Indian passport with FlyOCI after taking foreign nationality. Document checks and guidance for the surrender certificate.",
    keywords: ["surrender Indian passport", "surrender certificate", "renounce Indian passport"],
  },
  passport_services: {
    eyebrow: "Passport Service",
    title: "Indian Passport Services",
    description:
      "General Indian passport support — renewals, related documents and consular paperwork — with a guided checklist and published fees where listed.",
    whoFor: {
      title: "Who this is for",
      items: [
        "UK and US residents needing Indian passport help",
        "Applicants unsure which passport category applies",
        "Families handling more than one passport task",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "Category confirmation",
        "Document checklist",
        "Form and photo guidance",
        "Clear next steps at VFS or consulate",
      ],
    },
    processSteps: [
      "Start Indian passport services",
      "Tell us what you need (renewal, pages, child, etc.)",
      "Upload the relevant documents",
      "We map the correct official path",
    ],
    seoTitle: "Indian Passport Services UK & US",
    seoDescription:
      "Indian passport services for UK and US residents — renewals, documents and consular guidance from FlyOCI.",
    keywords: ["Indian passport services", "Indian passport help UK"],
  },
  evisa_30days: {
    eyebrow: "Indian e-Visa",
    title: "30-Day Indian e-Visa",
    description:
      "Short-stay Indian e-Visa support with form filling, passport scan and photograph checks so you avoid common upload rejections.",
    whoFor: {
      title: "Who this is for",
      items: [
        "Short trips to India",
        "Travellers who want photo and passport checks",
        "UK and US residents applying online",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "Correct short-stay type confirmation",
        "Photo and passport spec checks",
        "Online form completion",
        "Approval and entry-condition guidance",
      ],
    },
    processSteps: [
      "Start the 30-day e-Visa",
      "Confirm travel dates and passport validity",
      "Upload photo and bio page",
      "We submit and share the outcome",
    ],
    seoTitle: "30-Day Indian e-Visa Application",
    seoDescription:
      "Apply for a 30-day Indian e-Visa with FlyOCI. Form support and document checks for UK and US travellers.",
    keywords: ["30 day Indian e-Visa", "short stay India visa"],
  },
  evisa_1year: {
    eyebrow: "Indian e-Visa",
    title: "1-Year Indian e-Visa",
    description:
      "1-year Indian e-Visa support including government fee guidance, accurate forms and photo/passport checks.",
    whoFor: {
      title: "Who this is for",
      items: [
        "Travellers visiting India more than once in a year",
        "UK and US residents who want the form done correctly",
        "Applicants who previously had photo rejections",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "1-year type confirmation",
        "Government fee guidance in the published total",
        "Photo and passport checks",
        "Status updates after submission",
      ],
    },
    processSteps: [
      "Start the 1-year Indian e-Visa",
      "Check passport validity",
      "Upload compliant photo and bio page",
      "We file and share approval guidance",
    ],
    seoTitle: "1-Year Indian e-Visa UK & US",
    seoDescription:
      "1-year Indian e-Visa application help from FlyOCI — forms, photo checks and government fee guidance for UK and US travellers.",
    keywords: ["1 year Indian e-Visa", "Indian e visa 1 year"],
  },
  evisa_5year: {
    eyebrow: "Indian e-Visa",
    title: "5-Year Indian e-Visa",
    description:
      "5-year Indian e-Visa support for frequent travel, with eligibility, photo and passport checks before you file.",
    whoFor: {
      title: "Who this is for",
      items: [
        "Frequent travellers who want longer validity",
        "UK and US residents eligible for the 5-year option",
        "Applicants who want the type confirmed before paying",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "5-year eligibility check",
        "Form completion and document review",
        "Fee guidance including government charges",
        "Approval and entry-rule notes",
      ],
    },
    processSteps: [
      "Start the 5-year Indian e-Visa",
      "Confirm eligibility and passport remaining validity",
      "Upload documents",
      "We submit and explain the approval",
    ],
    seoTitle: "5-Year Indian e-Visa Application",
    seoDescription:
      "5-year Indian e-Visa support from FlyOCI for UK and US travellers. Eligibility, forms and photo checks before filing.",
    keywords: ["5 year Indian e-Visa", "long validity India e visa"],
  },
  evisa_business: {
    eyebrow: "Indian e-Visa",
    title: "Indian Business e-Visa",
    description:
      "Business e-Visa support for meetings, conferences or permitted business travel to India. We check the purpose, documents and photo specs.",
    whoFor: {
      title: "Who this is for",
      items: [
        "Professionals travelling to India for permitted business",
        "Applicants who need the business purpose documented",
        "UK and US residents who want form accuracy",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "Business vs tourist type check",
        "Supporting letter guidance where needed",
        "Photo and passport review",
        "Submission and status help",
      ],
    },
    processSteps: [
      "Start the business e-Visa",
      "Confirm travel purpose",
      "Upload passport, photo and any invitation",
      "We complete the online application",
    ],
    seoTitle: "Indian Business e-Visa Help",
    seoDescription:
      "Indian business e-Visa application support from FlyOCI — purpose checks, forms and documents for UK and US travellers.",
    keywords: ["Indian business e-Visa", "business visa India online"],
  },
  evisa_medical: {
    eyebrow: "Indian e-Visa",
    title: "Indian Medical e-Visa",
    description:
      "Medical e-Visa support for treatment in India, including supporting hospital documents, passport checks and form accuracy.",
    whoFor: {
      title: "Who this is for",
      items: [
        "Patients travelling to India for treatment",
        "Attendants who need the correct visa type",
        "UK and US residents with hospital letters to attach",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items: [
        "Medical visa type confirmation",
        "Hospital letter and passport checks",
        "Form filling support",
        "Guidance after approval",
      ],
    },
    processSteps: [
      "Start the medical e-Visa",
      "Upload hospital or treatment documents",
      "We check photo and passport specs",
      "We file and share the next steps",
    ],
    seoTitle: "Indian Medical e-Visa Application",
    seoDescription:
      "Indian medical e-Visa help from FlyOCI. Hospital documents, forms and passport checks for UK and US patients.",
    keywords: ["Indian medical e-Visa", "medical visa India"],
  },
};

function fallbackCopy(service: Pick<CatalogService, "serviceType" | "name" | "description" | "categoryName" | "detailNotes">): ServiceLandingCopy {
  const name = service.name || "this service";
  return {
    eyebrow: `${service.categoryName || "FlyOCI"} Service`,
    title: name,
    description:
      service.description ||
      `Professional ${name} support for UK and US residents. FlyOCI handles forms, documents and next steps so you apply with clarity.`,
    highlights: DEFAULT_HIGHLIGHTS,
    whoFor: {
      title: "Who is this service for?",
      items: [
        "UK and US residents who need guided help with this application",
        "Applicants who want document checks before submission",
        "Families who prefer a clear fee and a single place to start",
      ],
    },
    whatYouGet: {
      title: "What you get",
      items:
        service.detailNotes.length > 0
          ? service.detailNotes
          : [
              "Document checklist tailored to this service",
              "Form and portal guidance",
              "Clear fees before you pay",
              "Support until the next official step is complete",
            ],
    },
    processSteps: [
      `Open the ${name} page and review the process`,
      "Start your application and complete the checklist",
      "Upload documents and pay the published fee",
      "We prepare and guide you through submission",
    ],
    seoTitle: `${name} for UK & US Applicants`,
    seoDescription:
      service.description ||
      `${name} with FlyOCI — document checks, form support and clear next steps for UK and US residents.`,
    keywords: [name, service.categoryName, "FlyOCI"].filter(Boolean) as string[],
  };
}

export function getServiceLandingCopy(
  service: Pick<CatalogService, "serviceType" | "name" | "description" | "categoryName" | "detailNotes">,
): ServiceLandingCopy {
  const key = normalizeType(service.serviceType);
  const specific = COPY[key];
  const base = fallbackCopy(service);
  if (!specific) return base;
  return {
    ...base,
    ...specific,
    highlights: specific.highlights || base.highlights,
    whoFor: specific.whoFor || base.whoFor,
    whatYouGet: specific.whatYouGet || base.whatYouGet,
    processSteps: specific.processSteps || base.processSteps,
    seoTitle: specific.seoTitle || base.seoTitle,
    seoDescription: specific.seoDescription || base.seoDescription,
    keywords: specific.keywords || base.keywords,
  };
}

export function buildLayoutPricing(service: CatalogService) {
  const feeLabel = service.totalFee > 0 ? formatGbp(service.totalFee) : "See fee at checkout";
  return {
    lines: [{ label: "Service fee", value: feeLabel, highlight: true as const }],
    footnote: "Government fees may be paid separately as per the latest official rules.",
    ctaLabel: "Start application",
    ctaHref: startHrefForCatalogService(service),
  };
}

export function catalogHref(serviceType: string): string {
  return hrefForServiceType(serviceType);
}
