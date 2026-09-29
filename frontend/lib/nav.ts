/** Shared navigation helpers for list ↔ object detail. */

export const WORK_PRESETS: { id: string; label: string }[] = [
  { id: "", label: "All" },
  { id: "quotations", label: "Quotations" },
  { id: "service", label: "Service" },
  { id: "suppliers", label: "Suppliers" },
  { id: "customer", label: "Customer" },
  { id: "project", label: "Project Mgmt" },
  { id: "meetings_events", label: "Meetings & Events" },
  { id: "publications", label: "Publications" },
  { id: "information", label: "Information" },
  { id: "overdue", label: "Overdue" },
  { id: "unowned", label: "Unowned" },
  { id: "waiting_external", label: "Waiting (external)" },
  { id: "at_risk", label: "At risk" },
  { id: "unclassified", label: "Unclassified" },
  { id: "cancelled", label: "Cancelled" },
];

export function workPresetLabel(preset: string | null | undefined): string {
  if (!preset) return "Work List";
  return WORK_PRESETS.find((p) => p.id === preset)?.label || "Work List";
}

/** Link to object detail, preserving where the user came from. */
export function objectDetailHref(
  id: string,
  opts?: { from?: "work" | "my-work"; preset?: string }
): string {
  const params = new URLSearchParams();
  if (opts?.from) params.set("from", opts.from);
  if (opts?.from === "work" && opts.preset) params.set("preset", opts.preset);
  const q = params.toString();
  return q ? `/object/${id}?${q}` : `/object/${id}`;
}

export function backNavFromSearch(search: {
  get: (key: string) => string | null;
}): { href: string; label: string } {
  const from = search.get("from");
  if (from === "my-work") {
    return { href: "/my-work", label: "Back to My Work" };
  }
  if (from === "work") {
    const preset = search.get("preset") || "";
    const label = workPresetLabel(preset);
    if (preset) {
      return { href: `/work?preset=${encodeURIComponent(preset)}`, label: `Back to ${label}` };
    }
    return { href: "/work", label: "Back to Work List" };
  }
  return { href: "/work", label: "Back to Work List" };
}
