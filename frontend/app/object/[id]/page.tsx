"use client";

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Suspense, useEffect, useState } from "react";
import { apiDownload, apiGet, apiOpenBlob, apiSend } from "@/lib/api";
import { CLASSIFICATION_CATEGORIES, categoryLabel } from "@/lib/categories";
import { TypeDetails } from "@/components/TypeDetails";
import { EditableCompanyBadge } from "@/components/EditableCompanyBadge";
import { EmailThreadPanel } from "@/components/EmailThreadPanel";
import { backNavFromSearch } from "@/lib/nav";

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

function TimelineItem({ activity: a }: { activity: any }) {
  const [showRecipients, setShowRecipients] = useState(false);
  const changes = a.changes;
  const to = Array.isArray(a.to_emails) ? a.to_emails : [];
  const cc = Array.isArray(a.cc_emails) ? a.cc_emails : [];
  const bcc = Array.isArray(a.bcc_emails) ? a.bcc_emails : [];
  const hasRecipients = a.from_email || to.length || cc.length || bcc.length;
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

export default function ObjectPage() {
  return (
    <Suspense fallback={<p>Loading…</p>}>
      <ObjectPageInner />
    </Suspense>
  );
}

function ObjectPageInner() {
  const { id } = useParams<{ id: string }>();
  const search = useSearchParams();
  const back = backNavFromSearch(search);
  const qc = useQueryClient();
  const [note, setNote] = useState("");
  const [category, setCategory] = useState("");
  const [nextAction, setNextAction] = useState("");
  const [dueDate, setDueDate] = useState("");

  const { data, isLoading, error } = useQuery({
    queryKey: ["object", id],
    queryFn: () => apiGet<any>(`/api/objects/${id}`),
  });
  const assignees = useQuery({
    queryKey: ["assignees"],
    queryFn: () => apiGet<Assignee[]>("/api/admin/assignees"),
  });

  useEffect(() => {
    if (!data?.object) return;
    setNextAction(data.object.next_action || "");
    setDueDate(toDateInput(data.object.due_at));
  }, [data?.object]);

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

  const enrich = useMutation({
    mutationFn: async () => {
      const proposal = await apiSend<any>(`/api/objects/${id}/enrich`, "POST", {
        text: note,
        kind: "verbal_conversation",
      });
      if (proposal.activity_id) {
        await apiSend(`/api/objects/${id}/enrich/confirm`, "POST", {
          activity_id: proposal.activity_id,
          apply_field_updates: true,
          apply_tasks: true,
        });
      }
      return proposal;
    },
    onSuccess: () => {
      setNote("");
      qc.invalidateQueries({ queryKey: ["object", id] });
    },
  });
  const classify = useMutation({
    mutationFn: () =>
      apiSend(`/api/objects/${id}/classify`, "POST", { classification_category: category }),
    onSuccess: () => {
      setCategory("");
      qc.invalidateQueries({ queryKey: ["object", id] });
      qc.invalidateQueries({ queryKey: ["work"] });
      qc.invalidateQueries({ queryKey: ["triage"] });
      qc.invalidateQueries({ queryKey: ["triage-summary"] });
    },
  });

  if (isLoading) return <p>Loading…</p>;
  if (error || !data) return <p className="text-red-600">Unable to load object.</p>;

  const obj = data.object;
  const header = data.header;
  const threadSummary = data.thread_summary;
  const nextDirty =
    nextAction !== (obj.next_action || "") ||
    dueDate !== toDateInput(obj.due_at);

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
          {obj.code} · {categoryLabel(obj.classification_category || obj.object_type)}
          {(obj.mailboxes || []).length > 0 && ` · inbox: ${(obj.mailboxes || []).join(", ")}`}
        </div>
        <h1 className="text-2xl font-semibold">{obj.title}</h1>
        <EditableCompanyBadge
          value={obj.party_company || obj.entity_name || ""}
          disabled={patch.isPending}
          onSave={async (name) => {
            await patch.mutateAsync({ party_company: name || null });
          }}
        />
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
          <label className="block">
            <span className="font-medium text-slate-500">Due date</span>
            <input
              type="date"
              className="mt-1 w-full rounded border bg-white px-2 py-1.5"
              value={dueDate}
              onChange={(e) => setDueDate(e.target.value)}
            />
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
          <div className="flex items-end">
            <button
              className="w-full rounded bg-slate-900 px-3 py-1.5 text-white disabled:opacity-50"
              disabled={!nextDirty || patch.isPending}
              onClick={() =>
                patch.mutate({
                  next_action: nextAction.trim() || null,
                  due_at: dueDate ? `${dueDate}T00:00:00+00:00` : null,
                })
              }
            >
              Save next / due
            </button>
          </div>
        </div>

        <div className="mt-2 flex flex-wrap items-center gap-2">
          <button
            className={`rounded-full border px-3 py-1 text-sm ${
              obj.is_follow_up ? "bg-sky-100 text-sky-900" : "bg-white"
            }`}
            onClick={() =>
              apiSend(`/api/objects/${id}/follow-up`, "POST", { enabled: !obj.is_follow_up }).then(() =>
                qc.invalidateQueries({ queryKey: ["object", id] })
              )
            }
          >
            {obj.is_follow_up ? "Follow-up" : "Mark follow-up"}
          </button>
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
        <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
          <label className="text-slate-500">Classification</label>
          <select
            className="rounded border bg-white px-2 py-1"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
          >
            <option value="">{categoryLabel(obj.classification_category) || "Set category"}</option>
            {CLASSIFICATION_CATEGORIES.map((item) => (
              <option key={item} value={item}>
                {categoryLabel(item)}
              </option>
            ))}
          </select>
          <button
            className="rounded bg-slate-900 px-3 py-1 text-white disabled:opacity-50"
            disabled={!category || classify.isPending}
            onClick={() => classify.mutate()}
          >
            Save classification
          </button>
        </div>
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

      <EmailThreadPanel objectId={id} />

      <section className="rounded-lg border bg-white p-4">
        <h2 className="font-semibold">Timeline</h2>
        <ul className="mt-4 space-y-5 border-l border-slate-200 ml-1">
          {(data.activities || []).map((a: any) => (
            <TimelineItem key={a.id} activity={a} />
          ))}
          {(data.activities || []).length === 0 && (
            <li className="pl-4 text-sm text-slate-500">No activity yet.</li>
          )}
        </ul>
      </section>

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

      <section className="rounded-lg border bg-white p-4 space-y-2">
        <h2 className="font-semibold">Add conversation / note</h2>
        <textarea
          className="w-full rounded border p-2 text-sm"
          rows={4}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="Spoke to Mr Rao today…"
        />
        <button
          className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
          disabled={!note.trim() || enrich.isPending}
          onClick={() => enrich.mutate()}
        >
          Log & apply (with confirm)
        </button>
      </section>
    </div>
  );
}
