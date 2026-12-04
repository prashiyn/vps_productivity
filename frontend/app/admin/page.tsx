"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { apiDownload, apiGet, apiSend, apiUpload } from "@/lib/api";
import { CLASSIFICATION_CATEGORIES, categoryLabel } from "@/lib/categories";

type OperatorLabel = {
  id: string;
  kind: "category" | "tag";
  key: string;
  label: string;
  is_active: boolean;
  sort_order: number;
  config: { object_type?: string; ignore?: boolean };
};

type Assignee = {
  id: string;
  name: string;
  email: string;
  source: string;
  is_active: boolean;
  show_in_picker: boolean;
  label: string;
  local_part: string;
  login_user_id?: string | null;
  login_role?: string | null;
  has_login?: boolean;
};

type Organization = {
  id: string;
  legal_name: string;
  org_type: string;
  aliases: string[];
  email_domains: string[];
  industry?: string | null;
  location?: string | null;
};

type Contact = {
  id: string;
  full_name: string;
  organization_id?: string | null;
  email_addresses: string[];
  phone_numbers: string[];
  role?: string | null;
};

type AppUser = {
  id: string;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
  has_password?: boolean;
};

type Team = {
  id: string;
  name: string;
  lead_user_id?: string | null;
  member_ids: string[];
};

type RoutingRule = {
  id: string;
  name: string;
  match_type?: string | null;
  match_keywords: string[];
  match_domain?: string | null;
  set_owner_id?: string | null;
  set_owner_label?: string | null;
  set_team_id?: string | null;
  set_priority?: string | null;
  is_active: boolean;
};

type IngestConfig = {
  mailboxes: string[];
  poll_interval_seconds: number;
  bootstrap_query: string;
  credentials_path: string;
  pre_ai_deny_domains: string[];
  pre_ai_deny_senders: string[];
  pre_ai_deny_labels: string[];
  ai_confidence_auto?: number;
  ai_confidence_suggest?: number;
  acceptance_window_days?: number;
  acceptance_capture_target?: number;
  acceptance_classification_target?: number;
};

type AtRiskConfig = {
  inactivity_days: number;
  waiting_external_days: number;
  rfq_missing_info_near_days: number;
  enabled: boolean;
};

type ValuePriorityConfig = {
  high_above_inr: number;
  low_below_inr: number;
  auto_apply_priority: boolean;
  enabled: boolean;
};

type IngestHealth = {
  pulled: number;
  pending: number;
  classified: number;
  linked: number;
  auto_created: number;
  review: number;
  error: number;
  ignored: number;
  window_days?: number;
  window?: {
    pulled: number;
    pending: number;
    classified: number;
    linked: number;
    auto_created: number;
    review: number;
    error: number;
    ignored: number;
    capture_rate?: number;
    capture_passed?: boolean;
  };
  thresholds?: Record<string, number | boolean>;
  checked_at?: string;
};

type AcceptanceCriterion = {
  id: number;
  name: string;
  description: string;
  passed: boolean | null;
  actual: number | null;
  target: number | null;
  detail: Record<string, unknown>;
};

type AcceptanceReport = {
  checked_at: string;
  window_days: number;
  thresholds: Record<string, number | boolean>;
  backfilled_next_actions: number;
  criteria: AcceptanceCriterion[];
  passed_count: number;
  failed_count: number;
  undecided_count: number;
  all_passed: boolean;
};

type ObjectTypeOption = { value: string; label: string };

const PRIORITIES = ["low", "medium", "high", "critical"] as const;
const ORG_TYPES = ["customer", "supplier", "both", "other"] as const;
const ROLES = ["admin", "manager", "member"] as const;

function csv(values: string[] | undefined | null): string {
  return (values || []).join(", ");
}

function parseCsv(raw: string): string[] {
  return raw
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

function LabelKindSection({ kind }: { kind: "category" | "tag" }) {
  const qc = useQueryClient();
  const title = kind === "category" ? "Manual categories" : "Manual tags";
  const hint =
    kind === "category"
      ? "Extra classify options for Triage / Work (e.g. Ignore, Dubious). AI taxonomy stays built-in."
      : "Tags such as Follow-up, Strategic, Prospect. Assign on the object page; shown as chips on Work List.";
  const [key, setKey] = useState("");
  const [label, setLabel] = useState("");
  const [ignore, setIgnore] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editKey, setEditKey] = useState("");
  const [editLabel, setEditLabel] = useState("");
  const [editIgnore, setEditIgnore] = useState(false);
  const [editActive, setEditActive] = useState(true);

  const labels = useQuery({
    queryKey: ["admin-labels", kind],
    queryFn: () =>
      apiGet<OperatorLabel[]>(`/api/admin/labels?kind=${kind}&include_inactive=true`),
  });

  const create = useMutation({
    mutationFn: () =>
      apiSend("/api/admin/labels", "POST", {
        kind,
        key: key.trim(),
        label: label.trim() || key.trim(),
        is_active: true,
        sort_order: 100,
        config: kind === "category" ? { object_type: "information", ignore } : {},
      }),
    onSuccess: () => {
      setKey("");
      setLabel("");
      setIgnore(false);
      qc.invalidateQueries({ queryKey: ["admin-labels"] });
      qc.invalidateQueries({ queryKey: ["triage-summary"] });
    },
  });
  const update = useMutation({
    mutationFn: (id: string) =>
      apiSend(`/api/admin/labels/${id}`, "PATCH", {
        key: editKey.trim(),
        label: editLabel.trim() || editKey.trim(),
        is_active: editActive,
        config: kind === "category" ? { object_type: "information", ignore: editIgnore } : {},
      }),
    onSuccess: () => {
      setEditingId(null);
      qc.invalidateQueries({ queryKey: ["admin-labels"] });
      qc.invalidateQueries({ queryKey: ["triage-summary"] });
      qc.invalidateQueries({ queryKey: ["work"] });
    },
  });
  const toggle = useMutation({
    mutationFn: ({ id, is_active }: { id: string; is_active: boolean }) =>
      apiSend(`/api/admin/labels/${id}`, "PATCH", { is_active }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin-labels"] });
      qc.invalidateQueries({ queryKey: ["triage-summary"] });
    },
  });

  function startEdit(row: OperatorLabel) {
    setEditingId(row.id);
    setEditKey(row.key);
    setEditLabel(row.label);
    setEditIgnore(Boolean(row.config?.ignore));
    setEditActive(row.is_active);
  }

  return (
    <section className="rounded-lg border bg-white p-4">
      <h2 className="font-semibold">{title}</h2>
      <p className="mt-1 text-sm text-slate-600">{hint}</p>
      <form
        className="mt-3 flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (key.trim()) create.mutate();
        }}
      >
        <label className="text-sm">
          Key
          <input
            className="mt-1 block rounded border px-2 py-1 font-mono text-xs"
            value={key}
            onChange={(e) => setKey(e.target.value)}
            placeholder={kind === "tag" ? "strategic" : "HOLD"}
          />
        </label>
        <label className="text-sm">
          Label
          <input
            className="mt-1 block rounded border px-2 py-1"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            placeholder="Display name"
          />
        </label>
        {kind === "category" && (
          <label className="flex items-center gap-1.5 pb-1.5 text-sm">
            <input type="checkbox" checked={ignore} onChange={(e) => setIgnore(e.target.checked)} />
            Ignore (remove from flows)
          </label>
        )}
        <button
          type="submit"
          className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
          disabled={!key.trim() || create.isPending}
        >
          Add
        </button>
      </form>
      {(create.isError || update.isError) && (
        <p className="mt-2 text-sm text-red-600">Could not save label.</p>
      )}
      <ul className="mt-4 divide-y text-sm">
        {(labels.data || []).map((row) => (
          <li key={row.id} className="py-2">
            {editingId === row.id ? (
              <div className="flex flex-wrap items-end gap-2">
                <label className="text-sm">
                  Key
                  <input
                    className="mt-1 block rounded border px-2 py-1 font-mono text-xs"
                    value={editKey}
                    onChange={(e) => setEditKey(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Label
                  <input
                    className="mt-1 block rounded border px-2 py-1"
                    value={editLabel}
                    onChange={(e) => setEditLabel(e.target.value)}
                  />
                </label>
                {kind === "category" && (
                  <label className="flex items-center gap-1.5 pb-1.5 text-sm">
                    <input
                      type="checkbox"
                      checked={editIgnore}
                      onChange={(e) => setEditIgnore(e.target.checked)}
                    />
                    Ignore
                  </label>
                )}
                <label className="flex items-center gap-1.5 pb-1.5 text-sm">
                  <input
                    type="checkbox"
                    checked={editActive}
                    onChange={(e) => setEditActive(e.target.checked)}
                  />
                  Active
                </label>
                <button
                  type="button"
                  className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white"
                  disabled={!editKey.trim() || update.isPending}
                  onClick={() => update.mutate(row.id)}
                >
                  Save
                </button>
                <button
                  type="button"
                  className="rounded border px-3 py-1.5 text-sm"
                  onClick={() => setEditingId(null)}
                >
                  Cancel
                </button>
              </div>
            ) : (
              <div className="flex items-center justify-between gap-3">
                <div>
                  <span className="font-medium">{row.label}</span>{" "}
                  <span className="font-mono text-xs text-slate-500">{row.key}</span>
                  {kind === "category" && row.config?.ignore && (
                    <span className="ml-2 rounded bg-slate-100 px-1.5 text-xs">ignore</span>
                  )}
                  {!row.is_active && (
                    <span className="ml-2 rounded bg-amber-100 px-1.5 text-xs text-amber-800">
                      inactive
                    </span>
                  )}
                </div>
                <div className="flex shrink-0 gap-3">
                  <button
                    type="button"
                    className="text-xs text-blue-700 underline"
                    onClick={() => startEdit(row)}
                  >
                    Edit
                  </button>
                  <button
                    type="button"
                    className="text-xs text-blue-700 underline"
                    onClick={() => toggle.mutate({ id: row.id, is_active: !row.is_active })}
                  >
                    {row.is_active ? "Deactivate" : "Activate"}
                  </button>
                </div>
              </div>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

function OrganizationsSection() {
  const qc = useQueryClient();
  const [legalName, setLegalName] = useState("");
  const [orgType, setOrgType] = useState("customer");
  const [domains, setDomains] = useState("");
  const [aliases, setAliases] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [mergeKeep, setMergeKeep] = useState("");
  const [mergeDrop, setMergeDrop] = useState("");
  const [error, setError] = useState<string | null>(null);

  const orgs = useQuery({
    queryKey: ["orgs"],
    queryFn: () => apiGet<Organization[]>("/api/admin/organizations"),
  });

  const save = useMutation({
    mutationFn: async () => {
      const body = {
        legal_name: legalName.trim(),
        org_type: orgType,
        email_domains: parseCsv(domains),
        aliases: parseCsv(aliases),
      };
      if (editingId) {
        return apiSend(`/api/admin/organizations/${editingId}`, "PATCH", body);
      }
      return apiSend("/api/admin/organizations", "POST", body);
    },
    onSuccess: () => {
      setLegalName("");
      setDomains("");
      setAliases("");
      setOrgType("customer");
      setEditingId(null);
      setError(null);
      qc.invalidateQueries({ queryKey: ["orgs"] });
    },
    onError: (e: Error) => setError(e.message),
  });

  const merge = useMutation({
    mutationFn: () =>
      apiSend(`/api/admin/organizations/${mergeKeep}/merge/${mergeDrop}`, "POST", {}),
    onSuccess: () => {
      setMergeKeep("");
      setMergeDrop("");
      setError(null);
      qc.invalidateQueries({ queryKey: ["orgs"] });
      qc.invalidateQueries({ queryKey: ["contacts"] });
      qc.invalidateQueries({ queryKey: ["work"] });
    },
    onError: (e: Error) => setError(e.message),
  });

  function startEdit(o: Organization) {
    setEditingId(o.id);
    setLegalName(o.legal_name);
    setOrgType(o.org_type || "customer");
    setDomains(csv(o.email_domains));
    setAliases(csv(o.aliases));
  }

  return (
    <section className="rounded-lg border bg-white p-4">
      <h2 className="font-semibold">Organizations</h2>
      <p className="mt-1 text-sm text-slate-600">
        Domains and aliases drive entity matching. Merge duplicates to union domains/aliases and
        re-point objects/contacts.
      </p>
      <form
        className="mt-3 flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (legalName.trim()) save.mutate();
        }}
      >
        <label className="text-sm">
          Legal name
          <input
            className="mt-1 block rounded border px-2 py-1"
            value={legalName}
            onChange={(e) => setLegalName(e.target.value)}
          />
        </label>
        <label className="text-sm">
          Type
          <select
            className="mt-1 block rounded border bg-white px-2 py-1"
            value={orgType}
            onChange={(e) => setOrgType(e.target.value)}
          >
            {ORG_TYPES.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          Domains (comma-separated)
          <input
            className="mt-1 block min-w-[14rem] rounded border px-2 py-1"
            value={domains}
            onChange={(e) => setDomains(e.target.value)}
            placeholder="acme.com, acme.co.in"
          />
        </label>
        <label className="text-sm">
          Aliases
          <input
            className="mt-1 block min-w-[10rem] rounded border px-2 py-1"
            value={aliases}
            onChange={(e) => setAliases(e.target.value)}
          />
        </label>
        <button
          type="submit"
          className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
          disabled={!legalName.trim() || save.isPending}
        >
          {editingId ? "Save" : "Add"}
        </button>
        {editingId && (
          <button
            type="button"
            className="rounded border px-3 py-1.5 text-sm"
            onClick={() => {
              setEditingId(null);
              setLegalName("");
              setDomains("");
              setAliases("");
            }}
          >
            Cancel
          </button>
        )}
      </form>
      {error && <p className="mt-2 text-sm text-red-600">{error}</p>}
      <ul className="mt-4 max-h-64 divide-y overflow-y-auto text-sm">
        {(orgs.data || []).map((o) => (
          <li key={o.id} className="flex items-start justify-between gap-3 py-2">
            <div>
              <span className="font-medium">{o.legal_name}</span>{" "}
              <span className="text-xs text-slate-500">{o.org_type}</span>
              <div className="text-xs text-slate-600">
                domains: {csv(o.email_domains) || "—"}
                {(o.aliases || []).length > 0 && <> · aliases: {csv(o.aliases)}</>}
              </div>
            </div>
            <button
              type="button"
              className="shrink-0 text-xs text-blue-700 underline"
              onClick={() => startEdit(o)}
            >
              Edit
            </button>
          </li>
        ))}
      </ul>
      <div className="mt-4 border-t pt-3">
        <h3 className="text-sm font-medium">Merge duplicates</h3>
        <div className="mt-2 flex flex-wrap items-end gap-2">
          <label className="text-sm">
            Keep
            <select
              className="mt-1 block rounded border bg-white px-2 py-1"
              value={mergeKeep}
              onChange={(e) => setMergeKeep(e.target.value)}
            >
              <option value="">Select…</option>
              {(orgs.data || []).map((o) => (
                <option key={o.id} value={o.id}>
                  {o.legal_name}
                </option>
              ))}
            </select>
          </label>
          <label className="text-sm">
            Drop (merge into Keep)
            <select
              className="mt-1 block rounded border bg-white px-2 py-1"
              value={mergeDrop}
              onChange={(e) => setMergeDrop(e.target.value)}
            >
              <option value="">Select…</option>
              {(orgs.data || [])
                .filter((o) => o.id !== mergeKeep)
                .map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.legal_name}
                  </option>
                ))}
            </select>
          </label>
          <button
            type="button"
            className="rounded border border-amber-600 bg-amber-50 px-3 py-1.5 text-sm text-amber-900 disabled:opacity-50"
            disabled={!mergeKeep || !mergeDrop || merge.isPending}
            onClick={() => merge.mutate()}
          >
            Merge
          </button>
        </div>
      </div>
    </section>
  );
}

function ContactsSection({ orgs }: { orgs: Organization[] }) {
  const qc = useQueryClient();
  const [fullName, setFullName] = useState("");
  const [emails, setEmails] = useState("");
  const [orgId, setOrgId] = useState("");
  const [role, setRole] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const contacts = useQuery({
    queryKey: ["contacts"],
    queryFn: () => apiGet<Contact[]>("/api/admin/contacts"),
  });

  const save = useMutation({
    mutationFn: async () => {
      const body = {
        full_name: fullName.trim(),
        email_addresses: parseCsv(emails).map((e) => e.toLowerCase()),
        organization_id: orgId || null,
        role: role.trim() || null,
        phone_numbers: [],
      };
      if (editingId) return apiSend(`/api/admin/contacts/${editingId}`, "PATCH", body);
      return apiSend("/api/admin/contacts", "POST", body);
    },
    onSuccess: () => {
      setFullName("");
      setEmails("");
      setOrgId("");
      setRole("");
      setEditingId(null);
      setError(null);
      qc.invalidateQueries({ queryKey: ["contacts"] });
    },
    onError: (e: Error) => setError(e.message),
  });

  const remove = useMutation({
    mutationFn: (id: string) => apiSend(`/api/admin/contacts/${id}`, "DELETE"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["contacts"] }),
  });

  function startEdit(c: Contact) {
    setEditingId(c.id);
    setFullName(c.full_name);
    setEmails(csv(c.email_addresses));
    setOrgId(c.organization_id || "");
    setRole(c.role || "");
  }

  const orgName = (id?: string | null) =>
    orgs.find((o) => o.id === id)?.legal_name || "—";

  return (
    <section className="rounded-lg border bg-white p-4">
      <h2 className="font-semibold">Contacts</h2>
      <form
        className="mt-3 flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (fullName.trim()) save.mutate();
        }}
      >
        <label className="text-sm">
          Name
          <input
            className="mt-1 block rounded border px-2 py-1"
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
          />
        </label>
        <label className="text-sm">
          Emails
          <input
            className="mt-1 block min-w-[14rem] rounded border px-2 py-1"
            value={emails}
            onChange={(e) => setEmails(e.target.value)}
            placeholder="a@x.com, b@x.com"
          />
        </label>
        <label className="text-sm">
          Organization
          <select
            className="mt-1 block rounded border bg-white px-2 py-1"
            value={orgId}
            onChange={(e) => setOrgId(e.target.value)}
          >
            <option value="">None</option>
            {orgs.map((o) => (
              <option key={o.id} value={o.id}>
                {o.legal_name}
              </option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          Role
          <input
            className="mt-1 block rounded border px-2 py-1"
            value={role}
            onChange={(e) => setRole(e.target.value)}
          />
        </label>
        <button
          type="submit"
          className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
          disabled={!fullName.trim() || save.isPending}
        >
          {editingId ? "Save" : "Add"}
        </button>
        {editingId && (
          <button
            type="button"
            className="rounded border px-3 py-1.5 text-sm"
            onClick={() => setEditingId(null)}
          >
            Cancel
          </button>
        )}
      </form>
      {error && <p className="mt-2 text-sm text-red-600">{error}</p>}
      <ul className="mt-4 max-h-56 divide-y overflow-y-auto text-sm">
        {(contacts.data || []).map((c) => (
          <li key={c.id} className="flex items-start justify-between gap-3 py-2">
            <div>
              <span className="font-medium">{c.full_name}</span>{" "}
              <span className="text-slate-500">{csv(c.email_addresses)}</span>
              <div className="text-xs text-slate-600">
                {orgName(c.organization_id)}
                {c.role ? ` · ${c.role}` : ""}
              </div>
            </div>
            <div className="flex shrink-0 gap-3">
              <button
                type="button"
                className="text-xs text-blue-700 underline"
                onClick={() => startEdit(c)}
              >
                Edit
              </button>
              <button
                type="button"
                className="text-xs text-red-700 underline"
                onClick={() => remove.mutate(c.id)}
              >
                Delete
              </button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function UsersSection() {
  const qc = useQueryClient();
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [role, setRole] = useState("member");
  const [password, setPassword] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editActive, setEditActive] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const users = useQuery({
    queryKey: ["admin-users"],
    queryFn: () => apiGet<AppUser[]>("/api/admin/users"),
  });

  const save = useMutation({
    mutationFn: async () => {
      const body: Record<string, unknown> = {
        email: email.trim(),
        full_name: fullName.trim(),
        role,
        is_active: editingId ? editActive : true,
      };
      if (password.trim()) body.password = password.trim();
      if (editingId) return apiSend(`/api/admin/users/${editingId}`, "PATCH", body);
      return apiSend("/api/admin/users", "POST", body);
    },
    onSuccess: () => {
      setEmail("");
      setFullName("");
      setRole("member");
      setPassword("");
      setEditingId(null);
      setError(null);
      qc.invalidateQueries({ queryKey: ["admin-users"] });
    },
    onError: (e: Error) => setError(e.message),
  });

  function startEdit(u: AppUser) {
    setEditingId(u.id);
    setEmail(u.email);
    setFullName(u.full_name);
    setRole(u.role);
    setEditActive(u.is_active);
    setPassword("");
  }

  return (
    <section id="users" className="rounded-lg border bg-white p-4">
      <h2 className="font-semibold">Users (login)</h2>
      <p className="mt-1 text-sm text-slate-600">
        Source of truth for roles (Option C). Set a password for email/password sign-in
        (alternative to Google). Leave password blank when editing to keep the current one.
        Roles: admin, manager, member.
      </p>
      <form
        className="mt-3 flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (email.trim() && fullName.trim()) save.mutate();
        }}
      >
        <label className="text-sm">
          Name
          <input
            className="mt-1 block rounded border px-2 py-1"
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
          />
        </label>
        <label className="text-sm">
          Email
          <input
            className="mt-1 block rounded border px-2 py-1"
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>
        <label className="text-sm">
          Password {editingId ? "(optional)" : ""}
          <input
            className="mt-1 block rounded border px-2 py-1"
            type="password"
            autoComplete="new-password"
            placeholder={editingId ? "Leave blank to keep" : "Min 8 characters"}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <label className="text-sm">
          Role
          <select
            className="mt-1 block rounded border bg-white px-2 py-1"
            value={role}
            onChange={(e) => setRole(e.target.value)}
          >
            {ROLES.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
        </label>
        {editingId && (
          <label className="flex items-center gap-1.5 pb-1.5 text-sm">
            <input
              type="checkbox"
              checked={editActive}
              onChange={(e) => setEditActive(e.target.checked)}
            />
            Active
          </label>
        )}
        <button
          type="submit"
          className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
          disabled={!email.trim() || !fullName.trim() || save.isPending}
        >
          {editingId ? "Save" : "Add"}
        </button>
        {editingId && (
          <button
            type="button"
            className="rounded border px-3 py-1.5 text-sm"
            onClick={() => {
              setEditingId(null);
              setPassword("");
            }}
          >
            Cancel
          </button>
        )}
      </form>
      {error && <p className="mt-2 text-sm text-red-600">{error}</p>}
      <ul className="mt-4 max-h-48 divide-y overflow-y-auto text-sm">
        {(users.data || []).map((u) => (
          <li key={u.id} className="flex items-center justify-between gap-3 py-2">
            <div>
              <span className="font-medium">{u.full_name}</span>{" "}
              <span className="text-slate-500">{u.email}</span>{" "}
              <span className="rounded bg-slate-100 px-1.5 text-xs">{u.role}</span>
              {u.has_password && (
                <span className="ml-2 rounded bg-emerald-100 px-1.5 text-xs text-emerald-900">
                  password
                </span>
              )}
              {!u.is_active && (
                <span className="ml-2 rounded bg-amber-100 px-1.5 text-xs text-amber-800">
                  inactive
                </span>
              )}
            </div>
            <button
              type="button"
              className="text-xs text-blue-700 underline"
              onClick={() => startEdit(u)}
            >
              Edit
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function TeamsSection({ users }: { users: AppUser[] }) {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [leadId, setLeadId] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [memberIds, setMemberIds] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);

  const teams = useQuery({
    queryKey: ["admin-teams"],
    queryFn: () => apiGet<Team[]>("/api/admin/teams"),
  });

  const save = useMutation({
    mutationFn: async () => {
      const body = { name: name.trim(), lead_user_id: leadId || null };
      let team: Team;
      if (editingId) {
        team = await apiSend<Team>(`/api/admin/teams/${editingId}`, "PATCH", body);
        await apiSend(`/api/admin/teams/${editingId}/members`, "PUT", {
          user_ids: memberIds,
        });
      } else {
        team = await apiSend<Team>("/api/admin/teams", "POST", body);
        if (memberIds.length) {
          await apiSend(`/api/admin/teams/${team.id}/members`, "PUT", {
            user_ids: memberIds,
          });
        }
      }
      return team;
    },
    onSuccess: () => {
      setName("");
      setLeadId("");
      setMemberIds([]);
      setEditingId(null);
      setError(null);
      qc.invalidateQueries({ queryKey: ["admin-teams"] });
    },
    onError: (e: Error) => setError(e.message),
  });

  function startEdit(t: Team) {
    setEditingId(t.id);
    setName(t.name);
    setLeadId(t.lead_user_id || "");
    setMemberIds(t.member_ids || []);
  }

  function toggleMember(uid: string) {
    setMemberIds((prev) =>
      prev.includes(uid) ? prev.filter((x) => x !== uid) : [...prev, uid]
    );
  }

  return (
    <section className="rounded-lg border bg-white p-4">
      <h2 className="font-semibold">Teams</h2>
      <form
        className="mt-3 space-y-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) save.mutate();
        }}
      >
        <div className="flex flex-wrap items-end gap-2">
          <label className="text-sm">
            Name
            <input
              className="mt-1 block rounded border px-2 py-1"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <label className="text-sm">
            Lead
            <select
              className="mt-1 block rounded border bg-white px-2 py-1"
              value={leadId}
              onChange={(e) => setLeadId(e.target.value)}
            >
              <option value="">None</option>
              {users.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.full_name}
                </option>
              ))}
            </select>
          </label>
          <button
            type="submit"
            className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
            disabled={!name.trim() || save.isPending}
          >
            {editingId ? "Save" : "Add"}
          </button>
          {editingId && (
            <button
              type="button"
              className="rounded border px-3 py-1.5 text-sm"
              onClick={() => {
                setEditingId(null);
                setName("");
                setLeadId("");
                setMemberIds([]);
              }}
            >
              Cancel
            </button>
          )}
        </div>
        <div className="text-sm">
          <p className="mb-1 text-slate-600">Members</p>
          <div className="flex max-h-28 flex-wrap gap-2 overflow-y-auto">
            {users.map((u) => (
              <label key={u.id} className="flex items-center gap-1 rounded border px-2 py-0.5 text-xs">
                <input
                  type="checkbox"
                  checked={memberIds.includes(u.id)}
                  onChange={() => toggleMember(u.id)}
                />
                {u.full_name}
              </label>
            ))}
          </div>
        </div>
      </form>
      {error && <p className="mt-2 text-sm text-red-600">{error}</p>}
      <ul className="mt-4 divide-y text-sm">
        {(teams.data || []).map((t) => (
          <li key={t.id} className="flex items-center justify-between gap-3 py-2">
            <div>
              <span className="font-medium">{t.name}</span>
              <span className="ml-2 text-xs text-slate-500">
                {(t.member_ids || []).length} member
                {(t.member_ids || []).length === 1 ? "" : "s"}
              </span>
            </div>
            <button
              type="button"
              className="text-xs text-blue-700 underline"
              onClick={() => startEdit(t)}
            >
              Edit
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function RoutingRulesSection({
  assignees,
  teams,
}: {
  assignees: Assignee[];
  teams: Team[];
}) {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [matchType, setMatchType] = useState("");
  const [keywords, setKeywords] = useState("");
  const [domain, setDomain] = useState("");
  const [ownerId, setOwnerId] = useState("");
  const [teamId, setTeamId] = useState("");
  const [priority, setPriority] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const rules = useQuery({
    queryKey: ["rules"],
    queryFn: () => apiGet<RoutingRule[]>("/api/admin/routing-rules"),
  });
  const objectTypes = useQuery({
    queryKey: ["admin-object-types"],
    queryFn: () => apiGet<{ items: ObjectTypeOption[] }>("/api/admin/object-types"),
  });

  const save = useMutation({
    mutationFn: async () => {
      const body = {
        name: name.trim(),
        match_type: matchType || null,
        match_keywords: parseCsv(keywords),
        match_domain: domain.trim().toLowerCase() || null,
        set_owner_id: ownerId || null,
        set_team_id: teamId || null,
        set_priority: priority || null,
        is_active: true,
      };
      if (editingId) {
        return apiSend(`/api/admin/routing-rules/${editingId}`, "PATCH", body);
      }
      return apiSend("/api/admin/routing-rules", "POST", body);
    },
    onSuccess: () => {
      setName("");
      setMatchType("");
      setKeywords("");
      setDomain("");
      setOwnerId("");
      setTeamId("");
      setPriority("");
      setEditingId(null);
      setError(null);
      qc.invalidateQueries({ queryKey: ["rules"] });
    },
    onError: (e: Error) => setError(e.message),
  });

  const deactivate = useMutation({
    mutationFn: (id: string) => apiSend(`/api/admin/routing-rules/${id}`, "DELETE"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["rules"] }),
  });

  function startEdit(r: RoutingRule) {
    setEditingId(r.id);
    setName(r.name);
    setMatchType(r.match_type || "");
    setKeywords(csv(r.match_keywords));
    setDomain(r.match_domain || "");
    setOwnerId(r.set_owner_id || "");
    setTeamId(r.set_team_id || "");
    setPriority(r.set_priority || "");
  }

  return (
    <section className="rounded-lg border bg-white p-4">
      <h2 className="font-semibold">Routing rules</h2>
      <p className="mt-1 text-sm text-slate-600">
        First matching active rule (by creation order) sets suggested owner / team / priority on
        new classifications. Empty criteria match broadly — prefer type, domain, or keywords.
      </p>
      <form
        className="mt-3 flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) save.mutate();
        }}
      >
        <label className="text-sm">
          Name
          <input
            className="mt-1 block rounded border px-2 py-1"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Cleaning RFQs → Aithal"
          />
        </label>
        <label className="text-sm">
          Object type
          <select
            className="mt-1 block rounded border bg-white px-2 py-1"
            value={matchType}
            onChange={(e) => setMatchType(e.target.value)}
          >
            <option value="">Any</option>
            {(objectTypes.data?.items || []).map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          Keywords
          <input
            className="mt-1 block rounded border px-2 py-1"
            value={keywords}
            onChange={(e) => setKeywords(e.target.value)}
            placeholder="cleaning, ultrasonic"
          />
        </label>
        <label className="text-sm">
          Sender domain
          <input
            className="mt-1 block rounded border px-2 py-1"
            value={domain}
            onChange={(e) => setDomain(e.target.value)}
            placeholder="acme.com"
          />
        </label>
        <label className="text-sm">
          Set owner
          <select
            className="mt-1 block rounded border bg-white px-2 py-1"
            value={ownerId}
            onChange={(e) => setOwnerId(e.target.value)}
          >
            <option value="">—</option>
            {assignees
              .filter((a) => a.is_active)
              .map((a) => (
                <option key={a.id} value={a.id}>
                  {a.label}
                </option>
              ))}
          </select>
        </label>
        <label className="text-sm">
          Set team
          <select
            className="mt-1 block rounded border bg-white px-2 py-1"
            value={teamId}
            onChange={(e) => setTeamId(e.target.value)}
          >
            <option value="">—</option>
            {teams.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          Priority
          <select
            className="mt-1 block rounded border bg-white px-2 py-1"
            value={priority}
            onChange={(e) => setPriority(e.target.value)}
          >
            <option value="">—</option>
            {PRIORITIES.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>
        </label>
        <button
          type="submit"
          className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
          disabled={!name.trim() || save.isPending}
        >
          {editingId ? "Save" : "Add"}
        </button>
        {editingId && (
          <button
            type="button"
            className="rounded border px-3 py-1.5 text-sm"
            onClick={() => setEditingId(null)}
          >
            Cancel
          </button>
        )}
      </form>
      {error && <p className="mt-2 text-sm text-red-600">{error}</p>}
      <ul className="mt-4 divide-y text-sm">
        {(rules.data || []).map((r) => (
          <li key={r.id} className="flex items-start justify-between gap-3 py-2">
            <div>
              <span className="font-medium">{r.name}</span>
              {!r.is_active && (
                <span className="ml-2 rounded bg-amber-100 px-1.5 text-xs text-amber-800">
                  inactive
                </span>
              )}
              <div className="text-xs text-slate-600">
                {(objectTypes.data?.items || []).find((t) => t.value === r.match_type)
                  ?.label || r.match_type || "any type"}
                {r.match_domain ? ` · @${r.match_domain}` : ""}
                {(r.match_keywords || []).length
                  ? ` · keywords: ${csv(r.match_keywords)}`
                  : ""}
                {" → "}
                {r.set_owner_label || r.set_owner_id || "no owner"}
                {r.set_priority ? ` · ${r.set_priority}` : ""}
              </div>
            </div>
            <div className="flex shrink-0 gap-3">
              <button
                type="button"
                className="text-xs text-blue-700 underline"
                onClick={() => startEdit(r)}
              >
                Edit
              </button>
              {r.is_active && (
                <button
                  type="button"
                  className="text-xs text-red-700 underline"
                  onClick={() => deactivate.mutate(r.id)}
                >
                  Deactivate
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

type ClassificationRule = {
  id: string;
  name: string;
  match_category: string;
  match_mailbox?: string | null;
  min_confidence: number;
  promote_to: string;
  is_active: boolean;
};

function ClassificationRulesSection() {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [category, setCategory] = useState("FINANCE_ACCOUNTS");
  const [mailbox, setMailbox] = useState("");
  const [minConfidence, setMinConfidence] = useState("0.80");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const rules = useQuery({
    queryKey: ["classification-rules"],
    queryFn: () => apiGet<ClassificationRule[]>("/api/admin/classification-rules"),
  });
  const ingest = useQuery({
    queryKey: ["ingest-config"],
    queryFn: () => apiGet<IngestConfig>("/api/admin/ingest-config"),
  });
  const mailboxOptions = (() => {
    const configured = (ingest.data?.mailboxes || [])
      .map((m) => m.trim().toLowerCase())
      .filter(Boolean);
    const current = mailbox.trim().toLowerCase();
    const values = [...new Set(configured)];
    if (current && !values.includes(current)) values.push(current);
    values.sort();
    return values;
  })();

  const save = useMutation({
    mutationFn: async () => {
      const body = {
        name: name.trim(),
        match_category: category,
        match_mailbox: mailbox.trim().toLowerCase() || null,
        min_confidence: Number(minConfidence),
        promote_to: "pre_confirmed",
        is_active: true,
      };
      if (editingId) {
        return apiSend(`/api/admin/classification-rules/${editingId}`, "PATCH", body);
      }
      return apiSend("/api/admin/classification-rules", "POST", body);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["classification-rules"] });
      qc.invalidateQueries({ queryKey: ["triage-summary"] });
      setName("");
      setMailbox("");
      setMinConfidence("0.80");
      setEditingId(null);
      setError(null);
    },
    onError: (e: Error) => setError(e.message || "Save failed"),
  });

  const deactivate = useMutation({
    mutationFn: (id: string) => apiSend(`/api/admin/classification-rules/${id}`, "DELETE"),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["classification-rules"] });
      qc.invalidateQueries({ queryKey: ["triage-summary"] });
    },
  });

  function startEdit(r: ClassificationRule) {
    setEditingId(r.id);
    setName(r.name);
    setCategory(r.match_category);
    setMailbox(r.match_mailbox || "");
    setMinConfidence(String(r.min_confidence ?? 0.8));
  }

  return (
    <section className="rounded-lg border bg-white p-4">
      <h2 className="font-semibold">Classification rules</h2>
      <p className="mt-1 text-sm text-slate-600">
        Promote Triage <strong>Suggested</strong> → <strong>Pre-confirmed</strong> when the AI
        category already matches, confidence clears the floor, and the email was seen in the
        mailbox. Does not override the classifier label.
      </p>
      <form
        className="mt-3 flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim() && category) save.mutate();
        }}
      >
        <label className="text-sm">
          Name
          <input
            className="mt-1 block rounded border px-2 py-1"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Accounts finance ≥80%"
          />
        </label>
        <label className="text-sm">
          Category
          <select
            className="mt-1 block rounded border bg-white px-2 py-1"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
          >
            {CLASSIFICATION_CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {categoryLabel(c)}
              </option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          Mailbox
          <select
            className="mt-1 block min-w-[16rem] rounded border bg-white px-2 py-1"
            value={mailbox.trim().toLowerCase()}
            onChange={(e) => setMailbox(e.target.value)}
          >
            <option value="">Any mailbox</option>
            {mailboxOptions.map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          Min confidence
          <input
            type="number"
            step="0.01"
            min="0"
            max="1"
            className="mt-1 block w-24 rounded border px-2 py-1"
            value={minConfidence}
            onChange={(e) => setMinConfidence(e.target.value)}
          />
        </label>
        <button
          type="submit"
          className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
          disabled={!name.trim() || save.isPending}
        >
          {editingId ? "Update" : "Add"}
        </button>
        {editingId && (
          <button
            type="button"
            className="rounded border px-3 py-1.5 text-sm"
            onClick={() => {
              setEditingId(null);
              setName("");
              setMailbox("");
              setMinConfidence("0.80");
            }}
          >
            Cancel
          </button>
        )}
      </form>
      {error && <p className="mt-2 text-sm text-red-600">{error}</p>}
      <ul className="mt-4 divide-y text-sm">
        {(rules.data || []).map((r) => (
          <li key={r.id} className="flex items-start justify-between gap-3 py-2">
            <div>
              <span className="font-medium">{r.name}</span>
              {!r.is_active && (
                <span className="ml-2 rounded bg-amber-100 px-1.5 text-xs text-amber-800">
                  inactive
                </span>
              )}
              <div className="text-xs text-slate-600">
                {categoryLabel(r.match_category)}
                {r.match_mailbox ? ` · ${r.match_mailbox}` : " · any mailbox"}
                {` · ≥ ${Number(r.min_confidence).toFixed(2)}`}
                {" → pre-confirmed"}
              </div>
            </div>
            <div className="flex shrink-0 gap-3">
              <button
                type="button"
                className="text-xs text-blue-700 underline"
                onClick={() => startEdit(r)}
              >
                Edit
              </button>
              {r.is_active && (
                <button
                  type="button"
                  className="text-xs text-red-700 underline"
                  onClick={() => deactivate.mutate(r.id)}
                >
                  Deactivate
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

type OwnerAssignmentRule = {
  id: string;
  name: string;
  match_category: string;
  set_owner_id?: string | null;
  set_owner_label?: string | null;
  is_active: boolean;
  assigned_count?: number | null;
};

function OwnerAssignmentRulesSection({ assignees }: { assignees: Assignee[] }) {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [category, setCategory] = useState("FINANCE_ACCOUNTS");
  const [ownerId, setOwnerId] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const activeAssignees = assignees.filter((a) => a.is_active);

  const rules = useQuery({
    queryKey: ["owner-assignment-rules"],
    queryFn: () => apiGet<OwnerAssignmentRule[]>("/api/admin/owner-assignment-rules"),
  });

  const save = useMutation({
    mutationFn: async () => {
      const body = {
        name: name.trim(),
        match_category: category,
        set_owner_id: ownerId,
        is_active: true,
      };
      if (editingId) {
        return apiSend(`/api/admin/owner-assignment-rules/${editingId}`, "PATCH", body);
      }
      return apiSend("/api/admin/owner-assignment-rules", "POST", body);
    },
    onSuccess: (row: OwnerAssignmentRule) => {
      qc.invalidateQueries({ queryKey: ["owner-assignment-rules"] });
      const n = row.assigned_count ?? 0;
      setNotice(
        n > 0
          ? `Assigned ${n} existing item${n === 1 ? "" : "s"} that had no owner.`
          : null,
      );
      setName("");
      setOwnerId("");
      setEditingId(null);
      setError(null);
    },
    onError: (e: Error) => setError(e.message || "Save failed"),
  });

  const deactivate = useMutation({
    mutationFn: (id: string) => apiSend(`/api/admin/owner-assignment-rules/${id}`, "DELETE"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["owner-assignment-rules"] }),
  });

  function startEdit(rule: OwnerAssignmentRule) {
    setEditingId(rule.id);
    setName(rule.name);
    setCategory(rule.match_category);
    setOwnerId(rule.set_owner_id || "");
  }

  return (
    <section className="rounded-lg border bg-white p-4">
      <h2 className="font-semibold">Owner assignment rules</h2>
      <p className="mt-1 text-sm text-slate-600">
        The first matching rule sets the default owner when an item in that classification has
        none. Saving the rule also assigns existing items that still have no owner. An owner
        already chosen is left as it is.
      </p>
      <form
        className="mt-3 flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim() && category && ownerId) save.mutate();
        }}
      >
        <label className="text-sm">
          Name
          <input
            className="mt-1 block rounded border px-2 py-1"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Finance → accounts"
          />
        </label>
        <label className="text-sm">
          Classification
          <select
            className="mt-1 block rounded border bg-white px-2 py-1"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
          >
            {CLASSIFICATION_CATEGORIES.filter((c) => c !== "IGNORE").map((c) => (
              <option key={c} value={c}>
                {categoryLabel(c)}
              </option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          Owner
          <select
            className="mt-1 block rounded border bg-white px-2 py-1"
            value={ownerId}
            onChange={(e) => setOwnerId(e.target.value)}
          >
            <option value="">Select owner</option>
            {activeAssignees.map((a) => (
              <option key={a.id} value={a.id}>
                {a.label}
              </option>
            ))}
          </select>
        </label>
        <button
          type="submit"
          className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
          disabled={!name.trim() || !ownerId || save.isPending}
        >
          {editingId ? "Update" : "Add"}
        </button>
        {editingId && (
          <button
            type="button"
            className="rounded border px-3 py-1.5 text-sm"
            onClick={() => {
              setEditingId(null);
              setName("");
              setOwnerId("");
            }}
          >
            Cancel
          </button>
        )}
      </form>
      {error && <p className="mt-2 text-sm text-red-600">{error}</p>}
      {notice && <p className="mt-2 text-sm text-emerald-800">{notice}</p>}
      <ul className="mt-4 divide-y text-sm">
        {(rules.data || []).map((rule) => (
          <li key={rule.id} className="flex items-start justify-between gap-3 py-2">
            <div>
              <span className="font-medium">{rule.name}</span>
              {!rule.is_active && (
                <span className="ml-2 rounded bg-amber-100 px-1.5 text-xs text-amber-800">
                  inactive
                </span>
              )}
              <div className="text-xs text-slate-600">
                {categoryLabel(rule.match_category)}
                {" → "}
                {rule.set_owner_label || "no owner"}
              </div>
            </div>
            <div className="flex shrink-0 gap-3">
              <button
                type="button"
                className="text-xs text-blue-700 underline"
                onClick={() => startEdit(rule)}
              >
                Edit
              </button>
              {rule.is_active && (
                <button
                  type="button"
                  className="text-xs text-red-700 underline"
                  onClick={() => deactivate.mutate(rule.id)}
                >
                  Deactivate
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function ValuePrioritySection() {
  const qc = useQueryClient();
  const cfg = useQuery({
    queryKey: ["value-priority-config"],
    queryFn: () => apiGet<ValuePriorityConfig>("/api/admin/value-priority-config"),
  });
  const [draft, setDraft] = useState<ValuePriorityConfig | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const form = draft ?? cfg.data ?? null;

  const save = useMutation({
    mutationFn: () => {
      if (!form) throw new Error("no config");
      return apiSend("/api/admin/value-priority-config", "PUT", form);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["value-priority-config"] });
      setDraft(null);
      setMsg("Saved. New quoted values on Excel import / object edit will use these thresholds.");
    },
    onError: () => setMsg("Save failed."),
  });

  function patch(partial: Partial<ValuePriorityConfig>) {
    if (!form) return;
    setDraft({ ...form, ...partial });
  }

  function fmtHint(n: number) {
    if (!Number.isFinite(n)) return "";
    if (n >= 10_000_000) return `≈ ${(n / 10_000_000).toFixed(2)} Cr`;
    if (n >= 100_000) return `≈ ${(n / 100_000).toFixed(2)} L`;
    return "";
  }

  return (
    <section className="rounded-lg border bg-white p-4">
      <h2 className="font-semibold">Quoted value → priority</h2>
      <p className="mt-1 text-sm text-slate-600">
        When a quoted / estimated value is set (Excel quoted_value or object edit), priority is
        derived: above high threshold → high; below low → low; else medium. Amounts are INR.
      </p>
      {cfg.isError && (
        <p className="mt-2 text-sm text-red-600">Unable to load value-priority config.</p>
      )}
      {form && (
        <div className="mt-3 grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
          <label className="block">
            <span className="text-xs uppercase text-slate-500">High above (₹)</span>
            <input
              type="number"
              min={0}
              step={100000}
              className="mt-1 w-full rounded border px-2 py-1"
              value={form.high_above_inr}
              onChange={(e) => patch({ high_above_inr: Number(e.target.value) })}
            />
            <span className="text-xs text-slate-500">{fmtHint(form.high_above_inr)}</span>
          </label>
          <label className="block">
            <span className="text-xs uppercase text-slate-500">Low below (₹)</span>
            <input
              type="number"
              min={0}
              step={100000}
              className="mt-1 w-full rounded border px-2 py-1"
              value={form.low_below_inr}
              onChange={(e) => patch({ low_below_inr: Number(e.target.value) })}
            />
            <span className="text-xs text-slate-500">{fmtHint(form.low_below_inr)}</span>
          </label>
          <label className="flex items-end gap-2 pb-1">
            <input
              type="checkbox"
              checked={form.auto_apply_priority}
              onChange={(e) => patch({ auto_apply_priority: e.target.checked })}
            />
            <span>Auto-apply priority</span>
          </label>
          <label className="flex items-end gap-2 pb-1">
            <input
              type="checkbox"
              checked={form.enabled}
              onChange={(e) => patch({ enabled: e.target.checked })}
            />
            <span>Enabled</span>
          </label>
        </div>
      )}
      <div className="mt-3">
        <button
          type="button"
          className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
          disabled={!form || save.isPending}
          onClick={() => save.mutate()}
        >
          Save
        </button>
      </div>
      {msg && <p className="mt-2 text-sm text-slate-700">{msg}</p>}
    </section>
  );
}

function AssigneeWorkbookSection({ assignees }: { assignees: Assignee[] }) {
  const [assigneeId, setAssigneeId] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [importErrors, setImportErrors] = useState<
    { row: number; code: string; error: string; raw?: string }[]
  >([]);
  const [busy, setBusy] = useState<"download" | "upload" | null>(null);

  async function downloadZip() {
    setBusy("download");
    setMsg(null);
    setImportErrors([]);
    try {
      const stamp = new Date().toISOString().slice(0, 10).replace(/-/g, "");
      await apiDownload(
        "/api/admin/assignee-workbooks.zip",
        `WCT_assignee_workbooks_${stamp}.zip`
      );
      setMsg("ZIP downloaded — one spreadsheet per assignee with open owned work.");
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Download failed.");
    } finally {
      setBusy(null);
    }
  }

  async function onUpload(file: File | null) {
    if (!file) return;
    if (!assigneeId) {
      setMsg("Select the assignee this file belongs to.");
      return;
    }
    setBusy("upload");
    setMsg(null);
    setImportErrors([]);
    try {
      const fd = new FormData();
      fd.append("assignee_id", assigneeId);
      fd.append("file", file);
      const result = await apiUpload<{
        rows_seen: number;
        skipped_unchanged: number;
        due_updated: number;
        next_action_updated: number;
        enriched: number;
        errors: { row: number; code: string; error: string; raw?: string }[];
        updated_codes: string[];
      }>("/api/admin/assignee-workbooks/import", fd);
      const errs = result.errors || [];
      setImportErrors(errs);
      setMsg(
        `Imported: ${result.rows_seen} rows · due ${result.due_updated} · next_action ${result.next_action_updated} · enriched ${result.enriched} · skipped ${result.skipped_unchanged}` +
          (errs.length ? ` · ${errs.length} error(s)` : "") +
          (result.updated_codes?.length
            ? ` · updated: ${result.updated_codes.slice(0, 12).join(", ")}${result.updated_codes.length > 12 ? "…" : ""}`
            : "")
      );
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Upload failed.");
      setImportErrors([]);
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="rounded-lg border bg-white p-4">
      <h2 className="font-semibold">Assignee workbooks</h2>
      <p className="mt-1 text-sm text-slate-600">
        Download a ZIP (one Excel per assignee for open owned items). Assignees edit{" "}
        <strong>new_due</strong> / <strong>enrichment</strong> / <strong>next_action</strong>, then
        upload the file here — enrichment runs through the same AI note path and auto-applies.
      </p>
      <div className="mt-3 flex flex-wrap items-end gap-3">
        <button
          type="button"
          className="inline-flex items-center gap-2 rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
          disabled={!!busy}
          onClick={() => downloadZip()}
        >
          {busy === "download" && (
            <span
              className="inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-white border-t-transparent"
              aria-hidden
            />
          )}
          {busy === "download" ? "Preparing ZIP…" : "Download ZIP"}
        </button>
        <label className="block text-sm">
          <span className="text-xs uppercase text-slate-500">Assignee for upload</span>
          <select
            className="mt-1 block min-w-[14rem] rounded border px-2 py-1.5 disabled:opacity-50"
            value={assigneeId}
            disabled={!!busy}
            onChange={(e) => setAssigneeId(e.target.value)}
          >
            <option value="">Select…</option>
            {assignees
              .filter((a) => a.is_active)
              .map((a) => (
                <option key={a.id} value={a.id}>
                  {a.label || a.name} ({a.email})
                </option>
              ))}
          </select>
        </label>
        <label className="block text-sm">
          <span className="text-xs uppercase text-slate-500">Upload .xlsx</span>
          <input
            type="file"
            accept=".xlsx,.xlsm"
            className="mt-1 block text-sm disabled:opacity-50"
            disabled={!!busy || !assigneeId}
            onChange={(e) => {
              const f = e.target.files?.[0] || null;
              e.target.value = "";
              void onUpload(f);
            }}
          />
        </label>
      </div>
      {busy === "upload" && (
        <div
          className="mt-3 flex items-center gap-2 rounded border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-950"
          role="status"
          aria-live="polite"
        >
          <span
            className="inline-block h-4 w-4 shrink-0 animate-spin rounded-full border-2 border-amber-700 border-t-transparent"
            aria-hidden
          />
          <span>
            Ingesting workbook — applying due dates, next actions, and AI enrichment. This can take
            a minute if rows have enrichment notes.
          </span>
        </div>
      )}
      {msg && <p className="mt-2 text-sm text-slate-700 whitespace-pre-wrap">{msg}</p>}
      {importErrors.length > 0 && (
        <div className="mt-2 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-950">
          <div className="font-medium">
            {importErrors.length} row{importErrors.length === 1 ? "" : "s"} failed — fix and
            re-upload:
          </div>
          <ul className="mt-1 list-disc space-y-1 pl-5">
            {importErrors.map((e, i) => (
              <li key={`${e.code}-${e.row}-${i}`}>
                <span className="font-mono">{e.code || "(no code)"}</span>
                {e.row ? ` · sheet row ${e.row}` : ""}
                {": "}
                {e.error}
                {e.raw ? (
                  <span className="block text-xs text-red-800/80">raw: {e.raw}</span>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function AtRiskSection() {
  const qc = useQueryClient();
  const cfg = useQuery({
    queryKey: ["at-risk-config"],
    queryFn: () => apiGet<AtRiskConfig>("/api/admin/at-risk-config"),
  });
  const [draft, setDraft] = useState<AtRiskConfig | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const form = draft ?? cfg.data ?? null;

  const save = useMutation({
    mutationFn: (refresh_now: boolean) => {
      if (!form) throw new Error("no config");
      return apiSend("/api/admin/at-risk-config", "PUT", { ...form, refresh_now });
    },
    onSuccess: (data: { refresh?: { at_risk?: number } }) => {
      qc.invalidateQueries({ queryKey: ["at-risk-config"] });
      setDraft(null);
      const n = data?.refresh?.at_risk;
      setMsg(
        n === undefined
          ? "Saved."
          : `Saved and refreshed — ${n} object${n === 1 ? "" : "s"} at risk.`
      );
    },
    onError: () => setMsg("Save failed."),
  });

  const refreshOnly = useMutation({
    mutationFn: () => apiSend("/api/admin/at-risk-refresh", "POST", {}),
    onSuccess: (data: { at_risk?: number }) => {
      qc.invalidateQueries({ queryKey: ["control-tower"] });
      setMsg(`Refreshed — ${data?.at_risk ?? 0} at risk.`);
    },
    onError: () => setMsg("Refresh failed."),
  });

  function patch(partial: Partial<AtRiskConfig>) {
    if (!form) return;
    setDraft({ ...form, ...partial });
  }

  return (
    <section className="rounded-lg border bg-white p-4">
      <h2 className="font-semibold">At-risk rules</h2>
      <p className="mt-1 text-sm text-slate-600">
        Hourly job marks open objects at risk when overdue, inactive, waiting too long, or an RFQ
        with missing info is near its deadline. Edit thresholds here.
      </p>
      {cfg.isError && (
        <p className="mt-2 text-sm text-red-600">Unable to load at-risk config.</p>
      )}
      {form && (
        <div className="mt-3 grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
          <label className="block">
            <span className="text-xs uppercase text-slate-500">No activity (days)</span>
            <input
              type="number"
              min={1}
              max={365}
              className="mt-1 w-full rounded border px-2 py-1"
              value={form.inactivity_days}
              onChange={(e) => patch({ inactivity_days: Number(e.target.value) })}
            />
          </label>
          <label className="block">
            <span className="text-xs uppercase text-slate-500">Waiting external (days)</span>
            <input
              type="number"
              min={1}
              max={365}
              className="mt-1 w-full rounded border px-2 py-1"
              value={form.waiting_external_days}
              onChange={(e) => patch({ waiting_external_days: Number(e.target.value) })}
            />
          </label>
          <label className="block">
            <span className="text-xs uppercase text-slate-500">RFQ missing info near (days)</span>
            <input
              type="number"
              min={1}
              max={90}
              className="mt-1 w-full rounded border px-2 py-1"
              value={form.rfq_missing_info_near_days}
              onChange={(e) => patch({ rfq_missing_info_near_days: Number(e.target.value) })}
            />
          </label>
          <label className="flex items-end gap-2 pb-1">
            <input
              type="checkbox"
              checked={form.enabled}
              onChange={(e) => patch({ enabled: e.target.checked })}
            />
            <span>Enabled</span>
          </label>
        </div>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        <button
          type="button"
          className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
          disabled={!form || save.isPending}
          onClick={() => save.mutate(true)}
        >
          Save &amp; refresh flags
        </button>
        <button
          type="button"
          className="rounded border px-3 py-1.5 text-sm disabled:opacity-50"
          disabled={!form || save.isPending}
          onClick={() => save.mutate(false)}
        >
          Save only
        </button>
        <button
          type="button"
          className="rounded border px-3 py-1.5 text-sm disabled:opacity-50"
          disabled={refreshOnly.isPending}
          onClick={() => refreshOnly.mutate()}
        >
          Refresh now
        </button>
      </div>
      {msg && <p className="mt-2 text-sm text-slate-700">{msg}</p>}
    </section>
  );
}

export default function AdminPage() {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");
  const [editEmail, setEditEmail] = useState("");
  const [editActive, setEditActive] = useState(true);
  const [editShowInPicker, setEditShowInPicker] = useState(true);

  const orgs = useQuery({
    queryKey: ["orgs"],
    queryFn: () => apiGet<Organization[]>("/api/admin/organizations"),
  });
  const assignees = useQuery({
    queryKey: ["assignees", "admin"],
    queryFn: () => apiGet<Assignee[]>("/api/admin/assignees?include_inactive=true"),
  });
  const users = useQuery({
    queryKey: ["admin-users"],
    queryFn: () => apiGet<AppUser[]>("/api/admin/users"),
  });
  const teams = useQuery({
    queryKey: ["admin-teams"],
    queryFn: () => apiGet<Team[]>("/api/admin/teams"),
  });
  const ingestConfig = useQuery({
    queryKey: ["ingest-config"],
    queryFn: () => apiGet<IngestConfig>("/api/admin/ingest-config"),
  });
  const health = useQuery({
    queryKey: ["ingest-health"],
    queryFn: () => apiGet<IngestHealth>("/api/ingest/health"),
  });
  const invariants = useQuery({
    queryKey: ["invariants"],
    queryFn: () => apiGet<Record<string, unknown>>("/api/acceptance/invariants"),
  });
  const acceptance = useQuery({
    queryKey: ["acceptance-report"],
    queryFn: () => apiGet<AcceptanceReport>("/api/acceptance/report"),
  });
  const backfillNext = useMutation({
    mutationFn: () => apiSend("/api/acceptance/backfill-next-actions", "POST", {}),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["acceptance-report"] });
      qc.invalidateQueries({ queryKey: ["invariants"] });
    },
  });

  const create = useMutation({
    mutationFn: () =>
      apiSend("/api/admin/assignees", "POST", {
        name: name.trim(),
        email: email.trim(),
        is_active: true,
      }),
    onSuccess: () => {
      setName("");
      setEmail("");
      qc.invalidateQueries({ queryKey: ["assignees"] });
    },
  });
  const update = useMutation({
    mutationFn: (id: string) =>
      apiSend(`/api/admin/assignees/${id}`, "PATCH", {
        name: editName.trim(),
        email: editEmail.trim(),
        is_active: editActive,
        show_in_picker: editShowInPicker,
      }),
    onSuccess: () => {
      setEditingId(null);
      qc.invalidateQueries({ queryKey: ["assignees"] });
    },
  });
  const togglePicker = useMutation({
    mutationFn: (a: Assignee) =>
      apiSend(`/api/admin/assignees/${a.id}`, "PATCH", {
        name: a.name,
        email: a.email,
        is_active: a.is_active,
        show_in_picker: !a.show_in_picker,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["assignees"] });
    },
  });
  const deactivate = useMutation({
    mutationFn: (id: string) => apiSend(`/api/admin/assignees/${id}`, "DELETE"),
    onSuccess: () => {
      setEditingId(null);
      qc.invalidateQueries({ queryKey: ["assignees"] });
    },
  });
  const enableLogin = useMutation({
    mutationFn: (id: string) =>
      apiSend(`/api/admin/assignees/${id}/enable-login`, "POST", {}),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["assignees"] });
      qc.invalidateQueries({ queryKey: ["admin-users"] });
    },
  });

  function startEdit(a: Assignee) {
    setEditingId(a.id);
    setEditName(a.name);
    setEditEmail(a.email);
    setEditActive(a.is_active);
    setEditShowInPicker(a.show_in_picker !== false);
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold">Masters / Admin</h1>
        <p className="text-sm text-slate-600">
          Organizations, contacts, users, teams, assignable owners, routing, classification,
          and owner-assignment rules, and Gmail ingest settings.
        </p>
      </div>

      <section className="rounded-lg border bg-white p-4">
        <h2 className="font-semibold">Assignable owners</h2>
        <p className="mt-1 text-sm text-slate-600">
          Mailbox inboxes are seeded from GMAIL_MAILBOXES. Login role is read-only here — edit in
          Users. Use Enable login for people who should sign in. Uncheck &quot;In droplist&quot; to
          hide shared mailboxes (e.g. sales@) from owner pickers without deactivating them.
        </p>
        <form
          className="mt-3 flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim() && email.trim()) create.mutate();
          }}
        >
          <label className="text-sm">
            Name
            <input
              className="mt-1 block rounded border px-2 py-1"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <label className="text-sm">
            Email
            <input
              className="mt-1 block rounded border px-2 py-1"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>
          <button
            type="submit"
            className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
            disabled={!name.trim() || !email.trim() || create.isPending}
          >
            Add
          </button>
        </form>
        {(create.isError || update.isError) && (
          <p className="mt-2 text-sm text-red-600">Could not save assignee.</p>
        )}
        <ul className="mt-4 divide-y text-sm">
          {(assignees.data || []).map((a) => (
            <li key={a.id} className="py-2">
              {editingId === a.id ? (
                <div className="flex flex-wrap items-end gap-2">
                  <label className="text-sm">
                    Name
                    <input
                      className="mt-1 block rounded border px-2 py-1"
                      value={editName}
                      onChange={(e) => setEditName(e.target.value)}
                    />
                  </label>
                  <label className="text-sm">
                    Email
                    <input
                      className="mt-1 block rounded border px-2 py-1"
                      type="email"
                      value={editEmail}
                      onChange={(e) => setEditEmail(e.target.value)}
                    />
                  </label>
                  <label className="flex items-center gap-1.5 pb-1.5 text-sm">
                    <input
                      type="checkbox"
                      checked={editActive}
                      onChange={(e) => setEditActive(e.target.checked)}
                    />
                    Active
                  </label>
                  <label className="flex items-center gap-1.5 pb-1.5 text-sm">
                    <input
                      type="checkbox"
                      checked={editShowInPicker}
                      onChange={(e) => setEditShowInPicker(e.target.checked)}
                    />
                    In droplist
                  </label>
                  <button
                    type="button"
                    className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white"
                    disabled={!editName.trim() || !editEmail.trim() || update.isPending}
                    onClick={() => update.mutate(a.id)}
                  >
                    Save
                  </button>
                  <button
                    type="button"
                    className="rounded border px-3 py-1.5 text-sm"
                    onClick={() => setEditingId(null)}
                  >
                    Cancel
                  </button>
                </div>
              ) : (
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <span className="font-medium">{a.label}</span>{" "}
                    <span className="text-slate-500">{a.email}</span>
                    <span className="ml-2 rounded bg-slate-100 px-1.5 text-xs">{a.source}</span>
                    {a.has_login && a.login_role ? (
                      <span className="ml-2 rounded bg-emerald-100 px-1.5 text-xs text-emerald-900">
                        login: {a.login_role}
                      </span>
                    ) : (
                      <span className="ml-2 rounded bg-slate-50 px-1.5 text-xs text-slate-500">
                        no login
                      </span>
                    )}
                    {!a.is_active && (
                      <span className="ml-2 rounded bg-amber-100 px-1.5 text-xs text-amber-800">
                        inactive
                      </span>
                    )}
                    {a.show_in_picker === false && (
                      <span className="ml-2 rounded bg-slate-100 px-1.5 text-xs text-slate-600">
                        hidden from droplist
                      </span>
                    )}
                  </div>
                  <div className="flex shrink-0 items-center gap-3">
                    <label className="flex items-center gap-1.5 text-xs text-slate-600">
                      <input
                        type="checkbox"
                        checked={a.show_in_picker !== false}
                        disabled={togglePicker.isPending}
                        onChange={() => togglePicker.mutate(a)}
                      />
                      In droplist
                    </label>
                    {a.has_login ? (
                      <a href="#users" className="text-xs text-blue-700 underline">
                        Edit in Users
                      </a>
                    ) : (
                      <button
                        type="button"
                        className="text-xs text-blue-700 underline disabled:opacity-50"
                        disabled={enableLogin.isPending}
                        onClick={() => enableLogin.mutate(a.id)}
                      >
                        Enable login
                      </button>
                    )}
                    <button
                      type="button"
                      className="text-xs text-blue-700 underline"
                      onClick={() => startEdit(a)}
                    >
                      Edit
                    </button>
                    {a.is_active && a.source === "manual" && (
                      <button
                        type="button"
                        className="text-xs text-red-700 underline"
                        onClick={() => deactivate.mutate(a.id)}
                      >
                        Deactivate
                      </button>
                    )}
                  </div>
                </div>
              )}
            </li>
          ))}
        </ul>
      </section>

      <LabelKindSection kind="category" />
      <LabelKindSection kind="tag" />
      <OrganizationsSection />
      <ContactsSection orgs={orgs.data || []} />
      <UsersSection />
      <TeamsSection users={users.data || []} />
      <RoutingRulesSection
        assignees={assignees.data || []}
        teams={teams.data || []}
      />
      <ClassificationRulesSection />
      <OwnerAssignmentRulesSection assignees={assignees.data || []} />

      <AtRiskSection />
      <ValuePrioritySection />
      <AssigneeWorkbookSection assignees={assignees.data || []} />

      <section className="rounded-lg border bg-white p-4">
        <h2 className="font-semibold">Gmail ingest settings</h2>
        <p className="mt-1 text-sm text-slate-600">
          Read-only view of runtime config (env / compose). Change GMAIL_MAILBOXES and pre-AI
          filters in deployment config, then restart workers.
        </p>
        {ingestConfig.isError && (
          <p className="mt-2 text-sm text-red-600">Unable to load ingest config.</p>
        )}
        {ingestConfig.data && (
          <dl className="mt-3 grid gap-2 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-xs uppercase text-slate-500">Mailboxes</dt>
              <dd className="mt-0.5 font-mono text-xs">
                {(ingestConfig.data.mailboxes || []).join(", ") || "—"}
              </dd>
            </div>
            <div>
              <dt className="text-xs uppercase text-slate-500">Poll interval</dt>
              <dd>{ingestConfig.data.poll_interval_seconds}s</dd>
            </div>
            <div>
              <dt className="text-xs uppercase text-slate-500">Bootstrap query</dt>
              <dd className="font-mono text-xs">{ingestConfig.data.bootstrap_query}</dd>
            </div>
            <div>
              <dt className="text-xs uppercase text-slate-500">Credentials path</dt>
              <dd className="font-mono text-xs">{ingestConfig.data.credentials_path}</dd>
            </div>
            <div>
              <dt className="text-xs uppercase text-slate-500">Deny domains</dt>
              <dd className="font-mono text-xs">
                {(ingestConfig.data.pre_ai_deny_domains || []).join(", ") || "—"}
              </dd>
            </div>
            <div>
              <dt className="text-xs uppercase text-slate-500">Deny senders</dt>
              <dd className="font-mono text-xs">
                {(ingestConfig.data.pre_ai_deny_senders || []).join(", ") || "—"}
              </dd>
            </div>
            <div className="sm:col-span-2">
              <dt className="text-xs uppercase text-slate-500">Deny labels</dt>
              <dd className="font-mono text-xs">
                {(ingestConfig.data.pre_ai_deny_labels || []).join(", ") || "—"}
              </dd>
            </div>
            <div>
              <dt className="text-xs uppercase text-slate-500">Confidence auto / suggest</dt>
              <dd className="font-mono text-xs">
                {ingestConfig.data.ai_confidence_auto ?? "—"} /{" "}
                {ingestConfig.data.ai_confidence_suggest ?? "—"}
              </dd>
            </div>
            <div>
              <dt className="text-xs uppercase text-slate-500">Acceptance targets</dt>
              <dd className="font-mono text-xs">
                capture ≥{ingestConfig.data.acceptance_capture_target ?? "—"} · class ≥
                {ingestConfig.data.acceptance_classification_target ?? "—"} · window{" "}
                {ingestConfig.data.acceptance_window_days ?? "—"}d
              </dd>
            </div>
          </dl>
        )}
      </section>

      <section className="rounded-lg border bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-semibold">Ingestion health</h2>
            <p className="text-sm text-slate-600">
              Pipeline counts + {health.data?.window_days ?? 7}-day window capture.
            </p>
          </div>
          <button
            type="button"
            className="rounded border px-2 py-1 text-xs"
            onClick={() => health.refetch()}
          >
            Refresh
          </button>
        </div>
        {health.data && (
          <>
            <div className="mt-3 grid gap-2 sm:grid-cols-4 lg:grid-cols-8">
              {(
                [
                  ["Pulled", health.data.pulled],
                  ["Pending", health.data.pending],
                  ["Classified", health.data.classified],
                  ["Linked", health.data.linked],
                  ["Auto-created", health.data.auto_created],
                  ["Review", health.data.review],
                  ["Error", health.data.error],
                  ["Ignored", health.data.ignored],
                ] as const
              ).map(([label, value]) => (
                <div key={label} className="rounded border bg-slate-50 px-2 py-2">
                  <p className="text-[10px] uppercase tracking-wide text-slate-500">{label}</p>
                  <p className="text-lg font-semibold tabular-nums text-slate-900">
                    {value.toLocaleString()}
                  </p>
                </div>
              ))}
            </div>
            {health.data.window && (
              <div className="mt-3 rounded border border-slate-200 bg-slate-50/80 px-3 py-2 text-sm">
                <p className="font-medium text-slate-800">
                  Last {health.data.window_days}d · capture{" "}
                  {health.data.window.capture_rate != null
                    ? `${(Number(health.data.window.capture_rate) * 100).toFixed(2)}%`
                    : "—"}{" "}
                  <span
                    className={
                      health.data.window.capture_passed
                        ? "text-emerald-700"
                        : "text-red-700"
                    }
                  >
                    {health.data.window.capture_passed ? "PASS" : "FAIL"}
                  </span>
                </p>
                <p className="mt-1 font-mono text-xs text-slate-600">
                  pulled {health.data.window.pulled} · pending {health.data.window.pending} ·
                  classified {health.data.window.classified} · linked {health.data.window.linked}{" "}
                  · auto {health.data.window.auto_created} · review {health.data.window.review} ·
                  error {health.data.window.error} · ignored {health.data.window.ignored}
                </p>
              </div>
            )}
          </>
        )}
      </section>

      <section className="rounded-lg border bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-semibold">MVP acceptance (docs/02 §9)</h2>
            <p className="text-sm text-slate-600">
              Eight criteria · thresholds recorded in config.
            </p>
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              className="rounded border px-2 py-1 text-xs"
              onClick={() => acceptance.refetch()}
            >
              Re-run
            </button>
            <button
              type="button"
              className="rounded border border-amber-300 bg-amber-50 px-2 py-1 text-xs text-amber-900 disabled:opacity-40"
              disabled={backfillNext.isPending}
              onClick={() => backfillNext.mutate()}
            >
              Backfill next actions
            </button>
          </div>
        </div>
        {acceptance.data && (
          <div className="mt-3 space-y-3">
            <p className="text-sm">
              Overall:{" "}
              <span
                className={
                  acceptance.data.all_passed
                    ? "font-semibold text-emerald-700"
                    : "font-semibold text-red-700"
                }
              >
                {acceptance.data.all_passed ? "ALL PASSED" : "NOT YET"}
              </span>{" "}
              <span className="text-slate-500">
                ({acceptance.data.passed_count} pass · {acceptance.data.failed_count} fail ·{" "}
                {acceptance.data.undecided_count} n/a)
              </span>
            </p>
            <ul className="divide-y rounded border">
              {acceptance.data.criteria.map((c) => (
                <li key={c.id} className="px-3 py-2 text-sm">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <p className="font-medium text-slate-900">
                        #{c.id} {c.name}
                      </p>
                      <p className="text-xs text-slate-600">{c.description}</p>
                    </div>
                    <span
                      className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
                        c.passed === true
                          ? "bg-emerald-100 text-emerald-800"
                          : c.passed === false
                            ? "bg-red-100 text-red-800"
                            : "bg-slate-100 text-slate-600"
                      }`}
                    >
                      {c.passed === true ? "pass" : c.passed === false ? "fail" : "n/a"}
                    </span>
                  </div>
                  <p className="mt-1 font-mono text-[11px] text-slate-500">
                    actual={String(c.actual)} target={String(c.target)}
                  </p>
                </li>
              ))}
            </ul>
            <details className="text-xs text-slate-600">
              <summary className="cursor-pointer">Invariants snapshot</summary>
              <pre className="mt-1 overflow-x-auto rounded border bg-slate-50 p-2">
                {JSON.stringify(invariants.data || {}, null, 2)}
              </pre>
            </details>
          </div>
        )}
      </section>
    </div>
  );
}
