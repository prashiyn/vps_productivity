"use client";

import { useEffect, useState } from "react";

function humanize(key: string) {
  return key
    .replaceAll("_", " ")
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

function isIsoDate(value: string) {
  return /^\d{4}-\d{2}-\d{2}(T|$)/.test(value);
}

function toInputValue(value: unknown): string {
  if (value == null) return "";
  if (typeof value === "boolean") return value ? "true" : "false";
  if (Array.isArray(value)) return value.map((v) => String(v)).join("\n");
  if (typeof value === "object") return JSON.stringify(value, null, 2);
  if (typeof value === "string" && isIsoDate(value)) {
    const d = new Date(value);
    if (!Number.isNaN(d.getTime())) {
      const pad = (n: number) => String(n).padStart(2, "0");
      return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
    }
  }
  return String(value);
}

function renderValue(value: unknown) {
  if (value == null || value === "") {
    return <span className="text-slate-400">Not set</span>;
  }
  if (typeof value === "boolean") {
    return value ? "Yes" : "No";
  }
  if (typeof value === "number") {
    return value.toLocaleString("en-IN");
  }
  if (typeof value === "string") {
    if (isIsoDate(value)) {
      const parsed = new Date(value);
      if (!Number.isNaN(parsed.getTime())) return parsed.toLocaleString();
    }
    return <span className="whitespace-pre-wrap">{value}</span>;
  }
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="text-slate-400">None</span>;
    return (
      <ul className="list-disc space-y-1 pl-5">
        {value.map((item, index) => (
          <li key={index} className="whitespace-pre-wrap">
            {typeof item === "object" ? JSON.stringify(item) : String(item)}
          </li>
        ))}
      </ul>
    );
  }
  if (typeof value === "object") {
    return (
      <div className="space-y-2 border-l border-slate-200 pl-3">
        {Object.entries(value as Record<string, unknown>).map(([key, nested]) => (
          <div key={key}>
            <div className="text-slate-500">{humanize(key)}</div>
            <div>{renderValue(nested)}</div>
          </div>
        ))}
      </div>
    );
  }
  return String(value);
}

function fieldKind(
  key: string,
  value: unknown
): "bool" | "textarea" | "number" | "datetime" | "date" | "text" {
  if (typeof value === "boolean") return "bool";
  if (Array.isArray(value)) return "textarea";
  if (typeof value === "number") return "number";
  if (typeof value === "string" && isIsoDate(value)) {
    return value.length <= 10 ? "date" : "datetime";
  }
  if (
    key.includes("description") ||
    key.includes("requirements") ||
    key.includes("notes") ||
    key.includes("agenda") ||
    key.includes("minutes") ||
    key.includes("deviations") ||
    key.includes("problem")
  ) {
    return "textarea";
  }
  if (key.endsWith("_at") || key.includes("deadline") || key.startsWith("promised_")) {
    return "datetime";
  }
  if (key.includes("until") || key.endsWith("_date")) return "date";
  if (
    key.includes("value") ||
    key.includes("price") ||
    key.includes("days") ||
    key.includes("minutes") ||
    key.includes("amount")
  ) {
    return "number";
  }
  // Empty fields: prefer textarea for long-ish keys
  if (value == null && (key.includes("description") || key.includes("notes"))) {
    return "textarea";
  }
  return "text";
}

type Props = {
  details?: Record<string, unknown> | null;
  onSave?: (fields: Record<string, unknown>) => Promise<void> | void;
  saving?: boolean;
};

export function TypeDetails({ details, onSave, saving }: Props) {
  const entries = Object.entries(details || {}).filter(([key]) => key !== "object_id");
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Record<string, string>>({});

  useEffect(() => {
    if (editing) return;
    const next: Record<string, string> = {};
    for (const [key, value] of entries) {
      next[key] = toInputValue(value);
    }
    setDraft(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [details, editing]);

  function startEdit() {
    const next: Record<string, string> = {};
    for (const [key, value] of entries) {
      next[key] = toInputValue(value);
    }
    setDraft(next);
    setEditing(true);
  }

  function cancelEdit() {
    setEditing(false);
  }

  async function handleSave() {
    if (!onSave) return;
    const fields: Record<string, unknown> = {};
    for (const [key, original] of entries) {
      const kind = fieldKind(key, original);
      const raw = draft[key] ?? "";
      if (kind === "bool") {
        fields[key] = raw === "true";
      } else if (kind === "number") {
        fields[key] = raw.trim() === "" ? null : Number(raw);
      } else if (kind === "textarea" && (Array.isArray(original) || original == null)) {
        // Arrays (and empty array fields) saved as line list
        if (Array.isArray(original) || key.includes("tags") || key.includes("missing") || key.includes("parts") || key.includes("participants") || key.includes("decisions") || key.includes("leads") || key.includes("users")) {
          fields[key] = raw
            .split("\n")
            .map((line) => line.trim())
            .filter(Boolean);
        } else {
          fields[key] = raw;
        }
      } else if (kind === "datetime" || kind === "date") {
        fields[key] = raw.trim() === "" ? null : raw;
      } else {
        fields[key] = raw.trim() === "" ? null : raw;
      }
    }
    await onSave(fields);
    setEditing(false);
  }

  if (entries.length === 0) {
    return <p className="mt-2 text-sm text-slate-500">No type details yet.</p>;
  }

  return (
    <div className="mt-3">
      <div className="mb-3 flex items-center justify-between gap-2">
        {!editing ? (
          onSave ? (
            <button
              type="button"
              className="rounded border bg-white px-3 py-1 text-sm hover:bg-slate-50"
              onClick={startEdit}
            >
              Edit
            </button>
          ) : (
            <span />
          )
        ) : (
          <div className="flex gap-2">
            <button
              type="button"
              className="rounded border bg-white px-3 py-1 text-sm hover:bg-slate-50"
              disabled={saving}
              onClick={cancelEdit}
            >
              Cancel
            </button>
            <button
              type="button"
              className="rounded bg-slate-900 px-3 py-1 text-sm text-white disabled:opacity-50"
              disabled={saving}
              onClick={() => handleSave()}
            >
              Save
            </button>
          </div>
        )}
      </div>

      {!editing ? (
        <dl className="space-y-4 text-sm">
          {entries.map(([key, value]) => (
            <div key={key}>
              <dt className="font-medium text-slate-500">{humanize(key)}</dt>
              <dd className="mt-1 text-slate-800">{renderValue(value)}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <dl className="space-y-4 text-sm">
          {entries.map(([key, value]) => {
            const kind = fieldKind(key, value);
            return (
              <div key={key}>
                <dt className="font-medium text-slate-500">{humanize(key)}</dt>
                <dd className="mt-1">
                  {kind === "bool" ? (
                    <select
                      className="rounded border bg-white px-2 py-1"
                      value={draft[key] || "false"}
                      onChange={(e) =>
                        setDraft((current) => ({ ...current, [key]: e.target.value }))
                      }
                    >
                      <option value="true">Yes</option>
                      <option value="false">No</option>
                    </select>
                  ) : kind === "textarea" ? (
                    <textarea
                      className="w-full rounded border bg-white p-2 font-sans text-sm"
                      rows={4}
                      value={draft[key] || ""}
                      onChange={(e) =>
                        setDraft((current) => ({ ...current, [key]: e.target.value }))
                      }
                      placeholder={Array.isArray(value) ? "One item per line" : undefined}
                    />
                  ) : (
                    <input
                      className="w-full max-w-xl rounded border bg-white px-2 py-1"
                      type={
                        kind === "number"
                          ? "number"
                          : kind === "datetime"
                            ? "datetime-local"
                            : kind === "date"
                              ? "date"
                              : "text"
                      }
                      value={draft[key] || ""}
                      onChange={(e) =>
                        setDraft((current) => ({ ...current, [key]: e.target.value }))
                      }
                    />
                  )}
                </dd>
              </div>
            );
          })}
        </dl>
      )}
    </div>
  );
}
