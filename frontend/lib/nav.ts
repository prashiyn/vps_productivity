/** Shared navigation helpers for list ↔ detail. */

export const WORK_PRESETS: { id: string; label: string }[] = [
  { id: "", label: "All" },
  { id: "quotations", label: "Quotations" },
  { id: "service", label: "Service" },
  { id: "suppliers", label: "Suppliers" },
  { id: "customer", label: "Customer" },
  { id: "finance", label: "Finance / Accounts" },
  { id: "purchase_orders", label: "Purchase Orders" },
  { id: "project", label: "Project Mgmt" },
  { id: "meetings_events", label: "Meetings & Events" },
  { id: "publications", label: "Publications" },
  { id: "information", label: "Information" },
  { id: "dubious", label: "Dubious" },
  // Derived / Control Tower drill-downs (preset id === CT metric)
  { id: "overdue", label: "Overdue" },
  { id: "due_today", label: "Due today" },
  { id: "due_this_week", label: "Due this week" },
  { id: "new_rfqs", label: "New RFQs" },
  { id: "new_service", label: "New service" },
  { id: "new_supplier", label: "New supplier" },
  { id: "unowned", label: "Unowned" },
  { id: "waiting_external", label: "Waiting (external)" },
  { id: "waiting_internal", label: "Waiting (internal)" },
  { id: "waiting_supplier", label: "Waiting (supplier)" },
  { id: "at_risk", label: "At risk" },
  { id: "meetings_today", label: "Meetings today" },
  { id: "meetings_this_week", label: "Meetings this week" },
  { id: "rfq_open", label: "RFQs open" },
  { id: "rfq_awaiting_response", label: "RFQs awaiting" },
  { id: "rfq_overdue", label: "RFQs overdue" },
  { id: "service_open", label: "Service open" },
  { id: "service_critical", label: "Service critical" },
  { id: "service_overdue", label: "Service overdue" },
  { id: "supplier_pending", label: "Supplier pending" },
  { id: "supplier_overdue", label: "Supplier overdue" },
  { id: "unclassified", label: "Unclassified" },
  { id: "cancelled", label: "Cancelled" },
];

/** Confidence routing tabs (docs/02 Screen 1 / docs/06 §6). */
export const TRIAGE_TABS: { id: string; label: string }[] = [
  { id: "pre_confirmed", label: "Pre-confirmed" },
  { id: "suggested", label: "Suggested" },
  { id: "needs_review", label: "Needs review" },
];

export function workPresetLabel(preset: string | null | undefined): string {
  if (!preset) return "Work List";
  return WORK_PRESETS.find((p) => p.id === preset)?.label || "Work List";
}

export function triageTabLabel(tab: string | null | undefined): string {
  if (!tab) return "Triage";
  return TRIAGE_TABS.find((t) => t.id === tab)?.label || "Triage";
}

/** Link to object detail, preserving where the user came from. */
export function objectDetailHref(
  id: string,
  opts?: {
    from?: "work" | "my-work";
    preset?: string;
    page?: number;
    enrich?: "call" | "note" | "upload";
  }
): string {
  const params = new URLSearchParams();
  if (opts?.from) params.set("from", opts.from);
  if (opts?.from === "work" && opts.preset) params.set("preset", opts.preset);
  // Always keep page in the detail URL so Back restores the same list page
  // even when the item no longer appears in that preset after a classification change.
  if (opts?.from === "work" && opts.page && opts.page >= 1) {
    params.set("page", String(opts.page));
  }
  if (opts?.enrich) params.set("enrich", opts.enrich);
  const q = params.toString();
  return q ? `/object/${id}?${q}` : `/object/${id}`;
}

/** Link to triage email detail, preserving tab + page for back-nav. */
export function triageDetailHref(
  rawEmailId: string,
  opts?: { tab?: string; page?: number }
): string {
  const params = new URLSearchParams();
  params.set("from", "triage");
  if (opts?.tab) params.set("tab", opts.tab);
  if (opts?.page && opts.page > 1) params.set("page", String(opts.page));
  return `/triage/${rawEmailId}?${params.toString()}`;
}

export function backNavFromSearch(
  search: { get: (key: string) => string | null },
  opts?: { focusId?: string }
): { href: string; label: string } {
  const from = search.get("from");
  if (from === "my-work") {
    return { href: "/my-work", label: "Back to My Work" };
  }
  if (from === "triage") {
    const params = new URLSearchParams();
    const tab = search.get("tab") || "needs_review";
    const page = search.get("page");
    params.set("tab", tab);
    if (page && page !== "1") params.set("page", page);
    if (opts?.focusId) params.set("focus", opts.focusId);
    const label = triageTabLabel(tab);
    return {
      href: `/triage?${params.toString()}`,
      label: `Back to ${label}`,
    };
  }
  if (from === "work") {
    const params = new URLSearchParams();
    const preset = search.get("preset") || "";
    const page = search.get("page");
    if (preset) params.set("preset", preset);
    // Preserve page whenever present (including page=1) for stable back-nav.
    if (page) params.set("page", page);
    if (opts?.focusId) params.set("focus", opts.focusId);
    const label = workPresetLabel(preset);
    const q = params.toString();
    const href = q ? `/work?${q}` : "/work";
    return {
      href,
      label: preset ? `Back to ${label}` : "Back to Work List",
    };
  }
  return { href: "/work", label: "Back to Work List" };
}
