"use client";

import { useQuery } from "@tanstack/react-query";
import { usePathname } from "next/navigation";
import { apiGet } from "@/lib/api";
import { isManagerRole, useMe } from "@/lib/auth";
import {
  useGlobalFilters,
  type GlobalFilters,
} from "@/lib/globalFilters";

const FILTER_PATHS = ["/work", "/triage", "/my-work"];

type Assignee = {
  id: string;
  label: string;
  is_active: boolean;
  show_in_picker?: boolean;
};

function localPart(email: string) {
  const at = email.indexOf("@");
  return at > 0 ? email.slice(0, at) : email;
}

export function GlobalFilterBar() {
  const pathname = usePathname();
  const { data: me } = useMe();
  const manager = isManagerRole(me?.role);
  const show = FILTER_PATHS.some(
    (p) => pathname === p || pathname.startsWith(`${p}/`)
  );
  const { filters, setFilters, clearFilters, active } = useGlobalFilters();

  const mailboxes = useQuery({
    queryKey: ["workspace-mailboxes"],
    queryFn: () => apiGet<{ mailboxes: string[] }>("/api/workspace/mailboxes"),
    enabled: show && manager,
    staleTime: 60_000,
  });
  const assignees = useQuery({
    queryKey: ["assignees", "filter-bar"],
    queryFn: () => apiGet<Assignee[]>("/api/admin/assignees"),
    enabled: show,
    staleTime: 60_000,
  });
  const ownerOptions = (assignees.data || []).filter(
    (a) => a.is_active && a.show_in_picker !== false
  );

  if (!show) return null;

  function patch(partial: Partial<GlobalFilters>) {
    setFilters({ ...filters, ...partial });
  }

  function toggleMailbox(email: string) {
    const set = new Set(filters.mailboxes);
    if (set.has(email)) set.delete(email);
    else set.add(email);
    patch({ mailboxes: Array.from(set) });
  }

  const options = mailboxes.data?.mailboxes || [];

  return (
    <div className="border-b bg-slate-50">
      <div className="mx-auto flex max-w-[1600px] flex-col gap-3 px-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-sm font-medium text-slate-800">
            Workspace filters
            {active && (
              <span className="rounded bg-sky-100 px-2 py-0.5 text-xs font-normal text-sky-900">
                Active
              </span>
            )}
          </div>
          <button
            type="button"
            className="rounded border bg-white px-3 py-1 text-sm text-slate-700 disabled:opacity-40"
            disabled={!active}
            onClick={clearFilters}
          >
            Clear filters
          </button>
        </div>
        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
          <label className="flex flex-col gap-1 text-xs text-slate-600">
            Company
            <input
              className="rounded border bg-white px-2 py-1.5 text-sm text-slate-900"
              placeholder="Contains…"
              value={filters.company}
              onChange={(e) => patch({ company: e.target.value })}
            />
          </label>
          <label className="flex flex-col gap-1 text-xs text-slate-600">
            Keyword / ID
            <input
              className="rounded border bg-white px-2 py-1.5 text-sm text-slate-900"
              placeholder="RFQ-2026-00001, RFQ-2026-00002 · titan | jewelry"
              value={filters.keyword}
              onChange={(e) => patch({ keyword: e.target.value })}
              title="Object codes (comma or | for OR), + for AND within a group"
            />
          </label>
          <label className="flex flex-col gap-1 text-xs text-slate-600">
            From date
            <input
              type="date"
              className="rounded border bg-white px-2 py-1.5 text-sm text-slate-900"
              value={filters.fromDate}
              onChange={(e) => patch({ fromDate: e.target.value })}
            />
          </label>
          <label className="flex flex-col gap-1 text-xs text-slate-600">
            To date
            <input
              type="date"
              className="rounded border bg-white px-2 py-1.5 text-sm text-slate-900"
              value={filters.toDate}
              onChange={(e) => patch({ toDate: e.target.value })}
            />
          </label>
          <label className="flex flex-col gap-1 text-xs text-slate-600">
            Owner
            <select
              className="rounded border bg-white px-2 py-1.5 text-sm text-slate-900"
              value={filters.owner}
              onChange={(e) => patch({ owner: e.target.value })}
            >
              <option value="all">All</option>
              <option value="unassigned">Unassigned</option>
              {ownerOptions.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.label}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-xs text-slate-600">
            Due date
            <select
              className="rounded border bg-white px-2 py-1.5 text-sm text-slate-900"
              value={filters.due}
              onChange={(e) => patch({ due: e.target.value as GlobalFilters["due"] })}
            >
              <option value="all">All</option>
              <option value="unset">Not set</option>
              <option value="set">Set</option>
              <option value="overdue">Past due</option>
            </select>
          </label>
        </div>
        {manager && (
          <div className="flex flex-col gap-1.5">
            <span className="text-xs text-slate-600">Mailboxes</span>
            <div className="flex flex-wrap gap-2">
              {options.length === 0 && (
                <span className="text-xs text-slate-400">No mailboxes yet</span>
              )}
              {options.map((email) => {
                const on = filters.mailboxes.includes(email);
                return (
                  <button
                    key={email}
                    type="button"
                    title={email}
                    onClick={() => toggleMailbox(email)}
                    className={`rounded-full border px-2.5 py-1 text-xs ${
                      on ? "border-slate-900 bg-slate-900 text-white" : "bg-white text-slate-700"
                    }`}
                  >
                    {localPart(email)}
                  </button>
                );
              })}
            </div>
          </div>
        )}
        <p className="text-xs text-slate-500">
          Filters AND together. Keyword: <code className="text-slate-700">|</code> = OR,{" "}
          <code className="text-slate-700">+</code> = AND. Empty to-date = through today.
          Owner and due date narrow the Work List (and Triage / My Work) the same way.
        </p>
      </div>
    </div>
  );
}
