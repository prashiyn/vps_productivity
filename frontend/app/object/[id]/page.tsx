"use client";

import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Suspense, useEffect, useRef, useState } from "react";
import { apiDownload, apiGet, apiOpenBlob, apiSend, apiUpload } from "@/lib/api";
import { isManagerRole, useMe } from "@/lib/auth";
import { CLASSIFICATION_CATEGORIES, categoryLabel } from "@/lib/categories";
import { TypeDetails } from "@/components/TypeDetails";
import { ThreadWork } from "@/components/ThreadWork";
import { EditableCompanyBadge } from "@/components/EditableCompanyBadge";
import { EmailThreadPanel } from "@/components/EmailThreadPanel";
import { backNavFromSearch } from "@/lib/nav";

function dueInputClass(dueDate: string) {
  if (!dueDate) return "";
  const d = new Date(`${dueDate}T00:00:00`);
  if (Number.isNaN(d.getTime())) return "";
  const now = new Date();
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const end = new Date(start);
  end.setDate(end.getDate() + 1);
  if (d < start) return "border-red-400 text-red-800";
  if (d >= start && d < end) return "border-orange-400 text-orange-800";
  return "";
}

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

type Assignee = {
  id: string;
  label: string;
  email: string;
};

function statusLabel(s: string) {
  return s.replace(/_/g, " ");
}

function activityLabel(type: string) {
  return type.replace(/_/g, " ");
}

function toDateInput(value?: string | null) {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function ClassificationStrip({ obj }: { obj: any }) {
  const chips: string[] = [];
  if (obj.business_intent && obj.business_intent !== "unknown") {
    chips.push(`intent: ${String(obj.business_intent).replace(/_/g, " ")}`);
  }
  if (obj.action_required) chips.push("action required");
  if (obj.urgency && obj.urgency !== "UNKNOWN" && obj.urgency !== "NONE") {
    chips.push(`urgency: ${obj.urgency}`);
  }
  if (obj.classification_deadline) chips.push(`deadline: ${obj.classification_deadline}`);
  if (obj.customer_or_supplier && obj.customer_or_supplier !== "unknown") {
    chips.push(String(obj.customer_or_supplier).replace(/_/g, " "));
  }
  if (obj.entity_name) chips.push(obj.entity_name);
  if (chips.length === 0) return null;
  return (
    <div className="mt-2 flex flex-wrap gap-1.5">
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

function StructuredSummary({ summary }: { summary: any }) {
  if (!summary || typeof summary !== "object") return null;
  const waiting = summary.waiting_for;
  const waitingText =
    waiting && typeof waiting === "object"
      ? [waiting.party_waiting, waiting.waiting_on, waiting.waiting_from]
          .filter(Boolean)
          .join(" · ")
      : null;
  const rows: { label: string; value: string | null | undefined }[] = [
    { label: "Current status", value: summary.current_status },
    { label: "Waiting for", value: waitingText },
    { label: "Blocker", value: summary.blocker },
    { label: "Next action", value: summary.next_action },
    { label: "Risk", value: summary.risk },
    {
      label: "Important deadline",
      value: summary.important_deadline
        ? String(summary.important_deadline).slice(0, 10)
        : null,
    },
  ];
  const commitments: any[] = Array.isArray(summary.commitments) ? summary.commitments : [];
  return (
    <div className="mt-3 space-y-2 text-sm">
      {rows.map(
        (r) =>
          r.value && (
            <div key={r.label} className="grid grid-cols-[8rem_1fr] gap-2">
              <div className="font-medium text-slate-500">{r.label}</div>
              <div className="text-slate-800">{r.value}</div>
            </div>
          )
      )}
      {commitments.length > 0 && (
        <div className="grid grid-cols-[8rem_1fr] gap-2">
          <div className="font-medium text-slate-500">Commitments</div>
          <ul className="list-disc space-y-1 pl-4">
            {commitments.map((c, i) => (
              <li key={i}>
                <span className="font-medium">{c.party}</span>: {c.commitment}
                {c.deadline ? ` (by ${String(c.deadline).slice(0, 10)})` : ""}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function TimelineBody({ text }: { text: string }) {
  const [expanded, setExpanded] = useState(false);
  const normalized = text.replace(/\r\n/g, "\n").trim();
  const lines = normalized.split("\n");
  const long = normalized.length > 500 || lines.length > 8;
  const shown =
    !expanded && long
      ? lines.slice(0, 6).join("\n") + (lines.length > 6 ? "\n…" : "")
      : normalized;

  return (
    <div className="mt-2">
      <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words rounded-md bg-slate-50 p-3 font-sans text-xs leading-relaxed text-slate-700">
        {shown}
      </pre>
      {long && (
        <button
          type="button"
          className="mt-1 text-xs text-blue-700 underline"
          onClick={() => setExpanded((v) => !v)}
        >
          {expanded ? "Show less" : "Show full message"}
        </button>
      )}
    </div>
  );
}

function isRawEmailId(ref: string | null | undefined): boolean {
  if (!ref) return false;
  return /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(
    ref
  );
}

function TimelineItem({
  activity: a,
  onOpenSource,
}: {
  activity: any;
  onOpenSource?: (rawEmailId: string) => void;
}) {
  const [showRecipients, setShowRecipients] = useState(false);
  const changes = a.changes;
  const to = Array.isArray(a.to_emails) ? a.to_emails : [];
  const cc = Array.isArray(a.cc_emails) ? a.cc_emails : [];
  const bcc = Array.isArray(a.bcc_emails) ? a.bcc_emails : [];
  const hasRecipients = a.from_email || to.length || cc.length || bcc.length;
  const sourceId = isRawEmailId(a.source_ref) ? String(a.source_ref) : null;
  const recipientSummary = [
    a.from_email ? `From ${a.from_email}` : null,
    to.length ? `To ${to.length}` : null,
    cc.length ? `Cc ${cc.length}` : null,
    bcc.length ? `Bcc ${bcc.length}` : null,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <li className="relative pl-4">
      <span className="absolute left-[-5px] top-1.5 h-2.5 w-2.5 rounded-full bg-slate-300" />
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs font-medium capitalize text-slate-700">
          {activityLabel(a.activity_type || "activity")}
        </span>
        <span className="text-xs text-slate-500">
          {a.occurred_at ? new Date(a.occurred_at).toLocaleString() : ""}
        </span>
        {sourceId && onOpenSource && (
          <button
            type="button"
            className="text-xs text-blue-700 underline underline-offset-2 hover:text-blue-900"
            onClick={() => onOpenSource(sourceId)}
          >
            Open source
          </button>
        )}
      </div>
      {a.description && (
        <p className="mt-1 text-sm font-medium text-slate-800">{a.description}</p>
      )}
      {hasRecipients && (
        <div className="mt-1.5">
          <button
            type="button"
            className="text-xs text-slate-500 hover:text-slate-800 underline-offset-2 hover:underline"
            onClick={() => setShowRecipients((v) => !v)}
          >
            {showRecipients ? "Hide recipients" : `Recipients · ${recipientSummary}`}
          </button>
          {showRecipients && (
            <div className="mt-1.5 space-y-1 rounded-md border border-slate-100 bg-slate-50/80 px-3 py-2 text-xs text-slate-700">
              {a.from_email && (
                <div className="grid grid-cols-[2.5rem_1fr] gap-2">
                  <span className="font-medium text-slate-500">From</span>
                  <span className="break-all">{a.from_email}</span>
                </div>
              )}
              {to.length > 0 && (
                <div className="grid grid-cols-[2.5rem_1fr] gap-2">
                  <span className="font-medium text-slate-500">To</span>
                  <span className="break-all">{to.join(", ")}</span>
                </div>
              )}
              {cc.length > 0 && (
                <div className="grid grid-cols-[2.5rem_1fr] gap-2">
                  <span className="font-medium text-slate-500">Cc</span>
                  <span className="break-all">{cc.join(", ")}</span>
                </div>
              )}
              {bcc.length > 0 && (
                <div className="grid grid-cols-[2.5rem_1fr] gap-2">
                  <span className="font-medium text-slate-500">Bcc</span>
                  <span className="break-all">{bcc.join(", ")}</span>
                </div>
              )}
            </div>
          )}
        </div>
      )}
      {changes && typeof changes === "object" && changes.field && (
        <p className="mt-1 text-xs text-slate-500">
          {`${changes.field}: ${String(changes.old ?? "—")} → ${String(changes.new ?? "—")}`}
        </p>
      )}
      {a.original_text && <TimelineBody text={a.original_text} />}
    </li>
  );
}

function PeoplePanel({ people }: { people: any }) {
  if (!people) return null;
  const customer = people.customer_side || [];
  const vps = people.vps_side || [];
  if (!customer.length && !vps.length) {
    return (
      <section className="rounded-lg border bg-white p-4">
        <h2 className="font-semibold">People</h2>
        <p className="mt-2 text-sm text-slate-500">No people linked yet.</p>
      </section>
    );
  }
  return (
    <section className="rounded-lg border bg-white p-4">
      <h2 className="font-semibold">People</h2>
      <div className="mt-3 grid gap-4 sm:grid-cols-2 text-sm">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Customer side
          </h3>
          <ul className="mt-2 space-y-2">
            {customer.length === 0 && (
              <li className="text-slate-500">—</li>
            )}
            {customer.map((p: any, i: number) => (
              <li key={`c-${p.email || p.name || i}`} className="rounded border border-slate-100 px-2 py-1.5">
                <div className="font-medium text-slate-800">{p.name || p.email || "—"}</div>
                {p.name && p.email && (
                  <div className="break-all text-xs text-slate-600">{p.email}</div>
                )}
                <div className="text-xs text-slate-500">
                  {String(p.role || "").replace(/_/g, " ")}
                  {(p.sources || []).length ? ` · ${(p.sources as string[]).join(", ")}` : ""}
                </div>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            VPS side
          </h3>
          <ul className="mt-2 space-y-2">
            {vps.length === 0 && <li className="text-slate-500">—</li>}
            {vps.map((p: any, i: number) => (
              <li key={`v-${p.email || p.name || i}`} className="rounded border border-slate-100 px-2 py-1.5">
                <div className="font-medium text-slate-800">{p.name || p.email || "—"}</div>
                {p.name && p.email && (
                  <div className="break-all text-xs text-slate-600">{p.email}</div>
                )}
                <div className="text-xs text-slate-500">
                  {String(p.role || "").replace(/_/g, " ")}
                  {(p.sources || []).length ? ` · ${(p.sources as string[]).join(", ")}` : ""}
                </div>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}

export default function ObjectPage() {
  return (
    <Suspense fallback={<p>Loading…</p>}>
      <ObjectPageInner />
    </Suspense>
  );
}

function ObjectPageInner() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const search = useSearchParams();
  const back = backNavFromSearch(search, { focusId: id });
  const qc = useQueryClient();
  const { data: me } = useMe();
  const manager = isManagerRole(me?.role);
  const [note, setNote] = useState("");
  const [enrichKind, setEnrichKind] = useState<"note" | "phone_call" | "verbal_conversation">(
    "verbal_conversation"
  );
  const [proposal, setProposal] = useState<{
    activity_id: string;
    summary?: string;
    field_updates: { field: string; value: unknown; confidence?: number }[];
    suggested_tasks: { title: string; due?: string | null }[];
    commitments: { party: string; text: string; due?: string | null }[];
  } | null>(null);
  const [applyFields, setApplyFields] = useState(true);
  const [applyTasks, setApplyTasks] = useState(true);
  const [applyCommitments, setApplyCommitments] = useState(true);
  const [taskAssignees, setTaskAssignees] = useState<Record<string, string>>({});
  const [uploadError, setUploadError] = useState<string | null>(null);
  const enrichRef = useRef<HTMLElement | null>(null);
  const [category, setCategory] = useState("");
  const [nextAction, setNextAction] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [quotedValue, setQuotedValue] = useState("");
  const [focusEmailId, setFocusEmailId] = useState<string | null>(null);

  const { data, isLoading, error } = useQuery({
    queryKey: ["object", id],
    queryFn: () => apiGet<any>(`/api/objects/${id}`),
  });
  const assignees = useQuery({
    queryKey: ["assignees"],
    queryFn: () => apiGet<Assignee[]>("/api/admin/assignees"),
  });
  const tagCatalog = useQuery({
    queryKey: ["admin-labels", "tag"],
    queryFn: () => apiGet<{ id: string; key: string; label: string }[]>("/api/admin/labels?kind=tag"),
  });
  const triageCats = useQuery({
    queryKey: ["triage-summary"],
    queryFn: () => apiGet<{ categories: string[] }>("/api/triage/summary"),
  });
  const classifyOptions = triageCats.data?.categories?.length
    ? triageCats.data.categories
    : CLASSIFICATION_CATEGORIES;

  useEffect(() => {
    if (!data?.object) return;
    setNextAction(data.object.next_action || "");
    setDueDate(toDateInput(data.object.due_at));
    setQuotedValue(
      data.object.estimated_value != null && data.object.estimated_value !== ""
        ? String(data.object.estimated_value)
        : ""
    );
  }, [data?.object]);

  useEffect(() => {
    const enrichParam = search.get("enrich");
    if (enrichParam === "call") {
      setEnrichKind("phone_call");
      enrichRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    } else if (enrichParam === "note") {
      setEnrichKind("note");
      enrichRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    } else if (enrichParam === "upload") {
      enrichRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [search]);

  const patch = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      apiSend(`/api/objects/${id}`, "PATCH", body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["object", id] });
      qc.invalidateQueries({ queryKey: ["work"] });
    },
  });

  const saveDetails = useMutation({
    mutationFn: (fields: Record<string, unknown>) =>
      apiSend(`/api/objects/${id}/details`, "PATCH", { fields }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["object", id] });
    },
  });

  const proposeEnrich = useMutation({
    mutationFn: () =>
      apiSend<{
        activity_id: string;
        summary?: string;
        field_updates: { field: string; value: unknown; confidence?: number }[];
        suggested_tasks: { title: string; due?: string | null }[];
        commitments: { party: string; text: string; due?: string | null }[];
      }>(`/api/objects/${id}/enrich`, "POST", {
        text: note,
        kind: enrichKind,
      }),
    onSuccess: (result) => {
      setProposal(result);
      setApplyFields(true);
      setApplyTasks(true);
      setApplyCommitments(true);
      const defaults: Record<string, string> = {};
      for (const t of result.suggested_tasks || []) {
        if (t.title) defaults[t.title] = "";
      }
      setTaskAssignees(defaults);
      qc.invalidateQueries({ queryKey: ["object", id] });
    },
  });

  const confirmEnrich = useMutation({
    mutationFn: () => {
      if (!proposal?.activity_id) throw new Error("No proposal to confirm");
      const assignees: Record<string, string> = {};
      for (const [title, aid] of Object.entries(taskAssignees)) {
        if (aid) assignees[title] = aid;
      }
      return apiSend(`/api/objects/${id}/enrich/confirm`, "POST", {
        activity_id: proposal.activity_id,
        apply_field_updates: applyFields,
        apply_tasks: applyTasks,
        apply_commitments: applyCommitments,
        task_assignees: Object.keys(assignees).length ? assignees : undefined,
      });
    },
    onSuccess: () => {
      setNote("");
      setProposal(null);
      setTaskAssignees({});
      qc.invalidateQueries({ queryKey: ["object", id] });
      qc.invalidateQueries({ queryKey: ["work"] });
      qc.invalidateQueries({ queryKey: ["my-work"] });
    },
  });

  const uploadDoc = useMutation({
    mutationFn: async (file: File) => {
      const fd = new FormData();
      fd.append("file", file);
      return apiUpload<{ id: string; filename: string }>(`/api/objects/${id}/documents`, fd);
    },
    onSuccess: () => {
      setUploadError(null);
      qc.invalidateQueries({ queryKey: ["object", id] });
    },
    onError: (err: Error) => setUploadError(err.message),
  });
  const classify = useMutation({
    mutationFn: () =>
      apiSend<{ status?: string }>(`/api/objects/${id}/classify`, "POST", {
        classification_category: category,
      }),
    onSuccess: (result) => {
      setCategory("");
      qc.invalidateQueries({ queryKey: ["object", id] });
      qc.invalidateQueries({ queryKey: ["work"] });
      qc.invalidateQueries({ queryKey: ["triage"] });
      qc.invalidateQueries({ queryKey: ["triage-summary"] });
      if (result?.status === "ignored") {
        router.push(back.href);
      }
    },
  });

  if (isLoading) return <p>Loading…</p>;
  if (error || !data) return <p className="text-red-600">Unable to load object.</p>;

  const obj = data.object;
  const header = data.header;
  const threadSummary = data.thread_summary;
  const nextDirty = nextAction !== (obj.next_action || "");
  const dueDirty = dueDate !== toDateInput(obj.due_at);
  const valueBaseline =
    obj.estimated_value != null && obj.estimated_value !== ""
      ? String(obj.estimated_value)
      : "";
  const valueDirty = quotedValue.trim() !== valueBaseline;

  return (
    <div className="space-y-6">
      <div>
        <Link
          href={back.href}
          className="inline-flex items-center gap-1.5 text-sm text-slate-600 hover:text-slate-900"
        >
          <span aria-hidden="true">←</span>
          {back.label}
        </Link>
        <div className="mt-2 text-sm text-slate-500">
          {obj.code} ·{" "}
          {obj.classification_category
            ? categoryLabel(obj.classification_category)
            : categoryLabel(obj.object_type)}
          {obj.object_type &&
            obj.object_type !== "information" &&
            obj.classification_category && (
              <span className="text-slate-400"> · {obj.object_type.replaceAll("_", " ")}</span>
            )}
          {(obj.mailboxes || []).length > 0 && ` · inbox: ${(obj.mailboxes || []).join(", ")}`}
        </div>
        <h1 className="text-2xl font-semibold">{obj.title}</h1>
        {manager ? (
          <EditableCompanyBadge
            value={obj.party_company || obj.entity_name || ""}
            disabled={patch.isPending}
            onSave={async (name) => {
              await patch.mutateAsync({ party_company: name || null });
            }}
          />
        ) : (
          (obj.party_company || obj.entity_name) && (
            <p className="mt-1 text-sm text-slate-600">
              {obj.party_company || obj.entity_name}
            </p>
          )
        )}
        <ClassificationStrip obj={obj} />

        <div className="mt-4 grid gap-3 rounded-lg border bg-white p-4 text-sm md:grid-cols-2 lg:grid-cols-4">
          <label className="block">
            <span className="font-medium text-slate-500">Owner</span>
            <select
              className="mt-1 w-full rounded border bg-white px-2 py-1.5"
              value={obj.owner_id || ""}
              disabled={patch.isPending}
              onChange={(e) =>
                patch.mutate({ owner_id: e.target.value || null })
              }
            >
              <option value="">Unowned</option>
              {(assignees.data || []).map((a) => (
                <option key={a.id} value={a.id}>
                  {a.label}
                </option>
              ))}
            </select>
          </label>
          {manager ? (
            <label className="block">
              <span className="font-medium text-slate-500">Status</span>
              <select
                className="mt-1 w-full rounded border bg-white px-2 py-1.5 capitalize"
                value={obj.status}
                disabled={patch.isPending}
                onChange={(e) => patch.mutate({ status: e.target.value })}
              >
                {STATUSES.map((s) => (
                  <option key={s} value={s}>
                    {statusLabel(s)}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <div>
              <div className="font-medium text-slate-500">Status</div>
              <div className="mt-1 capitalize">{statusLabel(obj.status)}</div>
            </div>
          )}
          {manager ? (
            <label className="block">
              <span className="font-medium text-slate-500">Priority</span>
              <select
                className="mt-1 w-full rounded border bg-white px-2 py-1.5 capitalize"
                value={obj.priority}
                disabled={patch.isPending}
                onChange={(e) => patch.mutate({ priority: e.target.value })}
              >
                {PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <div>
              <div className="font-medium text-slate-500">Priority</div>
              <div className="mt-1 capitalize">{obj.priority}</div>
            </div>
          )}
          <label className="block">
            <span className="font-medium text-slate-500">Quoted value (₹)</span>
            <input
              type="text"
              inputMode="decimal"
              className="mt-1 w-full rounded border bg-white px-2 py-1.5 tabular-nums"
              value={quotedValue}
              onChange={(e) => setQuotedValue(e.target.value)}
              placeholder="e.g. 2500000 or 25L"
            />
          </label>
          <label className="block">
            <span className="font-medium text-slate-500">Due date</span>
            {manager ? (
              <input
                type="date"
                className={`mt-1 w-full rounded border bg-white px-2 py-1.5 ${dueInputClass(dueDate)}`}
                value={dueDate}
                onChange={(e) => setDueDate(e.target.value)}
              />
            ) : (
              <div
                className={`mt-1 rounded border bg-slate-50 px-2 py-1.5 ${dueInputClass(toDateInput(obj.due_at))}`}
              >
                {obj.due_at
                  ? new Date(obj.due_at).toLocaleDateString("en-IN", {
                      day: "numeric",
                      month: "short",
                      year: "numeric",
                    })
                  : "—"}
              </div>
            )}
          </label>
          <label className="block md:col-span-2 lg:col-span-3">
            <span className="font-medium text-slate-500">Next step</span>
            <input
              className="mt-1 w-full rounded border bg-white px-2 py-1.5"
              value={nextAction}
              onChange={(e) => setNextAction(e.target.value)}
              placeholder="What needs to happen next…"
            />
          </label>
          <div className="flex flex-col justify-end gap-1">
            <button
              className="w-full rounded bg-slate-900 px-3 py-1.5 text-white disabled:opacity-50"
              disabled={
                patch.isPending ||
                (manager
                  ? !nextDirty && !dueDirty && !valueDirty
                  : !nextDirty && !valueDirty)
              }
              onClick={() => {
                if (manager) {
                  const body: Record<string, unknown> = {
                    next_action: nextAction.trim() || null,
                    due_at: dueDate ? `${dueDate}T00:00:00+00:00` : null,
                  };
                  if (valueDirty && quotedValue.trim()) {
                    body.estimated_value = quotedValue.trim();
                  }
                  patch.mutate(body);
                } else {
                  const body: Record<string, unknown> = {
                    next_action: nextAction.trim() || null,
                  };
                  if (valueDirty && quotedValue.trim()) {
                    body.estimated_value = quotedValue.trim();
                  }
                  patch.mutate(body);
                }
              }}
            >
              {manager ? "Save next / due / value" : "Save next step / value"}
            </button>
            {!manager && (
              <p className="text-xs text-slate-500">
                Change due date via Enrichment (confirm next step + due together).
              </p>
            )}
          </div>
        </div>

        {manager && (
          <div className="mt-2 flex flex-wrap items-center gap-2">
            {(tagCatalog.data || []).map((t) => {
              const on = (obj.tags || []).includes(t.key);
              return (
                <button
                  key={t.id}
                  type="button"
                  className={`rounded-full border px-3 py-1 text-sm ${
                    on ? "bg-sky-100 text-sky-900" : "bg-white"
                  }`}
                  onClick={() => {
                    const current = new Set(obj.tags || []);
                    if (on) current.delete(t.key);
                    else current.add(t.key);
                    apiSend(`/api/objects/${id}/tags`, "PUT", {
                      tag_keys: Array.from(current),
                    }).then(() => {
                      qc.invalidateQueries({ queryKey: ["object", id] });
                      qc.invalidateQueries({ queryKey: ["work"] });
                    });
                  }}
                >
                  {t.label}
                </button>
              );
            })}
            {(obj.object_type === "rfq" ||
              obj.classification_category === "RFQ" ||
              obj.classification_category === "INQUIRY") && (
              <>
                <button
                  className="rounded-full border bg-white px-3 py-1 text-sm hover:bg-slate-50 disabled:opacity-50"
                  disabled={Boolean(data.details?.quotation_sent_at)}
                  onClick={() =>
                    apiSend(`/api/objects/${id}/quotation-sent`, "POST", {}).then(() => {
                      qc.invalidateQueries({ queryKey: ["object", id] });
                      qc.invalidateQueries({ queryKey: ["work"] });
                    })
                  }
                >
                  {data.details?.quotation_sent_at ? "Quotation sent" : "Mark quotation sent"}
                </button>
                {data.details?.quotation_sent_at && (
                  <span className="rounded-md bg-amber-100 px-2 py-1 text-xs font-medium text-amber-900 ring-1 ring-inset ring-amber-600/20">
                    Quote sent{" "}
                    {new Date(data.details.quotation_sent_at).toLocaleDateString()}
                    {obj.status === "waiting_external" ? " · waiting on customer" : ""}
                  </span>
                )}
              </>
            )}
          </div>
        )}
        {manager && (
          <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
            <label className="text-slate-500">Classification</label>
            <select
              className="rounded border bg-white px-2 py-1"
              value={category}
              onChange={(e) => setCategory(e.target.value)}
            >
              <option value="">{categoryLabel(obj.classification_category) || "Set category"}</option>
              {classifyOptions.map((item) => (
                <option key={item} value={item}>
                  {categoryLabel(item)}
                </option>
              ))}
            </select>
            <button
              className="rounded bg-slate-900 px-3 py-1 text-white disabled:opacity-50"
              disabled={!category || classify.isPending}
              onClick={() => classify.mutate()}
              title={
                category === "IGNORE"
                  ? "Permanently remove this object and its email chain from all flows"
                  : undefined
              }
            >
              {category === "IGNORE" ? "Ignore & remove" : "Save classification"}
            </button>
          </div>
        )}
        <div className="mt-3 grid gap-2 rounded-lg border bg-white p-4 text-sm md:grid-cols-3">
          <div>
            <div className="font-medium text-slate-500">What happened</div>
            <div className="whitespace-pre-wrap">{header.what_happened}</div>
          </div>
          <div>
            <div className="font-medium text-slate-500">What is happening</div>
            <div>{header.what_is_happening}</div>
          </div>
          <div>
            <div className="font-medium text-slate-500">What needs to happen next</div>
            <div>{header.what_next}</div>
          </div>
        </div>
      </div>

      <section className="rounded-lg border bg-white p-4">
        <h2 className="font-semibold">AI summary</h2>
        <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-slate-700">
          {obj.ai_summary || "—"}
        </p>
        <StructuredSummary summary={threadSummary} />
      </section>

      <section className="rounded-lg border bg-white p-4">
        <h2 className="font-semibold">Type details</h2>
        <TypeDetails
          details={data.details}
          saving={saveDetails.isPending}
          onSave={async (fields) => {
            await saveDetails.mutateAsync(fields);
          }}
        />
      </section>

      <EmailThreadPanel
        objectId={id}
        focusRawEmailId={focusEmailId}
        onFocusConsumed={() => {
          /* keep highlight until next open-source click */
        }}
      />

      <PeoplePanel people={data.people} />

      <section className="rounded-lg border bg-white p-4">
        <h2 className="font-semibold">Timeline</h2>
        <ul className="mt-4 space-y-5 border-l border-slate-200 ml-1">
          {(data.activities || []).map((a: any) => (
            <TimelineItem
              key={a.id}
              activity={a}
              onOpenSource={(rawId) => {
                setFocusEmailId(rawId);
                document
                  .getElementById("email-thread-panel")
                  ?.scrollIntoView({ behavior: "smooth", block: "start" });
              }}
            />
          ))}
          {(data.activities || []).length === 0 && (
            <li className="pl-4 text-sm text-slate-500">No activity yet.</li>
          )}
        </ul>
      </section>

      <ThreadWork
        objectId={id}
        followUpAt={obj.follow_up_at}
        followUpNote={obj.follow_up_note}
        tasks={data.tasks || []}
        commitments={data.commitments || []}
      />

      <section className="rounded-lg border bg-white p-4">
        <h2 className="font-semibold">Documents</h2>
        <ul className="mt-2 space-y-2 text-sm">
          {(data.documents || []).map((d: any) => (
            <li key={d.id} className="rounded border border-slate-100 px-2 py-1.5">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium text-slate-800">{d.filename}</span>
                {(d.mime_type || "").startsWith("image/") ||
                (d.mime_type || "") === "application/pdf" ||
                String(d.filename || "")
                  .toLowerCase()
                  .endsWith(".pdf") ? (
                  <button
                    type="button"
                    className="text-xs text-blue-700 underline"
                    onClick={() =>
                      apiOpenBlob(`/api/documents/${d.id}/download`).catch((e) =>
                        alert(e.message)
                      )
                    }
                  >
                    Open
                  </button>
                ) : null}
                <button
                  type="button"
                  className="text-xs text-blue-700 underline"
                  onClick={() =>
                    apiDownload(`/api/documents/${d.id}/download`, d.filename).catch((e) =>
                      alert(e.message)
                    )
                  }
                >
                  Download
                </button>
              </div>
              {d.extracted_text && (
                <pre className="mt-1 max-h-24 overflow-auto whitespace-pre-wrap break-words rounded bg-slate-50 p-2 font-sans text-xs text-slate-500">
                  {d.extracted_text}
                </pre>
              )}
            </li>
          ))}
          {(data.documents || []).length === 0 && <li className="text-slate-500">None</li>}
        </ul>
      </section>

      <section ref={enrichRef} className="rounded-lg border bg-white p-4 space-y-3">
        <h2 className="font-semibold">Enrichment</h2>
        <p className="text-sm text-slate-600">
          Log a note or call. AI proposes field updates and tasks; nothing load-bearing is
          applied until you confirm.
        </p>
        <div className="flex flex-wrap gap-3 text-sm">
          {(
            [
              ["verbal_conversation", "Conversation"],
              ["phone_call", "Phone call"],
              ["note", "Note"],
            ] as const
          ).map(([value, label]) => (
            <label key={value} className="inline-flex items-center gap-1.5">
              <input
                type="radio"
                name="enrich-kind"
                checked={enrichKind === value}
                onChange={() => setEnrichKind(value)}
              />
              {label}
            </label>
          ))}
        </div>
        <textarea
          className="w-full rounded border p-2 text-sm"
          rows={4}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="Spoke to Mr Rao today… next_action: Send revised quote. due: 2026-10-10"
        />
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
            disabled={!note.trim() || proposeEnrich.isPending || !!proposal}
            onClick={() => proposeEnrich.mutate()}
          >
            {proposeEnrich.isPending ? "Parsing…" : "Parse & propose"}
          </button>
          {proposal && (
            <button
              type="button"
              className="rounded border px-3 py-1.5 text-sm"
              onClick={() => setProposal(null)}
            >
              Discard proposal
            </button>
          )}
        </div>
        {proposeEnrich.isError && (
          <p className="text-sm text-red-600">{(proposeEnrich.error as Error).message}</p>
        )}

        {proposal && (
          <div className="space-y-3 rounded border border-amber-200 bg-amber-50/50 p-3 text-sm">
            <div>
              <div className="font-medium text-slate-700">Proposed summary</div>
              <p className="mt-1 text-slate-800">{proposal.summary || "—"}</p>
              <p className="mt-1 text-xs text-slate-500">
                Original text is saved on the activity. Confirm to apply updates below.
                {!manager &&
                  " Members may confirm next_action and due (together); owner/status/priority are skipped."}
              </p>
            </div>
            <label className="flex items-start gap-2">
              <input
                type="checkbox"
                className="mt-1"
                checked={applyFields}
                onChange={(e) => setApplyFields(e.target.checked)}
              />
              <span>
                <span className="font-medium">Field updates</span>
                {(() => {
                  const MEMBER_OK = new Set([
                    "next_action",
                    "due_at",
                    "deadline",
                    "title",
                    "description",
                    "technical_requirements",
                    "quotation_deadline",
                    "estimated_value",
                    "follow_up_at",
                    "follow_up_date",
                    "follow_up",
                    "follow_up_note",
                  ]);
                  const updates = (proposal.field_updates || []).filter(
                    (fu) => manager || MEMBER_OK.has(fu.field)
                  );
                  if (updates.length === 0) {
                    return <span className="block text-slate-500">None proposed</span>;
                  }
                  return (
                    <ul className="mt-1 list-disc pl-5">
                      {updates.map((fu, idx) => (
                        <li key={`${fu.field}-${idx}`}>
                          <code>{fu.field}</code> → {JSON.stringify(fu.value)}
                          {fu.confidence != null
                            ? ` (${Math.round(fu.confidence * 100)}%)`
                            : ""}
                        </li>
                      ))}
                    </ul>
                  );
                })()}
              </span>
            </label>
            <label className="flex items-start gap-2">
              <input
                type="checkbox"
                className="mt-1"
                checked={applyTasks}
                onChange={(e) => setApplyTasks(e.target.checked)}
              />
              <span className="w-full">
                <span className="font-medium">Suggested tasks</span>
                {(proposal.suggested_tasks || []).length === 0 ? (
                  <span className="block text-slate-500">None proposed</span>
                ) : (
                  <ul className="mt-1 space-y-2">
                    {proposal.suggested_tasks.map((t, idx) => (
                      <li
                        key={`${t.title}-${idx}`}
                        className="flex flex-col gap-1 rounded border border-amber-100 bg-white/70 p-2 sm:flex-row sm:items-center sm:justify-between"
                      >
                        <span>
                          {t.title}
                          {t.due ? ` (due ${String(t.due).slice(0, 10)})` : ""}
                        </span>
                        <select
                          className="rounded border bg-white px-2 py-1 text-xs"
                          value={taskAssignees[t.title] || ""}
                          disabled={!applyTasks}
                          onChange={(e) =>
                            setTaskAssignees((prev) => ({
                              ...prev,
                              [t.title]: e.target.value,
                            }))
                          }
                        >
                          <option value="">Owner (default: me)</option>
                          {(assignees.data || []).map((a) => (
                            <option key={a.id} value={a.id}>
                              {a.label || a.email}
                            </option>
                          ))}
                        </select>
                      </li>
                    ))}
                  </ul>
                )}
              </span>
            </label>
            <label className="flex items-start gap-2">
              <input
                type="checkbox"
                className="mt-1"
                checked={applyCommitments}
                onChange={(e) => setApplyCommitments(e.target.checked)}
              />
              <span>
                <span className="font-medium">Commitments</span>
                {(proposal.commitments || []).length === 0 ? (
                  <span className="block text-slate-500">None proposed</span>
                ) : (
                  <ul className="mt-1 list-disc pl-5">
                    {proposal.commitments.map((c, idx) => (
                      <li key={`${c.party}-${idx}`}>
                        {c.party}: {c.text}
                        {c.due ? ` (by ${String(c.due).slice(0, 10)})` : ""}
                      </li>
                    ))}
                  </ul>
                )}
              </span>
            </label>
            {(() => {
              const fuAt = (proposal.field_updates || []).find((fu) =>
                ["follow_up_at", "follow_up_date", "follow_up"].includes(fu.field)
              );
              const fuNote = (proposal.field_updates || []).find(
                (fu) => fu.field === "follow_up_note"
              );
              const fuTask = (proposal.suggested_tasks || []).find((t) => {
                const title = (t.title || "").toLowerCase();
                return (
                  Boolean(t.due) &&
                  (title.includes("follow up") ||
                    title.includes("follow-up") ||
                    title.includes("followup"))
                );
              });
              const when = fuAt?.value ?? fuTask?.due;
              if (!when) return null;
              return (
                <p className="rounded border border-sky-200 bg-sky-50 px-2 py-1.5 text-xs text-sky-900">
                  Confirm will also schedule a dated follow-up for{" "}
                  <strong>{String(when).slice(0, 10)}</strong>
                  {fuNote?.value ? ` — ${String(fuNote.value)}` : ""}.
                </p>
              );
            })()}
            <button
              type="button"
              className="rounded bg-emerald-800 px-3 py-1.5 text-sm text-white disabled:opacity-50"
              disabled={confirmEnrich.isPending}
              onClick={() => confirmEnrich.mutate()}
            >
              {confirmEnrich.isPending ? "Applying…" : "Confirm & apply"}
            </button>
            {confirmEnrich.isError && (
              <p className="text-sm text-red-600">{(confirmEnrich.error as Error).message}</p>
            )}
          </div>
        )}

        <div className="border-t pt-3">
          <h3 className="font-medium">Upload document</h3>
          <input
            type="file"
            className="mt-2 block w-full text-sm"
            disabled={uploadDoc.isPending}
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) uploadDoc.mutate(file);
              e.target.value = "";
            }}
          />
          {uploadDoc.isPending && <p className="mt-1 text-xs text-slate-500">Uploading…</p>}
          {uploadError && <p className="mt-1 text-xs text-red-600">{uploadError}</p>}
        </div>
      </section>
    </div>
  );
}
