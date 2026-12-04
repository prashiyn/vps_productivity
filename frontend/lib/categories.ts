export const CLASSIFICATION_CATEGORIES = [
  "RFQ",
  "INQUIRY",
  "SERVICE_REQUEST",
  "SUPPLIER_QUOTATION",
  "SUPPLIER_COMMUNICATION",
  "CUSTOMER_COMMUNICATION",
  "MEETING",
  "EVENT",
  "EXHIBITION",
  "INFORMATION",
  "PUBLICATIONS",
  "INVOICE",
  "FINANCE_ACCOUNTS",
  "COMMERCIAL",
  "PURCHASE",
  "PURCHASE_ORDER",
  "ENGINEERING",
  "PROJECT",
  "COMPLAINT",
  "INTERNAL",
  "DUBIOUS",
  "IGNORE",
] as const;

/** Short Title Case labels for table / chips (key stays snake SCREAMING_SNAKE). */
export const CATEGORY_LABELS: Record<string, string> = {
  RFQ: "RFQ",
  INQUIRY: "Inquiry",
  SERVICE_REQUEST: "Service Request",
  SUPPLIER_QUOTATION: "Supplier Quotation",
  SUPPLIER_COMMUNICATION: "Supplier Comm",
  CUSTOMER_COMMUNICATION: "Customer Comm",
  MEETING: "Meeting",
  EVENT: "Event",
  EXHIBITION: "Exhibition",
  INFORMATION: "Information",
  PUBLICATIONS: "Publications",
  INVOICE: "Invoice",
  FINANCE_ACCOUNTS: "Finance / Accounts",
  COMMERCIAL: "Commercial",
  PURCHASE: "Purchase",
  PURCHASE_ORDER: "Purchase Order",
  ENGINEERING: "Engineering",
  PROJECT: "Project",
  COMPLAINT: "Complaint",
  INTERNAL: "Internal",
  DUBIOUS: "Dubious",
  IGNORE: "Ignore",
  UNKNOWN: "Unclassified",
  FOLLOW_UP: "Follow Up",
};

/** Title-case fallback from KEY_LIKE_THIS → Key Like This. */
function titleCaseFromKey(value: string): string {
  return value
    .split("_")
    .filter(Boolean)
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1).toLowerCase())
    .join(" ");
}

export function categoryLabel(value?: string | null) {
  if (!value) return "Unclassified";
  const key = value.trim().toUpperCase();
  if (CATEGORY_LABELS[key]) return CATEGORY_LABELS[key];
  return titleCaseFromKey(key);
}

export function isUnclassified(value?: string | null) {
  return !value || value === "UNKNOWN";
}
