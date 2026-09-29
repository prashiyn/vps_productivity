"use client";

import { useEffect, useState } from "react";

type Option = { value: string; label: string };

type Props = {
  value: string;
  display: string;
  options: Option[];
  disabled?: boolean;
  className?: string;
  onSave: (value: string) => Promise<void> | void;
};

/** Text + edit icon → dropdown → save icon. Saves only on explicit Save. */
export function EditableSelect({
  value,
  display,
  options,
  disabled,
  className = "",
  onSave,
}: Props) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!editing) setDraft(value);
  }, [value, editing]);

  const dirty = draft !== value;

  async function save() {
    if (!dirty) {
      setEditing(false);
      return;
    }
    setSaving(true);
    try {
      await onSave(draft);
      setEditing(false);
    } finally {
      setSaving(false);
    }
  }

  if (!editing) {
    return (
      <span className={`inline-flex max-w-full items-center gap-1 ${className}`}>
        <span className="truncate capitalize" title={display}>
          {display || "—"}
        </span>
        <button
          type="button"
          className="shrink-0 rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 disabled:opacity-40"
          title="Edit"
          disabled={disabled}
          onClick={() => {
            setDraft(value);
            setEditing(true);
          }}
        >
          <PencilIcon />
        </button>
      </span>
    );
  }

  return (
    <span className={`inline-flex max-w-full items-center gap-1 ${className}`}>
      <select
        className="max-w-40 rounded border bg-white px-1 py-0.5 text-xs"
        value={draft}
        disabled={saving || disabled}
        autoFocus
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            setDraft(value);
            setEditing(false);
          }
          if (e.key === "Enter") void save();
        }}
      >
        {options.map((o) => (
          <option key={o.value || "__empty"} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
      <button
        type="button"
        className="shrink-0 rounded p-0.5 text-emerald-700 hover:bg-emerald-50 disabled:opacity-40"
        title={dirty ? "Save" : "Done"}
        disabled={saving || disabled}
        onClick={() => void save()}
      >
        <CheckIcon />
      </button>
      <button
        type="button"
        className="shrink-0 rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 disabled:opacity-40"
        title="Cancel"
        disabled={saving}
        onClick={() => {
          setDraft(value);
          setEditing(false);
        }}
      >
        <XIcon />
      </button>
    </span>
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
