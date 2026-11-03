"use client";

import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Suspense, useState } from "react";
import { apiGet, apiSend } from "@/lib/api";
import { CLASSIFICATION_CATEGORIES, categoryLabel } from "@/lib/categories";
import { EmailMessageCard, type EmailMessage } from "@/components/EmailThreadPanel";
import { backNavFromSearch } from "@/lib/nav";

type Assignee = {
  id: string;
  label: string;
};

type Org = {
  id: string;
  legal_name: string;
  email_domains?: string[];
};

type TriageDetail = EmailMessage & {
  triage_state: string;
  processing_state: string;
  object_code?: string;
  object_id?: string;
  classification_category?: string;
  ai_confidence?: number;
  ai_summary?: string;
  business_intent?: string;
  action_required?: boolean;
  urgency?: string;
  entity_name?: string;
  organization_id?: string;
};

export default function TriageDetailPage() {
  return (
    <Suspense fallback={<p>Loading email…</p>}>
      <TriageDetailInner />
    </Suspense>
  );
}

function TriageDetailInner() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const search = useSearchParams();
  const back = backNavFromSearch(search, { focusId: id });
  const qc = useQueryClient();
  const [category, setCategory] = useState("");
  const [ownerId, setOwnerId] = useState("");
  const [organizationId, setOrganizationId] = useState("");
  const [createOrgName, setCreateOrgName] = useState("");

  const { data, isLoading, error } = useQuery({
    queryKey: ["triage-detail", id],
    queryFn: () => apiGet<TriageDetail>(`/api/triage/${id}`),
  });
  const assignees = useQuery({
    queryKey: ["assignees"],
    queryFn: () => apiGet<Assignee[]>("/api/admin/assignees"),
  });
  const orgs = useQuery({
    queryKey: ["orgs"],
    queryFn: () => apiGet<Org[]>("/api/admin/organizations"),
  });

  const classify = useMutation({
    mutationFn: () =>
      apiSend<{ status?: string }>(`/api/triage/${id}/classify`, "POST", {
        classification_category: category,
      }),
    onSuccess: (result) => {
      qc.invalidateQueries({ queryKey: ["triage"] });
      qc.invalidateQueries({ queryKey: ["triage-summary"] });
      qc.invalidateQueries({ queryKey: ["triage-detail", id] });
      qc.invalidateQueries({ queryKey: ["work"] });
      setCategory("");
      if (result?.status === "ignored") {
        router.push(back.href);
      }
    },
  });

  const decide = useMutation({
    mutationFn: (action: string) =>
      apiSend(`/api/triage/${id}/decide`, "POST", {
        action,
        owner_id: ownerId || null,
        organization_id: organizationId || null,
        create_organization_name:
          !organizationId && createOrgName.trim() ? createOrgName.trim() : null,
      }),
    onSuccess: (_, action) => {
      qc.invalidateQueries({ queryKey: ["triage"] });
      qc.invalidateQueries({ queryKey: ["triage-summary"] });
      qc.invalidateQueries({ queryKey: ["work"] });
      qc.invalidateQueries({ queryKey: ["orgs"] });
      if (action === "reject" || action === "accept") {
        router.push(back.href);
      }
    },
  });

  if (isLoading) return <p>Loading email…</p>;
  if (error || !data) return <p className="text-red-600">Unable to load email.</p>;

  const message: EmailMessage = {
    raw_email_id: data.raw_email_id,
    subject: data.subject,
    from_email: data.from_email,
    to_emails: data.to_emails,
    cc_emails: data.cc_emails,
    received_at: data.received_at,
    body_text: data.body_text,
    body_html: data.body_html,
    mailboxes: data.mailboxes,
    attachments: data.attachments,
  };

  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <Link
        href={back.href}
        className="inline-flex items-center gap-1.5 text-sm text-slate-600 hover:text-slate-900"
      >
        <span aria-hidden="true">←</span>
        {back.label}
      </Link>

      {data.ai_summary && (
        <p className="rounded-md border bg-slate-50 px-3 py-2 text-sm text-slate-700">
          {data.ai_summary}
          {data.object_code && (
            <span className="ml-2 text-slate-500">· {data.object_code}</span>
          )}
          {data.classification_category && (
            <span className="ml-2 text-slate-500">
              · {categoryLabel(data.classification_category)}
            </span>
          )}
        </p>
      )}

      <EmailMessageCard message={message} defaultOpen fetchLive />

      <div className="rounded-lg border bg-white p-4 shadow-sm">
        <h2 className="font-semibold">Classify</h2>
        <p className="mt-1 text-sm text-slate-600">
          Read the message above, then set the category. Accept moves it into Work List.
          Dubious parks uncertain mail for review. Ignore permanently removes this email
          and its chain from Triage and Work (manual only).
        </p>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <select
            className="rounded border bg-white px-2 py-1.5 text-sm"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
          >
            <option value="">Classify as…</option>
            {CLASSIFICATION_CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {categoryLabel(c)}
              </option>
            ))}
          </select>
          <button
            className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
            disabled={!category || classify.isPending}
            onClick={() => classify.mutate()}
          >
            Save classification
          </button>
          {data.classification_category && (
            <span className="text-sm text-slate-500">
              Current: {categoryLabel(data.classification_category)}
            </span>
          )}
        </div>

        <div className="mt-4 space-y-3 border-t pt-4">
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
              Organization
            </p>
            <p className="mt-0.5 text-xs text-slate-500">
              Match an existing org or create one. On Accept, the sender domain is written
              back so future mail matches automatically.
            </p>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <select
                className="rounded border bg-white px-2 py-1.5 text-sm"
                value={organizationId}
                onChange={(e) => {
                  setOrganizationId(e.target.value);
                  if (e.target.value) setCreateOrgName("");
                }}
              >
                <option value="">Match existing…</option>
                {(orgs.data || []).map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.legal_name}
                    {(o.email_domains || []).length
                      ? ` (${(o.email_domains || []).join(", ")})`
                      : ""}
                  </option>
                ))}
              </select>
              <span className="text-xs text-slate-400">or</span>
              <input
                className="rounded border px-2 py-1.5 text-sm"
                placeholder="Create new org name"
                value={createOrgName}
                disabled={Boolean(organizationId)}
                onChange={(e) => setCreateOrgName(e.target.value)}
              />
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              className="rounded border bg-white px-2 py-1.5 text-sm"
              value={ownerId}
              onChange={(e) => setOwnerId(e.target.value)}
            >
              <option value="">Owner (optional)</option>
              {(assignees.data || []).map((a) => (
                <option key={a.id} value={a.id}>
                  {a.label}
                </option>
              ))}
            </select>
            <button
              className="rounded bg-emerald-600 px-3 py-1.5 text-sm text-white disabled:opacity-50"
              disabled={!data.object_code || decide.isPending}
              onClick={() => decide.mutate("accept")}
            >
              Accept
            </button>
            <button
              className="rounded border px-3 py-1.5 text-sm disabled:opacity-50"
              disabled={decide.isPending}
              title="Remove this email and its chain from all flows"
              onClick={() => decide.mutate("reject")}
            >
              Ignore
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
