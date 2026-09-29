"use client";

import Link from "next/link";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState, Suspense } from "react";
import { apiGet, apiSend } from "@/lib/api";
import { CLASSIFICATION_CATEGORIES, categoryLabel, isUnclassified } from "@/lib/categories";
import { WORK_PRESETS, objectDetailHref } from "@/lib/nav";
import { EditableSelect } from "@/components/EditableSelect";
import { PaginationBar } from "@/components/PaginationBar";
import {
  appendFilterParams,
  filterQueryKey,
  useGlobalFilters,
} from "@/lib/globalFilters";

const PAGE_SIZE = 100;

type SortSpec = { key: string; desc: boolean };

type Page<T> = { items: T[]; total: number; page: number; page_size: number };

type Assignee = {
  id: string;
  name: string;
  email: string;
  label: string;
  local_part: string;
  source: string;
};

type BO = {
  id: string;
  code: string;
  object_type: string;
  classification_category?: string;
  title: string;
  owner_id?: string;
  owner_label?: string;
  priority: string;
  status: string;
  next_action?: string;
  due_at?: string;
  latest_email_at?: string;
  mailboxes: string[];
  is_at_risk: boolean;
  is_follow_up?: boolean;
  estimated_value?: number;
  party_company?: string;
  party_domains?: string[];
};

const COMPANY_PRESETS = new Set([
  "quotations",
  "service",
  "suppliers",
  "customer",
  "meetings_events",
]);

const STATUSES = [
  "new",
  "triage",
  "assigned",
  "in_progress",
  "waiting_internal",
  "waiting_external",
  "ready_for_review",
  "ready_to_send",
  "completed",
  "cancelled",
] as const;

const PRIORITIES = ["low", "medium", "high", "critical"] as const;

function statusLabel(s: string) {
  return s.replace(/_/g, " ");
}

const PRESETS = WORK_PRESETS;

function sortParam(specs: SortSpec[]): string {
  return specs.map((s) => `${s.key}:${s.desc ? "desc" : "asc"}`).join(",");
}

function SortHint({ specs, col }: { specs: SortSpec[]; col: string }) {
  const idx = specs.findIndex((s) => s.key === col);
  if (idx < 0) return null;
  const arrow = specs[idx].desc ? "↓" : "↑";
  return (
    <span className="ml-1 text-xs text-slate-500">
      {arrow}
      {specs.length > 1 ? idx + 1 : ""}
    </span>
  );
}

function WorkInner() {
  const search = useSearchParams();
  const router = useRouter();
  const qc = useQueryClient();
  const { filters } = useGlobalFilters();
  const filterKey = filterQueryKey(filters);
  const [preset, setPreset] = useState(search.get("preset") || "");
  const [category, setCategory] = useState(search.get("category") || "");
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [sortSpecs, setSortSpecs] = useState<SortSpec[]>([
    { key: "latest_email_at", desc: true },
  ]);
  const [page, setPage] = useState(1);

  useEffect(() => {
    setPreset(search.get("preset") || "");
    setCategory(search.get("category") || "");
  }, [search]);

  useEffect(() => {
    setPage(1);
  }, [preset, category, sortSpecs, filterKey]);

  function selectPreset(next: string) {
    setPreset(next);
    setPage(1);
    const params = new URLSearchParams(search.toString());
    if (next) params.set("preset", next);
    else params.delete("preset");
    const q = params.toString();
    router.replace(q ? `/work?${q}` : "/work");
  }

  const showCompany = COMPANY_PRESETS.has(preset);

  const assignees = useQuery({
    queryKey: ["assignees"],
    queryFn: () => apiGet<Assignee[]>("/api/admin/assignees"),
  });

  const { data, isLoading } = useQuery({
    queryKey: ["work", preset, category, sortParam(sortSpecs), page, filterKey],
    queryFn: () => {
      const params = new URLSearchParams();
      if (preset) params.set("preset", preset);
      if (category) params.set("category", category);
      params.set("sort", sortParam(sortSpecs));
      params.set("page", String(page));
      params.set("page_size", String(PAGE_SIZE));
      appendFilterParams(params, filters);
      return apiGet<Page<BO>>(`/api/objects?${params.toString()}`);
    },
  });
  const rows = data?.items ?? [];
  const total = data?.total ?? 0;
  const rollup = useQuery({
    queryKey: ["rollup"],
    queryFn: () => apiGet<{ estimated_value_sum: number }>("/api/objects/rollups/quotations"),
    enabled: preset === "quotations",
  });
  const classify = useMutation({
    mutationFn: ({ id, classification_category }: { id: string; classification_category: string }) =>
      apiSend(`/api/objects/${id}/classify`, "POST", { classification_category }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["work"] });
      qc.invalidateQueries({ queryKey: ["triage"] });
      qc.invalidateQueries({ queryKey: ["triage-summary"] });
    },
  });
  const patchField = useMutation({
    mutationFn: ({
      id,
      body,
    }: {
      id: string;
      body: { status?: string; priority?: string; owner_id?: string | null };
    }) => apiSend(`/api/objects/${id}`, "PATCH", body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["work"] });
      qc.invalidateQueries({ queryKey: ["triage"] });
    },
  });

  function onHeaderClick(key: string, e: React.MouseEvent) {
    setSortSpecs((prev) => {
      if (e.shiftKey) {
        const existing = prev.findIndex((s) => s.key === key);
        if (existing >= 0) {
          const next = [...prev];
          next[existing] = { key, desc: !next[existing].desc };
          return next;
        }
        return [...prev, { key, desc: key === "latest_email_at" || key === "due_at" }];
      }
      const cur = prev.length === 1 && prev[0].key === key ? prev[0] : null;
      if (cur) return [{ key, desc: !cur.desc }];
      return [{ key, desc: key === "latest_email_at" || key === "due_at" }];
    });
  }

  const th =
    "p-2 cursor-pointer select-none hover:bg-slate-100 whitespace-nowrap";

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Work List</h1>
      <p className="text-xs text-slate-500">
        Click a column to sort. Shift+click to add a secondary sort.
      </p>
      <div className="flex flex-wrap gap-2">
        {PRESETS.map((p) => (
          <button
            key={p.id || "all"}
            onClick={() => selectPreset(p.id)}
            className={`rounded-full px-3 py-1 text-sm border ${
              preset === p.id ? "bg-slate-900 text-white" : "bg-white"
            }`}
          >
            {p.label}
          </button>
        ))}
      </div>
      <label className="flex items-center gap-2 text-sm text-slate-600">
        Classification
        <select
          className="rounded border bg-white px-2 py-1"
          value={category}
          onChange={(e) => {
            setCategory(e.target.value);
            setPage(1);
          }}
        >
          <option value="">All categories</option>
          {CLASSIFICATION_CATEGORIES.map((c) => (
            <option key={c} value={c}>
              {categoryLabel(c)}
            </option>
          ))}
        </select>
      </label>
      {preset === "quotations" && rollup.data && (
        <p className="text-sm text-slate-600">
          Pipeline value: ₹ {Number(rollup.data.estimated_value_sum).toLocaleString("en-IN")}
        </p>
      )}
      {isLoading ? (
        <p>Loading…</p>
      ) : (
        <div className="w-full overflow-x-auto rounded-lg border bg-white">
          <table className="min-w-max w-max text-sm">
            <thead className="bg-slate-50 text-left">
              <tr>
                <th className={th} onClick={(e) => onHeaderClick("code", e)}>
                  ID
                  <SortHint specs={sortSpecs} col="code" />
                </th>
                <th className={th} onClick={(e) => onHeaderClick("inbox", e)}>
                  Inbox
                  <SortHint specs={sortSpecs} col="inbox" />
                </th>
                <th className="p-2 whitespace-nowrap">Category</th>
                <th className={th} onClick={(e) => onHeaderClick("title", e)}>
                  Title
                  <SortHint specs={sortSpecs} col="title" />
                </th>
                {showCompany && (
                  <th className={th} onClick={(e) => onHeaderClick("company", e)}>
                    Company
                    <SortHint specs={sortSpecs} col="company" />
                  </th>
                )}
                <th className={th} onClick={(e) => onHeaderClick("owner", e)}>
                  Owner
                  <SortHint specs={sortSpecs} col="owner" />
                </th>
                <th className={th} onClick={(e) => onHeaderClick("status", e)}>
                  Status
                  <SortHint specs={sortSpecs} col="status" />
                </th>
                <th className={th} onClick={(e) => onHeaderClick("priority", e)}>
                  Priority
                  <SortHint specs={sortSpecs} col="priority" />
                </th>
                <th className="p-2 whitespace-nowrap">Next</th>
                <th className={th} onClick={(e) => onHeaderClick("due_at", e)}>
                  Due
                  <SortHint specs={sortSpecs} col="due_at" />
                </th>
                <th className={th} onClick={(e) => onHeaderClick("latest_email_at", e)}>
                  Latest email
                  <SortHint specs={sortSpecs} col="latest_email_at" />
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id} className="border-t">
                  <td className="p-2 whitespace-nowrap">
                    <Link
                      className="text-blue-700 underline"
                      href={objectDetailHref(row.id, { from: "work", preset })}
                    >
                      {row.code}
                    </Link>
                  </td>
                  <td
                    className="p-2 whitespace-nowrap text-xs text-slate-600"
                    title={(row.mailboxes || []).join(", ")}
                  >
                    {(row.mailboxes || []).length ? (row.mailboxes || []).join(", ") : "—"}
                  </td>
                  <td className="p-2 whitespace-nowrap">
                    {isUnclassified(row.classification_category) ? (
                      <div className="flex min-w-52 gap-1">
                        <select
                          className="rounded border px-1 py-0.5"
                          value={drafts[row.id] || ""}
                          onChange={(e) =>
                            setDrafts((current) => ({ ...current, [row.id]: e.target.value }))
                          }
                        >
                          <option value="">Unclassified</option>
                          {CLASSIFICATION_CATEGORIES.map((c) => (
                            <option key={c} value={c}>
                              {categoryLabel(c)}
                            </option>
                          ))}
                        </select>
                        <button
                          className="rounded bg-slate-900 px-2 py-0.5 text-white disabled:opacity-50"
                          disabled={!drafts[row.id] || classify.isPending}
                          onClick={() =>
                            classify.mutate({
                              id: row.id,
                              classification_category: drafts[row.id],
                            })
                          }
                        >
                          Save
                        </button>
                      </div>
                    ) : (
                      categoryLabel(row.classification_category)
                    )}
                  </td>
                  <td className="p-2 max-w-xs">
                    {row.title}
                    {row.is_follow_up && (
                      <span className="ml-2 rounded bg-sky-100 px-1 text-sky-800">follow-up</span>
                    )}
                    {row.is_at_risk && (
                      <span className="ml-2 rounded bg-amber-100 px-1 text-amber-800">at risk</span>
                    )}
                  </td>
                  {showCompany && (
                    <td
                      className="p-2 max-w-[12rem] font-medium text-slate-800"
                      title={(row.party_domains || []).join(", ") || row.party_company || undefined}
                    >
                      {row.party_company || "—"}
                    </td>
                  )}
                  <td className="p-2 whitespace-nowrap">
                    <EditableSelect
                      value={row.owner_id || ""}
                      display={row.owner_label || row.owner_name || "Unowned"}
                      disabled={patchField.isPending}
                      options={[
                        { value: "", label: "Unowned" },
                        ...(assignees.data || []).map((a) => ({
                          value: a.id,
                          label: a.label,
                        })),
                      ]}
                      onSave={async (v) => {
                        await patchField.mutateAsync({
                          id: row.id,
                          body: { owner_id: v || null },
                        });
                      }}
                    />
                  </td>
                  <td className="p-2 whitespace-nowrap">
                    <EditableSelect
                      value={row.status}
                      display={statusLabel(row.status)}
                      disabled={patchField.isPending}
                      options={STATUSES.map((s) => ({
                        value: s,
                        label: statusLabel(s),
                      }))}
                      onSave={async (v) => {
                        await patchField.mutateAsync({
                          id: row.id,
                          body: { status: v },
                        });
                      }}
                    />
                  </td>
                  <td className="p-2 whitespace-nowrap">
                    <EditableSelect
                      value={row.priority}
                      display={row.priority}
                      disabled={patchField.isPending}
                      options={PRIORITIES.map((p) => ({ value: p, label: p }))}
                      onSave={async (v) => {
                        await patchField.mutateAsync({
                          id: row.id,
                          body: { priority: v },
                        });
                      }}
                    />
                  </td>
                  <td className="p-2 max-w-[14rem]">{row.next_action}</td>
                  <td className="p-2 whitespace-nowrap">
                    {row.due_at ? new Date(row.due_at).toLocaleDateString() : "—"}
                  </td>
                  <td className="p-2 whitespace-nowrap">
                    {row.latest_email_at
                      ? new Date(row.latest_email_at).toLocaleString()
                      : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="border-t px-3 py-2">
            <PaginationBar
              page={page}
              pageSize={PAGE_SIZE}
              total={total}
              onPageChange={setPage}
            />
          </div>
        </div>
      )}
    </div>
  );
}

export default function WorkPage() {
  return (
    <Suspense fallback={<p>Loading…</p>}>
      <WorkInner />
    </Suspense>
  );
}
