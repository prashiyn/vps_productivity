"use client";

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiSend } from "@/lib/api";

type User = { id: string; full_name: string; email: string };
type Task = {
  id: string;
  code: string;
  title: string;
  task_status?: string;
  status?: string;
  due_at?: string | null;
  assignee_id?: string | null;
  blocked_reason?: string | null;
};
type Commitment = { id: string; party: string; text: string; due_at?: string | null; status?: string };
type Suggestion = { party: string; text: string; due?: string | null; keep?: boolean };
type AuditItem = {
  id: string;
  field: string;
  old_value?: { value?: unknown } | null;
  new_value?: { value?: unknown } | null;
  changed_by_name?: string | null;
  reason?: string | null;
  changed_at?: string | null;
};

function showValue(value: { value?: unknown } | null | undefined) {
  if (!value || value.value === null || value.value === undefined || value.value === "") return "—";
  if (typeof value.value === "string") return value.value;
  return JSON.stringify(value.value);
}

export function ThreadWork({
  objectId,
  followUpAt,
  followUpNote,
  tasks,
  commitments,
}: {
  objectId: string;
  followUpAt?: string | null;
  followUpNote?: string | null;
  tasks: Task[];
  commitments: Commitment[];
}) {
  const qc = useQueryClient();
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["object", objectId] });
    qc.invalidateQueries({ queryKey: ["audit", objectId] });
  };
  const users = useQuery({
    queryKey: ["assignable-users"],
    queryFn: () => apiGet<User[]>("/api/assignable-users"),
  });
  const [title, setTitle] = useState("");
  const [due, setDue] = useState("");
  const [assignee, setAssignee] = useState("");
  const [followDate, setFollowDate] = useState(followUpAt ? followUpAt.slice(0, 10) : "");
  const [followNote, setFollowNote] = useState(followUpNote || "");
  const [followOwner, setFollowOwner] = useState("");
  const [blockReason, setBlockReason] = useState<Record<string, string>>({});
  const [suggestions, setSuggestions] = useState<Suggestion[] | null>(null);
  const [historyField, setHistoryField] = useState("");
  const [error, setError] = useState<string | null>(null);

  const history = useQuery({
    queryKey: ["audit", objectId],
    queryFn: () => apiGet<{ items: AuditItem[] }>(`/api/objects/${objectId}/audit`),
  });

  function fail(err: unknown) {
    setError(err instanceof Error ? err.message : "Request failed");
  }

  const createTask = useMutation({
    mutationFn: () =>
      apiSend(`/api/objects/${objectId}/tasks`, "POST", {
        title,
        due_at: due ? new Date(`${due}T00:00:00`).toISOString() : null,
        assignee_id: assignee || null,
      }),
    onSuccess: () => {
      setTitle("");
      setDue("");
      setError(null);
      refresh();
    },
    onError: fail,
  });

  const patchTask = useMutation({
    mutationFn: (body: { taskId: string; payload: Record<string, unknown> }) =>
      apiSend(`/api/objects/${objectId}/tasks/${body.taskId}`, "PATCH", body.payload),
    onSuccess: () => {
      setError(null);
      refresh();
    },
    onError: fail,
  });

  const schedule = useMutation({
    mutationFn: () =>
      apiSend(`/api/objects/${objectId}/follow-up/schedule`, "POST", {
        follow_up_at: new Date(`${followDate}T00:00:00`).toISOString(),
        follow_up_note: followNote,
        follow_up_owner_id: followOwner || null,
      }),
    onSuccess: () => {
      setError(null);
      refresh();
    },
    onError: fail,
  });

  const promoteFollow = useMutation({
    mutationFn: (mode: "next_action" | "task") =>
      apiSend(`/api/objects/${objectId}/follow-up/promote`, "POST", { mode }),
    onSuccess: () => {
      setError(null);
      refresh();
    },
    onError: fail,
  });

  const suggest = useMutation({
    mutationFn: () =>
      apiSend<{ commitments: Suggestion[] }>(`/api/objects/${objectId}/commitments/extract`, "POST", {}),
    onSuccess: (data) => {
      setError(null);
      setSuggestions((data.commitments || []).map((row) => ({ ...row, keep: true })));
    },
    onError: fail,
  });

  const confirm = useMutation({
    mutationFn: () =>
      apiSend(`/api/objects/${objectId}/commitments/confirm`, "POST", {
        items: (suggestions || [])
          .filter((row) => row.keep && row.text.trim())
          .map((row) => ({
            party: row.party,
            text: row.text,
            due_at: row.due ? new Date(`${String(row.due).slice(0, 10)}T00:00:00`).toISOString() : null,
          })),
      }),
    onSuccess: () => {
      setSuggestions(null);
      setError(null);
      refresh();
    },
    onError: fail,
  });

  const fields = Array.from(new Set((history.data?.items || []).map((row) => row.field))).sort();
  const visibleHistory = (history.data?.items || []).filter(
    (row) => !historyField || row.field === historyField
  );

  return (
    <div className="space-y-4">
      {error && <p className="text-sm text-red-700">{error}</p>}

      <section className="rounded-lg border bg-white p-4">
        <h2 className="font-semibold">Follow-up</h2>
        <p className="mt-1 text-sm text-slate-600">
          {followUpAt
            ? `Scheduled ${followUpAt.slice(0, 10)}${followUpNote ? ` — ${followUpNote}` : ""}`
            : "No dated follow-up."}
        </p>
        <div className="mt-3 flex flex-wrap items-end gap-2 text-sm">
          <label className="flex flex-col gap-1">
            Date
            <input
              type="date"
              value={followDate}
              onChange={(e) => setFollowDate(e.target.value)}
              className="rounded border px-2 py-1"
            />
          </label>
          <label className="flex min-w-[12rem] flex-1 flex-col gap-1">
            Note
            <input
              value={followNote}
              onChange={(e) => setFollowNote(e.target.value)}
              className="rounded border px-2 py-1"
            />
          </label>
          <label className="flex flex-col gap-1">
            Owner
            <select
              value={followOwner}
              onChange={(e) => setFollowOwner(e.target.value)}
              className="rounded border px-2 py-1"
            >
              <option value="">Me</option>
              {(users.data || []).map((person) => (
                <option key={person.id} value={person.id}>
                  {person.full_name}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            disabled={!followDate || schedule.isPending}
            onClick={() => schedule.mutate()}
            className="rounded bg-slate-900 px-3 py-1.5 text-white disabled:opacity-50"
          >
            Save follow-up
          </button>
          <button
            type="button"
            disabled={!followUpAt || promoteFollow.isPending}
            onClick={() => promoteFollow.mutate("next_action")}
            className="rounded border px-3 py-1.5"
          >
            Make next action
          </button>
          <button
            type="button"
            disabled={!followUpAt || promoteFollow.isPending}
            onClick={() => promoteFollow.mutate("task")}
            className="rounded border px-3 py-1.5"
          >
            Convert to task
          </button>
        </div>
      </section>

      <section className="rounded-lg border bg-white p-4">
        <h2 className="font-semibold">Tasks</h2>
        <div className="mt-3 flex flex-wrap items-end gap-2 text-sm">
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="New task"
            className="min-w-[12rem] flex-1 rounded border px-2 py-1"
          />
          <input type="date" value={due} onChange={(e) => setDue(e.target.value)} className="rounded border px-2 py-1" />
          <select value={assignee} onChange={(e) => setAssignee(e.target.value)} className="rounded border px-2 py-1">
            <option value="">Unassigned</option>
            {(users.data || []).map((person) => (
              <option key={person.id} value={person.id}>
                {person.full_name}
              </option>
            ))}
          </select>
          <button
            type="button"
            disabled={!title.trim() || createTask.isPending}
            onClick={() => createTask.mutate()}
            className="rounded bg-slate-900 px-3 py-1.5 text-white disabled:opacity-50"
          >
            Add task
          </button>
        </div>
        <ul className="mt-3 space-y-2 text-sm">
          {tasks.map((task) => (
            <li key={task.id} className="rounded border border-slate-100 px-2 py-2">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <div>
                  <Link href={`/object/${task.id}`} className="font-medium text-blue-700 underline">
                    {task.code}
                  </Link>
                  {" — "}
                  {task.title}
                </div>
                <span className="text-slate-500">
                  {String(task.task_status || task.status || "").replace(/_/g, " ")}
                  {task.due_at ? ` · due ${String(task.due_at).slice(0, 10)}` : ""}
                  {task.blocked_reason ? ` · ${task.blocked_reason}` : ""}
                </span>
              </div>
              <div className="mt-2 flex flex-wrap gap-2">
                <button
                  type="button"
                  className="rounded border px-2 py-1"
                  onClick={() =>
                    patchTask.mutate({ taskId: task.id, payload: { task_status: "done" } })
                  }
                >
                  Complete
                </button>
                <button
                  type="button"
                  className="rounded border px-2 py-1"
                  onClick={() =>
                    patchTask.mutate({
                      taskId: task.id,
                      payload: {
                        task_status: "blocked",
                        blocked_reason: blockReason[task.id] || "Blocked",
                      },
                    })
                  }
                >
                  Block
                </button>
                <input
                  value={blockReason[task.id] || ""}
                  onChange={(e) => setBlockReason({ ...blockReason, [task.id]: e.target.value })}
                  placeholder="Block reason"
                  className="rounded border px-2 py-1"
                />
                <button
                  type="button"
                  className="rounded border px-2 py-1"
                  onClick={() => apiSend(`/api/objects/${objectId}/tasks/${task.id}/promote`, "POST").then(refresh).catch(fail)}
                >
                  Promote to next action
                </button>
              </div>
            </li>
          ))}
          {tasks.length === 0 && <li className="text-slate-500">None</li>}
        </ul>
      </section>

      <section className="rounded-lg border bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-semibold">Commitments</h2>
          <button
            type="button"
            onClick={() => suggest.mutate()}
            disabled={suggest.isPending}
            className="rounded border px-3 py-1 text-sm"
          >
            Suggest from thread
          </button>
        </div>
        {suggestions && (
          <div className="mt-3 space-y-2 rounded border border-amber-200 bg-amber-50 p-3 text-sm">
            <p className="font-medium">Suggested — confirm to save</p>
            {suggestions.length === 0 && <p className="text-slate-600">No promises found.</p>}
            {suggestions.map((row, index) => (
              <label key={index} className="flex items-start gap-2">
                <input
                  type="checkbox"
                  checked={row.keep !== false}
                  onChange={(e) => {
                    const next = suggestions.slice();
                    next[index] = { ...row, keep: e.target.checked };
                    setSuggestions(next);
                  }}
                />
                <span>
                  <span className="font-medium capitalize">{row.party}</span>: {row.text}
                  {row.due ? ` · ${String(row.due).slice(0, 10)}` : ""}
                </span>
              </label>
            ))}
            <button
              type="button"
              disabled={confirm.isPending || suggestions.every((row) => row.keep === false)}
              onClick={() => confirm.mutate()}
              className="rounded bg-slate-900 px-3 py-1.5 text-white disabled:opacity-50"
            >
              Confirm selected
            </button>
          </div>
        )}
        <ul className="mt-3 space-y-2 text-sm">
          {commitments.map((row) => (
            <li key={row.id} className="rounded border border-slate-100 px-2 py-1.5">
              <span className="font-medium capitalize">{row.party}</span>: {row.text}
              {row.due_at ? <span className="text-slate-500"> · by {String(row.due_at).slice(0, 10)}</span> : null}
            </li>
          ))}
          {commitments.length === 0 && <li className="text-slate-500">None</li>}
        </ul>
      </section>

      <section className="rounded-lg border bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-semibold">History</h2>
          <label className="text-sm text-slate-600">
            Field{" "}
            <select
              value={historyField}
              onChange={(e) => setHistoryField(e.target.value)}
              className="rounded border px-2 py-1"
            >
              <option value="">All</option>
              {fields.map((field) => (
                <option key={field} value={field}>
                  {field}
                </option>
              ))}
            </select>
          </label>
        </div>
        <ul className="mt-3 space-y-2 text-sm">
          {(visibleHistory).map((row) => (
            <li key={row.id} className="rounded border border-slate-100 px-2 py-1.5">
              <div className="text-slate-500">
                {row.changed_at ? new Date(row.changed_at).toLocaleString() : "—"}
                {" · "}
                {row.changed_by_name || "system"}
                {row.reason ? ` · ${row.reason}` : ""}
              </div>
              <div>
                <span className="font-medium">{row.field}</span>: {showValue(row.old_value)} → {showValue(row.new_value)}
              </div>
            </li>
          ))}
          {visibleHistory.length === 0 && <li className="text-slate-500">No history yet.</li>}
        </ul>
      </section>
    </div>
  );
}
