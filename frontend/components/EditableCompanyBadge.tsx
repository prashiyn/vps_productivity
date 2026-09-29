"use client";

import { useEffect, useState } from "react";

type Props = {
  value: string;
  disabled?: boolean;
  onSave: (value: string) => Promise<void> | void;
};

/** Company badge with edit → text input → save. */
export function EditableCompanyBadge({ value, disabled, onSave }: Props) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!editing) setDraft(value);
  }, [value, editing]);

  const dirty = draft.trim() !== (value || "").trim();

  async function save() {
    if (!dirty) {
      setEditing(false);
      return;
    }
    setSaving(true);
    try {
      await onSave(draft.trim());
      setEditing(false);
    } finally {
      setSaving(false);
    }
  }

  if (editing) {
    return (
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        <input
          className="rounded-md border border-teal-300 bg-white px-2.5 py-1 text-sm font-semibold text-teal-900 outline-none ring-teal-500 focus:ring-1"
          value={draft}
          disabled={saving || disabled}
          autoFocus
          placeholder="Company name"
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              setDraft(value);
              setEditing(false);
            }
            if (e.key === "Enter") void save();
          }}
        />
        <button
          type="button"
          className="rounded p-1 text-emerald-700 hover:bg-emerald-50 disabled:opacity-40"
          title="Save"
          disabled={saving || disabled}
          onClick={() => void save()}
        >
          <CheckIcon />
        </button>
        <button
          type="button"
          className="rounded p-1 text-slate-400 hover:bg-slate-100"
          title="Cancel"
          disabled={saving}
          onClick={() => {
            setDraft(value);
            setEditing(false);
          }}
        >
          <XIcon />
        </button>
      </div>
    );
  }

  return (
    <div className="mt-2 flex flex-wrap items-center gap-1.5">
      <span
        className="inline-flex items-center rounded-md bg-teal-100 px-2.5 py-1 text-sm font-semibold text-teal-900 ring-1 ring-inset ring-teal-600/20"
        title={value || "No company set"}
      >
        {value || "No company"}
      </span>
      <button
        type="button"
        className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 disabled:opacity-40"
        title="Edit company"
        disabled={disabled}
        onClick={() => {
          setDraft(value);
          setEditing(true);
        }}
      >
        <PencilIcon />
      </button>
    </div>
  );
}

function PencilIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M12 20h9" />
      <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" />
    </svg>
  );
}

function CheckIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
      <path d="M20 6 9 17l-5-5" />
    </svg>
  );
}

function XIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M18 6 6 18M6 6l12 12" />
    </svg>
  );
}
