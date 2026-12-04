"use client";

import Link from "next/link";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState, Suspense } from "react";
import { apiGet, apiSend } from "@/lib/api";
import { CLASSIFICATION_CATEGORIES, categoryLabel, isUnclassified } from "@/lib/categories";
import { WORK_PRESETS, objectDetailHref } from "@/lib/nav";
import { EditableDate } from "@/components/EditableDate";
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
  summary_family?: string;
  title: string;
  owner_id?: string;
  owner_label?: string;
  owner_name?: string;
  priority: string;
  status: string;
  next_action?: string;
  due_at?: string;
  latest_email_at?: string;
  mailboxes: string[];
  is_at_risk: boolean;
  is_follow_up?: boolean;
  tags?: string[];
  estimated_value?: number;
  party_company?: string;
  party_domains?: string[];
};

const COMPANY_PRESETS = new Set([
  "", // All
  "quotations",
  "service",
  "suppliers",
  "customer",
  "finance",
  "purchase_orders",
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

/** Staged inline edits for a work row (committed only via top Save). */
type RowDraft = {
  owner_id?: string | null;
  status?: string;
  priority?: string;
  due_at?: string | null;
  classification_category?: string;
};

function statusLabel(s: string) {
  return s.replace(/_/g, " ");
}

function dueDateKey(value?: string | null): string {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value).slice(0, 10);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function countDraftFields(draft: RowDraft): number {
  let n = 0;
  if ("owner_id" in draft) n += 1;
  if ("status" in draft) n += 1;
  if ("priority" in draft) n += 1;
  if ("due_at" in draft) n += 1;
  if ("classification_category" in draft) n += 1;
  return n;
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

function parsePage(raw: string | null): number {
  const n = Number(raw || "1");
  return Number.isFinite(n) && n >= 1 ? Math.floor(n) : 1;
}

function highlightWorkRow(el: HTMLElement) {
  el.scrollIntoView({ block: "center", behavior: "smooth" });
  el.classList.add("ring-2", "ring-amber-300");
  window.setTimeout(() => {
    el.classList.remove("ring-2", "ring-amber-300");
  }, 2000);
}

function WorkInner() {
  const search = useSearchParams();
  const router = useRouter();
  const qc = useQueryClient();
  const { filters } = useGlobalFilters();
  const filterKey = filterQueryKey(filters);
  const [preset, setPreset] = useState(search.get("preset") || "");
  const [category, setCategory] = useState(search.get("category") || "");
  const [pending, setPending] = useState<Record<string, RowDraft>>({});
  const [saveError, setSaveError] = useState<string | null>(null);
  const [savingAll, setSavingAll] = useState(false);
  const [sortSpecs, setSortSpecs] = useState<SortSpec[]>([
    { key: "latest_email_at", desc: true },
  ]);
  const page = parsePage(search.get("page"));
  const focusId = search.get("focus");
  /** Tracks last sort+filter key so we only reset page on real user changes (not remount / Strict Mode). */
  const prevSortFilterKey = useRef<string | null>(null);
  const rowsById = useRef<Record<string, BO>>({});
  /** Last row the user staged an edit on (for scroll-after bulk Save). */
  const lastEditedRowId = useRef<string | null>(null);
  /** Re-scroll even when focus query param is unchanged (repeat Save). */
  const forceScrollRowId = useRef<string | null>(null);

  useEffect(() => {
    setPreset(search.get("preset") || "");
    setCategory(search.get("category") || "");
  }, [search]);

  function replaceWorkParams(mutate: (params: URLSearchParams) => void) {
    const params = new URLSearchParams(search.toString());
    mutate(params);
    const q = params.toString();
    router.replace(q ? `/work?${q}` : "/work");
  }

  function setPage(next: number) {
    replaceWorkParams((params) => {
      if (next > 1) params.set("page", String(next));
      else params.delete("page");
      params.delete("focus");
    });
  }

  // Reset to page 1 only when sort or workspace filters actually change.
  // Do not wipe page/focus on mount or back-navigation (e.g. /work?preset=quotations&page=3).
  useEffect(() => {
    const key = `${sortParam(sortSpecs)}|${filterKey}`;
    if (prevSortFilterKey.current === null) {
      prevSortFilterKey.current = key;
      return;
    }
    if (prevSortFilterKey.current === key) return;
    prevSortFilterKey.current = key;
    replaceWorkParams((params) => {
      params.delete("page");
      params.delete("focus");
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- intentional: only sort/filters
  }, [sortSpecs, filterKey]);

  function selectPreset(next: string) {
    setPreset(next);
    replaceWorkParams((params) => {
      if (next) params.set("preset", next);
      else params.delete("preset");
      params.delete("page");
      params.delete("focus");
    });
  }

  const showCompany = COMPANY_PRESETS.has(preset);

  const assignees = useQuery({
    queryKey: ["assignees"],
    queryFn: () => apiGet<Assignee[]>("/api/admin/assignees"),
  });
  const tagCatalog = useQuery({
    queryKey: ["admin-labels", "tag"],
    queryFn: () =>
      apiGet<{ key: string; label: string }[]>("/api/admin/labels?kind=tag"),
  });
  const tagLabel = (key: string) =>
    tagCatalog.data?.find((t) => t.key === key)?.label ||
    key.replace(/_/g, " ");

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

  useEffect(() => {
    const map: Record<string, BO> = { ...rowsById.current };
    for (const row of rows) map[row.id] = row;
    rowsById.current = map;
  }, [rows]);

  const dirtyRowIds = Object.keys(pending).filter((id) => countDraftFields(pending[id]) > 0);
  const dirtyRowCount = dirtyRowIds.length;
  const dirtyFieldCount = dirtyRowIds.reduce((sum, id) => sum + countDraftFields(pending[id]), 0);

  function stageField<K extends keyof RowDraft>(row: BO, field: K, next: RowDraft[K]) {
    lastEditedRowId.current = row.id;
    setPending((prev) => {
      const current = { ...(prev[row.id] || {}) };
      const original =
        field === "owner_id"
          ? row.owner_id || null
          : field === "status"
            ? row.status
            : field === "priority"
              ? row.priority
              : field === "due_at"
                ? row.due_at || null
                : row.classification_category || "";

      const same =
        field === "due_at"
          ? dueDateKey(next as string | null) === dueDateKey(original as string | null)
          : field === "owner_id"
            ? (next || null) === (original || null)
            : next === original;

      if (same) delete current[field];
      else current[field] = next;

      // Assigning an owner promotes triage/new → assigned in the staged draft
      // (matches server behaviour; visible before top Save).
      if (field === "owner_id") {
        const baseStatus = row.status;
        if (!same && next) {
          const effective = (current.status ?? baseStatus) as string;
          if (effective === "new" || effective === "triage") {
            if (baseStatus === "assigned") delete current.status;
            else current.status = "assigned";
          }
        } else if (same && current.status === "assigned" && (baseStatus === "new" || baseStatus === "triage")) {
          // Owner edit reverted — drop the auto-staged status too.
          delete current.status;
        }
      }

      const nextPending = { ...prev };
      if (countDraftFields(current) === 0) delete nextPending[row.id];
      else nextPending[row.id] = current;
      return nextPending;
    });
  }

  function displayOwnerId(row: BO) {
    return pending[row.id] && "owner_id" in pending[row.id]
      ? pending[row.id].owner_id || ""
      : row.owner_id || "";
  }
  function displayStatus(row: BO) {
    return pending[row.id]?.status ?? row.status;
  }
  function displayPriority(row: BO) {
    return pending[row.id]?.priority ?? row.priority;
  }
  function displayDue(row: BO) {
    return pending[row.id] && "due_at" in pending[row.id]
      ? pending[row.id].due_at
      : row.due_at;
  }
  function displayCategory(row: BO) {
    return pending[row.id]?.classification_category ?? row.classification_category ?? "";
  }
  function ownerDisplayLabel(row: BO) {
    const oid = displayOwnerId(row);
    if (!oid) return "Unowned";
    const fromList = (assignees.data || []).find((a) => a.id === oid);
    if (fromList) return fromList.label;
    if (oid === row.owner_id) return row.owner_label || row.owner_name || "Unowned";
    return "Unowned";
  }

  useEffect(() => {
    const targetId = forceScrollRowId.current ?? focusId;
    if (!targetId || isLoading) return;
    const el = document.getElementById(`work-row-${targetId}`);
    if (!el) return;
    forceScrollRowId.current = null;
    highlightWorkRow(el);
  }, [focusId, isLoading, rows]);

  const showValueRollups =
    preset === "quotations" || preset === "" || preset.startsWith("rfq");

  const rollup = useQuery({
    queryKey: ["rollup"],
    queryFn: () => apiGet<{ estimated_value_sum: number }>("/api/objects/rollups/quotations"),
    enabled: showValueRollups,
  });

  const byClient = useQuery({
    queryKey: ["rollup-rfq-by-client"],
    queryFn: () =>
      apiGet<{
        items: {
          client: string;
          estimated_value_sum: number;
          rfq_count: number;
        }[];
      }>("/api/objects/rollups/rfq-by-client?limit=25"),
    enabled: showValueRollups,
  });

  function formatInr(n?: number | null) {
    if (n == null || Number.isNaN(Number(n))) return "—";
    return `₹ ${Number(n).toLocaleString("en-IN")}`;
  }

  async function saveAllPending() {
    if (dirtyRowCount === 0 || savingAll) return;
    const scrollToId =
      lastEditedRowId.current ?? dirtyRowIds[dirtyRowIds.length - 1] ?? null;
    setSavingAll(true);
    setSaveError(null);
    try {
      for (const id of dirtyRowIds) {
        const draft = pending[id];
        const row = rowsById.current[id] || rows.find((r) => r.id === id);
        if (!draft || !row) continue;
        const body: {
          status?: string;
          priority?: string;
          owner_id?: string | null;
          due_at?: string | null;
        } = {};
        if ("owner_id" in draft) body.owner_id = draft.owner_id ?? null;
        if ("status" in draft) body.status = draft.status;
        if ("priority" in draft) body.priority = draft.priority;
        if ("due_at" in draft) body.due_at = draft.due_at ?? null;
        if (Object.keys(body).length > 0) {
          // Prefer owner before status so server promotion is not undone.
          const ordered: typeof body = {};
          if ("owner_id" in body) ordered.owner_id = body.owner_id;
          if ("priority" in body) ordered.priority = body.priority;
          if ("due_at" in body) ordered.due_at = body.due_at;
          if ("status" in body) ordered.status = body.status;
          await apiSend(`/api/objects/${id}`, "PATCH", ordered);
        }
        if (draft.classification_category) {
          await apiSend(`/api/objects/${id}/classify`, "POST", {
            classification_category: draft.classification_category,
          });
        }
      }
      setPending({});
      await qc.invalidateQueries({ queryKey: ["work"] });
      await qc.invalidateQueries({ queryKey: ["triage"] });
      await qc.invalidateQueries({ queryKey: ["triage-summary"] });
      await qc.invalidateQueries({ queryKey: ["my-work"] });
      await qc.invalidateQueries({ queryKey: ["control-tower"] });
      if (scrollToId) {
        forceScrollRowId.current = scrollToId;
        replaceWorkParams((params) => {
          params.set("focus", scrollToId);
        });
        await qc.refetchQueries({ queryKey: ["work"] });
      }
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Save failed");
    } finally {
      setSavingAll(false);
    }
  }

  function discardAllPending() {
    setPending({});
    setSaveError(null);
  }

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
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Work List</h1>
          <p className="text-xs text-slate-500">
            Click a column to sort. Shift+click to add a secondary sort. Use the pencil to
            stage edits; Save at the top commits all changes.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {dirtyRowCount > 0 && (
            <span className="text-sm text-amber-800">
              {dirtyFieldCount} unsaved change{dirtyFieldCount === 1 ? "" : "s"} in{" "}
              {dirtyRowCount} row{dirtyRowCount === 1 ? "" : "s"}
            </span>
          )}
          <button
            type="button"
            className="rounded border border-slate-300 bg-white px-3 py-1.5 text-sm disabled:opacity-40"
            disabled={dirtyRowCount === 0 || savingAll}
            onClick={discardAllPending}
          >
            Discard
          </button>
          <button
            type="button"
            className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-40"
            disabled={dirtyRowCount === 0 || savingAll}
            onClick={() => void saveAllPending()}
          >
            {savingAll ? "Saving…" : `Save${dirtyRowCount ? ` (${dirtyRowCount})` : ""}`}
          </button>
        </div>
      </div>
      {saveError && <p className="text-sm text-red-600">{saveError}</p>}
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
            const next = e.target.value;
            setCategory(next);
            replaceWorkParams((params) => {
              if (next) params.set("category", next);
              else params.delete("category");
              params.delete("page");
              params.delete("focus");
            });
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
      {(preset === "quotations" || preset === "" || preset.startsWith("rfq")) &&
        rollup.data && (
          <p className="text-sm text-slate-600">
            Pipeline value: ₹{" "}
            {Number(rollup.data.estimated_value_sum).toLocaleString("en-IN")}
          </p>
        )}
      {byClient.data?.items?.length ? (
        <details className="rounded border bg-white px-3 py-2 text-sm">
          <summary className="cursor-pointer font-medium text-slate-700">
            RFQ value by client (top {byClient.data.items.length})
          </summary>
          <ul className="mt-2 max-h-48 space-y-1 overflow-y-auto text-slate-700">
            {byClient.data.items.map((row) => (
              <li key={row.client} className="flex justify-between gap-4">
                <span className="truncate" title={row.client}>
                  {row.client}{" "}
                  <span className="text-xs text-slate-500">({row.rfq_count})</span>
                </span>
                <span className="shrink-0 tabular-nums">
                  ₹ {Number(row.estimated_value_sum).toLocaleString("en-IN")}
                </span>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
      {isLoading ? (
        <p>Loading…</p>
      ) : (
        <div className="w-full overflow-x-auto rounded-lg border bg-white">
          <table className="w-full min-w-full table-fixed text-sm">
            <thead className="bg-slate-50 text-left">
              <tr>
                <th className={`${th} w-[5.5rem]`} onClick={(e) => onHeaderClick("code", e)}>
                  ID
                  <SortHint specs={sortSpecs} col="code" />
                </th>
                <th className={`${th} w-[6rem]`} onClick={(e) => onHeaderClick("inbox", e)}>
                  Inbox
                  <SortHint specs={sortSpecs} col="inbox" />
                </th>
                <th className="w-[6.5rem] p-2 whitespace-nowrap">Category</th>
                <th className={`${th} w-[28%]`} onClick={(e) => onHeaderClick("title", e)}>
                  Title
                  <SortHint specs={sortSpecs} col="title" />
                </th>
                {showCompany && (
                  <th className={`${th} w-[10rem]`} onClick={(e) => onHeaderClick("company", e)}>
                    Company
                    <SortHint specs={sortSpecs} col="company" />
                  </th>
                )}
                <th className={`${th} w-[8rem]`} onClick={(e) => onHeaderClick("owner", e)}>
                  Owner
                  <SortHint specs={sortSpecs} col="owner" />
                </th>
                <th className={`${th} w-[8rem]`} onClick={(e) => onHeaderClick("status", e)}>
                  Status
                  <SortHint specs={sortSpecs} col="status" />
                </th>
                <th className={`${th} w-[6.5rem]`} onClick={(e) => onHeaderClick("priority", e)}>
                  Priority
                  <SortHint specs={sortSpecs} col="priority" />
                </th>
                <th
                  className={`${th} w-[6.5rem]`}
                  onClick={(e) => onHeaderClick("estimated_value", e)}
                >
                  Value
                  <SortHint specs={sortSpecs} col="estimated_value" />
                </th>
                <th className="w-[12rem] p-2 whitespace-nowrap">Next</th>
                <th className={`${th} w-[9rem]`} onClick={(e) => onHeaderClick("due_at", e)}>
                  Due
                  <SortHint specs={sortSpecs} col="due_at" />
                </th>
                <th className={`${th} w-[6.5rem]`} onClick={(e) => onHeaderClick("latest_email_at", e)}>
                  Latest email
                  <SortHint specs={sortSpecs} col="latest_email_at" />
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const isDirty = dirtyRowIds.includes(row.id);
                return (
                <tr
                  key={row.id}
                  id={`work-row-${row.id}`}
                  className={`border-t ${isDirty ? "bg-amber-50/80" : ""}`}
                >
                  <td className="p-2 align-top text-xs leading-snug break-all">
                    <Link
                      className="text-blue-700 underline"
                      href={objectDetailHref(row.id, {
                        from: "work",
                        preset,
                        page,
                      })}
                    >
                      {row.code}
                    </Link>
                    {isDirty && (
                      <span className="mt-0.5 block text-[10px] font-medium uppercase text-amber-700">
                        edited
                      </span>
                    )}
                  </td>
                  <td
                    className="p-2 text-xs text-slate-600"
                    title={(row.mailboxes || []).join(", ")}
                  >
                    {(row.mailboxes || []).length ? (
                      <ul className="flex flex-col gap-0.5">
                        {(row.mailboxes || []).map((m) => (
                          <li key={m} className="whitespace-nowrap">
                            {m.includes("@") ? m.split("@")[0] : m}
                          </li>
                        ))}
                      </ul>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td className="p-2 align-top text-xs leading-snug">
                    {isUnclassified(row.classification_category) ||
                    (pending[row.id] && "classification_category" in pending[row.id]) ? (
                      <EditableSelect
                        staged
                        wrapDisplay
                        value={displayCategory(row)}
                        display={
                          displayCategory(row)
                            ? categoryLabel(displayCategory(row))
                            : "Unclassified"
                        }
                        disabled={savingAll}
                        options={[
                          { value: "", label: "Unclassified" },
                          ...CLASSIFICATION_CATEGORIES.map((c) => ({
                            value: c,
                            label: categoryLabel(c),
                          })),
                        ]}
                        onChange={(v) => {
                          if (!v) return;
                          stageField(row, "classification_category", v);
                        }}
                      />
                    ) : (
                      <span className="break-words whitespace-normal">
                        {categoryLabel(row.classification_category)}
                      </span>
                    )}
                  </td>
                  <td className="p-2 break-words align-top leading-snug">
                    {row.title}
                    {(row.tags || []).map((t) => (
                      <span
                        key={t}
                        className="ml-2 rounded bg-sky-100 px-1 text-sky-800"
                      >
                        {tagLabel(t)}
                      </span>
                    ))}
                    {!(row.tags || []).includes("follow_up") && row.is_follow_up && (
                      <span className="ml-2 rounded bg-sky-100 px-1 text-sky-800">
                        Follow-up
                      </span>
                    )}
                    {row.is_at_risk && (
                      <span className="ml-2 rounded bg-amber-100 px-1 text-amber-800">at risk</span>
                    )}
                  </td>
                  {showCompany && (
                    <td
                      className="p-2 break-words font-medium text-slate-800"
                      title={(row.party_domains || []).join(", ") || row.party_company || undefined}
                    >
                      {row.party_company || "—"}
                    </td>
                  )}
                  <td className="p-2">
                    <EditableSelect
                      staged
                      value={displayOwnerId(row)}
                      display={ownerDisplayLabel(row)}
                      disabled={savingAll}
                      options={[
                        { value: "", label: "Unowned" },
                        ...(assignees.data || []).map((a) => ({
                          value: a.id,
                          label: a.label,
                        })),
                      ]}
                      onChange={(v) => stageField(row, "owner_id", v || null)}
                    />
                  </td>
                  <td className="p-2">
                    <EditableSelect
                      staged
                      value={displayStatus(row)}
                      display={statusLabel(displayStatus(row))}
                      disabled={savingAll}
                      options={STATUSES.map((s) => ({
                        value: s,
                        label: statusLabel(s),
                      }))}
                      onChange={(v) => stageField(row, "status", v)}
                    />
                  </td>
                  <td className="p-2">
                    <EditableSelect
                      staged
                      value={displayPriority(row)}
                      display={displayPriority(row)}
                      disabled={savingAll}
                      options={PRIORITIES.map((p) => ({ value: p, label: p }))}
                      onChange={(v) => stageField(row, "priority", v)}
                    />
                  </td>
                  <td
                    className="p-2 whitespace-nowrap tabular-nums text-slate-800"
                    title={
                      row.estimated_value != null
                        ? String(row.estimated_value)
                        : undefined
                    }
                  >
                    {formatInr(row.estimated_value)}
                  </td>
                  <td className="p-2 break-words">{row.next_action}</td>
                  <td className="p-2">
                    <EditableDate
                      staged
                      value={displayDue(row)}
                      disabled={savingAll}
                      onChange={(due_at) => stageField(row, "due_at", due_at)}
                    />
                  </td>
                  <td className="p-2 text-xs text-slate-600">
                    {row.latest_email_at ? (
                      <span className="flex flex-col gap-0.5 whitespace-nowrap">
                        <span>
                          {new Date(row.latest_email_at).toLocaleDateString()}
                        </span>
                        <span className="text-slate-500">
                          {new Date(row.latest_email_at).toLocaleTimeString([], {
                            hour: "2-digit",
                            minute: "2-digit",
                          })}
                        </span>
                      </span>
                    ) : (
                      "—"
                    )}
                  </td>
                </tr>
                );
              })}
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
