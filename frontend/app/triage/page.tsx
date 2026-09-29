"use client";

import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { apiGet, apiSend } from "@/lib/api";
import { CLASSIFICATION_CATEGORIES, categoryLabel } from "@/lib/categories";
import { PaginationBar } from "@/components/PaginationBar";
import {
  appendFilterParams,
  filterQueryKey,
  useGlobalFilters,
} from "@/lib/globalFilters";

const PAGE_SIZE = 100;

type TriageItem = {
  raw_email_id: string;
  subject?: string;
  from_email?: string;
  triage_state: string;
  processing_state: string;
  object_code?: string;
  object_type?: string;
  classification_category?: string;
  ai_confidence?: number;
  ai_summary?: string;
  business_intent?: string;
  action_required?: boolean;
  urgency?: string;
  classification_deadline?: string;
  customer_or_supplier?: string;
  entity_name?: string;
  mailbox_count: number;
  mailboxes: string[];
};

type Summary = {
  counts: {
    classified: number;
    information: number;
    publications: number;
    unclassified: number;
  };
  categories: string[];
};

type Page<T> = { items: T[]; total: number; page: number; page_size: number };

const TABS = [
  { id: "classified", label: "Classified" },
  { id: "information", label: "Information" },
  { id: "publications", label: "Publications" },
  { id: "unclassified", label: "Unclassified" },
] as const;

function ClassificationStrip({ item }: { item: TriageItem }) {
  const chips: string[] = [];
  if (item.business_intent && item.business_intent !== "unknown") {
    chips.push(`intent: ${item.business_intent.replace(/_/g, " ")}`);
  }
  if (item.action_required) chips.push("action required");
  if (item.urgency && item.urgency !== "UNKNOWN" && item.urgency !== "NONE") {
    chips.push(`urgency: ${item.urgency}`);
  }
  if (item.classification_deadline) chips.push(`deadline: ${item.classification_deadline}`);
  if (item.customer_or_supplier && item.customer_or_supplier !== "unknown") {
    chips.push(item.customer_or_supplier.replace(/_/g, " "));
  }
  if (item.entity_name) chips.push(item.entity_name);
  if (chips.length === 0) return null;
  return (
    <div className="mt-1.5 flex flex-wrap gap-1.5">
      {chips.map((c) => (
        <span
          key={c}
          className="rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-700"
        >
          {c}
        </span>
      ))}
    </div>
  );
}

type Assignee = {
  id: string;
  name: string;
  email: string;
  label: string;
};

export default function TriagePage() {
  return (
    <Suspense fallback={<p>Loading…</p>}>
      <TriageInner />
    </Suspense>
  );
}

function TriageInner() {
  const qc = useQueryClient();
  const search = useSearchParams();
  const { filters } = useGlobalFilters();
  const filterKey = filterQueryKey(filters);
  const initialTab = (search.get("tab") as (typeof TABS)[number]["id"]) || "classified";
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>(
    TABS.some((t) => t.id === initialTab) ? initialTab : "classified"
  );
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [owners, setOwners] = useState<Record<string, string>>({});
  const [page, setPage] = useState(1);

  useEffect(() => {
    const t = search.get("tab") as (typeof TABS)[number]["id"] | null;
    if (t && TABS.some((item) => item.id === t)) setTab(t);
  }, [search]);

  useEffect(() => {
    setPage(1);
  }, [tab, filterKey]);

  const summary = useQuery({
    queryKey: ["triage-summary", filterKey],
    queryFn: () => {
      const params = new URLSearchParams();
      appendFilterParams(params, filters);
      const qs = params.toString();
      return apiGet<Summary>(`/api/triage/summary${qs ? `?${qs}` : ""}`);
    },
  });
  const assignees = useQuery({
    queryKey: ["assignees"],
    queryFn: () => apiGet<Assignee[]>("/api/admin/assignees"),
  });
  const { data, isLoading, error } = useQuery({
    queryKey: ["triage", tab, page, filterKey],
    queryFn: () => {
      const params = new URLSearchParams();
      params.set("tab", tab);
      params.set("page", String(page));
      params.set("page_size", String(PAGE_SIZE));
      appendFilterParams(params, filters);
      return apiGet<Page<TriageItem>>(`/api/triage?${params.toString()}`);
    },
  });
  const items = data?.items ?? [];
  const total = data?.total ?? 0;

  const decide = useMutation({
    mutationFn: ({
      id,
      action,
      owner_id,
    }: {
      id: string;
      action: string;
      owner_id?: string;
    }) => apiSend(`/api/triage/${id}/decide`, "POST", { action, owner_id: owner_id || null }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["triage"] });
      qc.invalidateQueries({ queryKey: ["triage-summary"] });
      qc.invalidateQueries({ queryKey: ["work"] });
    },
  });
  const classify = useMutation({
    mutationFn: ({ id, classification_category }: { id: string; classification_category: string }) =>
      apiSend(`/api/triage/${id}/classify`, "POST", { classification_category }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["triage"] });
      qc.invalidateQueries({ queryKey: ["triage-summary"] });
      qc.invalidateQueries({ queryKey: ["work"] });
    },
  });

  const categories = summary.data?.categories?.length
    ? summary.data.categories
    : CLASSIFICATION_CATEGORIES;

  if (error) return <p className="text-red-600">Sign in required or API unavailable.</p>;

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Triage</h1>
      <p className="text-sm text-slate-600">
        Information is kept separate from other classified work. Unclassified items can be labelled manually.
        Assign an owner (mailbox or Admin assignee) when accepting.
      </p>
      <div className="flex flex-wrap gap-2">
        {TABS.map((item) => (
          <button
            key={item.id}
            onClick={() => {
              setTab(item.id);
              setPage(1);
            }}
            className={`rounded-full px-3 py-1 text-sm border ${
              tab === item.id ? "bg-slate-900 text-white" : "bg-white"
            }`}
          >
            {item.label}
            {summary.data ? ` (${summary.data.counts[item.id]})` : ""}
          </button>
        ))}
      </div>
      {isLoading ? (
        <p>Loading triage…</p>
      ) : (
        <div className="space-y-3">
          <PaginationBar
            page={page}
            pageSize={PAGE_SIZE}
            total={total}
            onPageChange={setPage}
          />
          {items.length === 0 && <p className="text-slate-500">Nothing in this tab.</p>}
          {items.map((item) => (
            <div key={item.raw_email_id} className="rounded-lg border bg-white p-4 shadow-sm">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0 flex-1">
                  <div className="font-medium">
                    {tab === "unclassified" ? (
                      <Link
                        href={`/triage/${item.raw_email_id}`}
                        className="text-blue-800 hover:underline"
                      >
                        {item.subject || "(no subject)"}
                      </Link>
                    ) : (
                      item.subject || "(no subject)"
                    )}
                  </div>
                  <div className="text-sm text-slate-500">
                    {item.from_email} · {categoryLabel(item.classification_category || item.object_type)}{" "}
                    {item.ai_confidence != null &&
                      `· ${Math.round(Number(item.ai_confidence) * 100)}%`}
                    {item.object_code && ` · ${item.object_code}`}
                    {(item.mailboxes || []).length > 0 &&
                      ` · inbox: ${(item.mailboxes || [])
                        .map((m) => (m.includes("@") ? m.split("@")[0] : m))
                        .join(", ")}`}
                  </div>
                  <ClassificationStrip item={item} />
                  <p className="mt-2 text-sm text-slate-700">{item.ai_summary}</p>
                  {tab === "unclassified" && (
                    <Link
                      href={`/triage/${item.raw_email_id}`}
                      className="mt-2 inline-block text-sm text-blue-700 underline"
                    >
                      Open details to read &amp; classify
                    </Link>
                  )}
                </div>
                <div className="flex flex-col items-stretch gap-2">
                  {tab === "unclassified" && (
                    <div className="flex gap-2">
                      <select
                        className="rounded border bg-white px-2 py-1 text-sm"
                        value={drafts[item.raw_email_id] || ""}
                        onChange={(e) =>
                          setDrafts((current) => ({
                            ...current,
                            [item.raw_email_id]: e.target.value,
                          }))
                        }
                      >
                        <option value="">Classify as…</option>
                        {categories.map((category) => (
                          <option key={category} value={category}>
                            {categoryLabel(category)}
                          </option>
                        ))}
                      </select>
                      <button
                        className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
                        disabled={!drafts[item.raw_email_id] || classify.isPending}
                        onClick={() =>
                          classify.mutate({
                            id: item.raw_email_id,
                            classification_category: drafts[item.raw_email_id],
                          })
                        }
                      >
                        Save
                      </button>
                    </div>
                  )}
                  <select
                    className="rounded border bg-white px-2 py-1 text-sm"
                    value={owners[item.raw_email_id] || ""}
                    onChange={(e) =>
                      setOwners((current) => ({
                        ...current,
                        [item.raw_email_id]: e.target.value,
                      }))
                    }
                  >
                    <option value="">Owner (optional)</option>
                    {(assignees.data || []).map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.label}
                      </option>
                    ))}
                  </select>
                  <div className="flex gap-2">
                    <button
                      className="rounded bg-emerald-600 px-3 py-1.5 text-sm text-white disabled:opacity-50"
                      disabled={!item.object_code || decide.isPending}
                      onClick={() =>
                        decide.mutate({
                          id: item.raw_email_id,
                          action: "accept",
                          owner_id: owners[item.raw_email_id] || undefined,
                        })
                      }
                    >
                      Accept
                    </button>
                    <button
                      className="rounded border px-3 py-1.5 text-sm"
                      onClick={() => decide.mutate({ id: item.raw_email_id, action: "reject" })}
                    >
                      Reject
                    </button>
                  </div>
                </div>
              </div>
            </div>
          ))}
          {items.length > 0 && (
            <PaginationBar
              page={page}
              pageSize={PAGE_SIZE}
              total={total}
              onPageChange={setPage}
            />
          )}
        </div>
      )}
    </div>
  );
}
