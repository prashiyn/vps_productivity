"use client";

import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { apiGet, apiSend } from "@/lib/api";
import { CLASSIFICATION_CATEGORIES, categoryLabel } from "@/lib/categories";
import { PaginationBar } from "@/components/PaginationBar";
import {
  appendFilterParams,
  filterQueryKey,
  useGlobalFilters,
} from "@/lib/globalFilters";
import { TRIAGE_TABS, triageDetailHref } from "@/lib/nav";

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
  suggested_owner_id?: string | null;
  mailbox_count: number;
  mailboxes: string[];
  related_email_count?: number;
};

type Summary = {
  counts: {
    pre_confirmed: number;
    suggested: number;
    needs_review: number;
  };
  categories: string[];
  thresholds?: { auto: number; suggest: number };
};

type Page<T> = { items: T[]; total: number; page: number; page_size: number };

const TABS = TRIAGE_TABS;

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

function parsePage(raw: string | null): number {
  const n = Number(raw || "1");
  return Number.isFinite(n) && n >= 1 ? Math.floor(n) : 1;
}

export default function TriagePage() {
  return (
    <Suspense fallback={<p>Loading…</p>}>
      <TriageInner />
    </Suspense>
  );
}

function TriageInner() {
  const qc = useQueryClient();
  const router = useRouter();
  const search = useSearchParams();
  const { filters } = useGlobalFilters();
  const filterKey = filterQueryKey(filters);
  const legacyTabMap: Record<string, (typeof TABS)[number]["id"]> = {
    classified: "pre_confirmed",
    information: "suggested",
    publications: "suggested",
    unclassified: "needs_review",
  };
  const rawTab = search.get("tab") || "pre_confirmed";
  const initialTab = (
    TABS.some((t) => t.id === rawTab)
      ? rawTab
      : legacyTabMap[rawTab] || "pre_confirmed"
  ) as (typeof TABS)[number]["id"];
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>(initialTab);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [owners, setOwners] = useState<Record<string, string>>({});
  const [bulkError, setBulkError] = useState<string | null>(null);
  const page = parsePage(search.get("page"));
  const focusId = search.get("focus");
  const skipFilterReset = useRef(true);

  const pendingDrafts = Object.entries(drafts).filter(([, cat]) => Boolean(cat));
  const pendingCount = pendingDrafts.length;

  useEffect(() => {
    const t = search.get("tab");
    if (!t) return;
    if (TABS.some((item) => item.id === t)) {
      setTab(t as (typeof TABS)[number]["id"]);
      return;
    }
    const mapped = legacyTabMap[t];
    if (mapped) setTab(mapped);
  }, [search]);

  function replaceTriageParams(mutate: (params: URLSearchParams) => void) {
    const params = new URLSearchParams(search.toString());
    mutate(params);
    const q = params.toString();
    router.replace(q ? `/triage?${q}` : "/triage");
  }

  function setPage(next: number) {
    replaceTriageParams((params) => {
      if (next > 1) params.set("page", String(next));
      else params.delete("page");
      params.delete("focus");
    });
  }

  function selectTab(next: (typeof TABS)[number]["id"]) {
    setTab(next);
    replaceTriageParams((params) => {
      params.set("tab", next);
      params.delete("page");
      params.delete("focus");
    });
  }

  useEffect(() => {
    if (skipFilterReset.current) {
      skipFilterReset.current = false;
      return;
    }
    replaceTriageParams((params) => {
      params.delete("page");
      params.delete("focus");
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- intentional: filters only
  }, [filterKey]);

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

  useEffect(() => {
    if (!focusId || isLoading) return;
    const el = document.getElementById(`triage-item-${focusId}`);
    if (!el) return;
    el.scrollIntoView({ block: "center", behavior: "smooth" });
    el.classList.add("ring-2", "ring-amber-400", "bg-amber-50");
    const t = window.setTimeout(() => {
      el.classList.remove("ring-2", "ring-amber-400", "bg-amber-50");
    }, 2000);
    return () => window.clearTimeout(t);
  }, [focusId, isLoading, items]);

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
  const bulkClassify = useMutation({
    mutationFn: (
      items: { raw_email_id: string; classification_category: string; owner_id?: string }[]
    ) =>
      apiSend<{
        classified: number;
        failed: number;
        errors: { raw_email_id: string; error: string }[];
      }>("/api/triage/bulk-classify", "POST", { items }),
    onSuccess: (result, items) => {
      const failedIds = new Set((result.errors || []).map((e) => e.raw_email_id));
      setDrafts((current) => {
        const next = { ...current };
        for (const item of items) {
          if (!failedIds.has(item.raw_email_id)) delete next[item.raw_email_id];
        }
        return next;
      });
      setOwners((current) => {
        const next = { ...current };
        for (const item of items) {
          if (!failedIds.has(item.raw_email_id)) delete next[item.raw_email_id];
        }
        return next;
      });
      if (result.failed > 0) {
        setBulkError(
          `Saved ${result.classified}, ${result.failed} failed` +
            (result.errors?.[0]?.error ? `: ${result.errors[0].error}` : "")
        );
      } else {
        setBulkError(null);
      }
      qc.invalidateQueries({ queryKey: ["triage"] });
      qc.invalidateQueries({ queryKey: ["triage-summary"] });
      qc.invalidateQueries({ queryKey: ["work"] });
    },
    onError: (err: Error) => {
      setBulkError(err.message || "Bulk save failed");
    },
  });

  function saveAllDrafts() {
    if (pendingCount === 0 || bulkClassify.isPending) return;
    setBulkError(null);
    bulkClassify.mutate(
      pendingDrafts.map(([raw_email_id, classification_category]) => ({
        raw_email_id,
        classification_category,
        owner_id: owners[raw_email_id] || undefined,
      }))
    );
  }

  // Clear drafts that no longer appear on this page when tab/page changes,
  // but keep drafts for ids still listed so paging within a batch stays usable.
  useEffect(() => {
    setBulkError(null);
  }, [tab, page, filterKey]);

  const categories = summary.data?.categories?.length
    ? summary.data.categories
    : CLASSIFICATION_CATEGORIES;

  if (error) return <p className="text-red-600">Sign in required or API unavailable.</p>;

  const autoPct = Math.round((summary.data?.thresholds?.auto ?? 0.95) * 100);
  const suggestPct = Math.round((summary.data?.thresholds?.suggest ?? 0.8) * 100);

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Triage</h1>
      <p className="text-sm text-slate-600">
        Routed by AI confidence: <strong>Pre-confirmed</strong> ≥{autoPct}% (bulk-accept ready) ·{" "}
        <strong>Suggested</strong> {suggestPct}–{autoPct - 1}% · <strong>Needs review</strong> &lt;
        {suggestPct}% or unclassified. Tick Ignore or pick a category, then <strong>Save all</strong>
        . An owner chosen on the card is saved with that classification. Accept confirms the item.
      </p>
      <div className="flex flex-wrap gap-2">
        {TABS.map((item) => (
          <button
            key={item.id}
            onClick={() => selectTab(item.id)}
            className={`rounded-full px-3 py-1 text-sm border ${
              tab === item.id ? "bg-slate-900 text-white" : "bg-white"
            }`}
          >
            {item.label}
            {summary.data
              ? ` (${summary.data.counts[item.id as keyof Summary["counts"]] ?? 0})`
              : ""}
          </button>
        ))}
      </div>
      {pendingCount > 0 && (
        <div className="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-300 bg-amber-50 px-4 py-3 shadow-sm">
          <p className="text-sm text-slate-800">
            {pendingCount} classification{pendingCount === 1 ? "" : "s"} ready to save
            {bulkError && <span className="ml-2 text-red-700">· {bulkError}</span>}
          </p>
          <div className="flex gap-2">
            <button
              type="button"
              className="rounded border bg-white px-3 py-1.5 text-sm"
              disabled={bulkClassify.isPending}
              onClick={() => {
                setDrafts({});
                setBulkError(null);
              }}
            >
              Clear drafts
            </button>
            <button
              type="button"
              className="rounded bg-slate-900 px-4 py-1.5 text-sm text-white disabled:opacity-50"
              disabled={bulkClassify.isPending}
              onClick={saveAllDrafts}
            >
              {bulkClassify.isPending ? "Saving…" : `Save all (${pendingCount})`}
            </button>
          </div>
        </div>
      )}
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
          {items.map((item) => {
            const detailHref = triageDetailHref(item.raw_email_id, { tab, page });
            const draft = drafts[item.raw_email_id] || "";
            return (
              <div
                key={item.raw_email_id}
                id={`triage-item-${item.raw_email_id}`}
                className={`rounded-lg border bg-white p-4 shadow-sm transition-colors ${
                  draft ? "border-amber-300 ring-1 ring-amber-200" : ""
                }`}
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="font-medium">
                      <Link href={detailHref} className="text-blue-800 hover:underline">
                        {item.subject || "(no subject)"}
                      </Link>
                    </div>
                    <div className="text-sm text-slate-500">
                      {item.from_email} ·{" "}
                      {categoryLabel(item.classification_category || item.object_type)}{" "}
                      {item.ai_confidence != null &&
                        `· ${Math.round(Number(item.ai_confidence) * 100)}%`}
                      {item.object_code && ` · ${item.object_code}`}
                      {(item.related_email_count ?? 1) > 1 &&
                        ` · ${item.related_email_count} emails in chain`}
                      {(item.mailboxes || []).length > 0 &&
                        ` · inbox: ${(item.mailboxes || [])
                          .map((m) => (m.includes("@") ? m.split("@")[0] : m))
                          .join(", ")}`}
                    </div>
                    <ClassificationStrip item={item} />
                    <p className="mt-2 text-sm text-slate-700">{item.ai_summary}</p>
                    <Link
                      href={detailHref}
                      className="mt-2 inline-block text-sm text-blue-700 underline"
                    >
                      Open details to read &amp; classify
                    </Link>
                  </div>
                  <div className="flex flex-col items-stretch gap-2">
                    <label className="flex items-center gap-2 rounded border border-slate-200 bg-slate-50 px-2 py-1.5 text-sm">
                      <input
                        type="checkbox"
                        className="h-4 w-4"
                        checked={draft === "IGNORE"}
                        onChange={(e) =>
                          setDrafts((current) => {
                            const next = { ...current };
                            if (e.target.checked) next[item.raw_email_id] = "IGNORE";
                            else if (next[item.raw_email_id] === "IGNORE") {
                              delete next[item.raw_email_id];
                            }
                            return next;
                          })
                        }
                      />
                      <span className="font-medium text-slate-800">Ignore</span>
                    </label>
                    <select
                      className="rounded border bg-white px-2 py-1 text-sm disabled:bg-slate-100 disabled:text-slate-500"
                      value={draft === "IGNORE" ? "IGNORE" : draft}
                      disabled={draft === "IGNORE"}
                      onChange={(e) =>
                        setDrafts((current) => {
                          const next = { ...current };
                          if (e.target.value) next[item.raw_email_id] = e.target.value;
                          else delete next[item.raw_email_id];
                          return next;
                        })
                      }
                    >
                      <option value="">Classify as…</option>
                      {categories.map((category) => (
                        <option key={category} value={category}>
                          {categoryLabel(category)}
                        </option>
                      ))}
                    </select>
                    {draft && (
                      <p className="text-xs text-amber-800">
                        Draft: {categoryLabel(draft)} — use Save all
                      </p>
                    )}
                    <select
                      className="rounded border bg-white px-2 py-1 text-sm"
                      value={
                        item.raw_email_id in owners
                          ? owners[item.raw_email_id]
                          : item.suggested_owner_id || ""
                      }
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
                        disabled={!item.object_code || decide.isPending || draft === "IGNORE"}
                        onClick={() =>
                          decide.mutate({
                            id: item.raw_email_id,
                            action: "accept",
                            owner_id:
                              (item.raw_email_id in owners
                                ? owners[item.raw_email_id]
                                : item.suggested_owner_id) || undefined,
                          })
                        }
                      >
                        Accept
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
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
