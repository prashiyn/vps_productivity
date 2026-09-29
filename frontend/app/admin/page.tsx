"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { apiGet, apiSend } from "@/lib/api";

type Assignee = {
  id: string;
  name: string;
  email: string;
  source: string;
  is_active: boolean;
  label: string;
};

export default function AdminPage() {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");
  const [editEmail, setEditEmail] = useState("");
  const [editActive, setEditActive] = useState(true);

  const orgs = useQuery({
    queryKey: ["orgs"],
    queryFn: () => apiGet<any[]>("/api/admin/organizations"),
  });
  const rules = useQuery({
    queryKey: ["rules"],
    queryFn: () => apiGet<any[]>("/api/admin/routing-rules"),
  });
  const assignees = useQuery({
    queryKey: ["assignees", "admin"],
    queryFn: () => apiGet<Assignee[]>("/api/admin/assignees?include_inactive=true"),
  });
  const health = useQuery({
    queryKey: ["ingest-health"],
    queryFn: () => apiGet<any>("/api/ingest/health"),
  });
  const invariants = useQuery({
    queryKey: ["invariants"],
    queryFn: () => apiGet<any>("/api/acceptance/invariants"),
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
      }),
    onSuccess: () => {
      setEditingId(null);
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

  function startEdit(a: Assignee) {
    setEditingId(a.id);
    setEditName(a.name);
    setEditEmail(a.email);
    setEditActive(a.is_active);
  }

  return (
    <div className="space-y-6">
      <h1 className="text-xl font-semibold">Masters / Admin</h1>

      <section className="rounded-lg border bg-white p-4">
        <h2 className="font-semibold">Assignable owners</h2>
        <p className="mt-1 text-sm text-slate-600">
          Mailbox inboxes are seeded automatically from GMAIL_MAILBOXES (local-part as
          the label). Add extra people here who can own work. If someone is already in
          Admin and you later add them to GMAIL_MAILBOXES (or the reverse), the same
          row is reused — no duplicate, no error. Click Edit to change name, email, or
          active status.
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
              placeholder="Priya Sharma"
            />
          </label>
          <label className="text-sm">
            Email
            <input
              className="mt-1 block rounded border px-2 py-1"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="priya@vpstechnics.in"
              type="email"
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
        {create.isError && (
          <p className="mt-2 text-sm text-red-600">Could not save assignee.</p>
        )}
        {update.isError && (
          <p className="mt-2 text-sm text-red-600">Could not save changes (duplicate email?).</p>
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
                  <button
                    type="button"
                    className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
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
                    <span className="ml-2 rounded bg-slate-100 px-1.5 text-xs text-slate-600">
                      {a.source}
                    </span>
                    {!a.is_active && (
                      <span className="ml-2 rounded bg-amber-100 px-1.5 text-xs text-amber-800">
                        inactive
                      </span>
                    )}
                  </div>
                  <div className="flex shrink-0 gap-3">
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
          {(assignees.data || []).length === 0 && (
            <li className="py-2 text-slate-500">No assignees yet — open Work List once to sync mailboxes.</li>
          )}
        </ul>
      </section>

      <section className="rounded-lg border bg-white p-4">
        <h2 className="font-semibold">Organizations</h2>
        <ul className="mt-2 text-sm">
          {(orgs.data || []).map((o) => (
            <li key={o.id}>
              {o.legal_name}{" "}
              <span className="text-slate-500">({(o.email_domains || []).join(", ")})</span>
            </li>
          ))}
        </ul>
      </section>
      <section className="rounded-lg border bg-white p-4">
        <h2 className="font-semibold">Routing rules</h2>
        <ul className="mt-2 text-sm">
          {(rules.data || []).map((r) => (
            <li key={r.id}>
              {r.name} → owner {r.set_owner_id || "—"}
            </li>
          ))}
        </ul>
      </section>
      <section className="rounded-lg border bg-white p-4">
        <h2 className="font-semibold">Ingestion health</h2>
        <pre className="mt-2 text-xs">{JSON.stringify(health.data || {}, null, 2)}</pre>
      </section>
      <section className="rounded-lg border bg-white p-4">
        <h2 className="font-semibold">Acceptance invariants</h2>
        <pre className="mt-2 text-xs">{JSON.stringify(invariants.data || {}, null, 2)}</pre>
      </section>
    </div>
  );
}
