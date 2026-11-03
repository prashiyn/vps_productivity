"use client";

import { useEffect, useRef, useState } from "react";

type Props = {
  /** ISO datetime or null */
  value?: string | null;
  disabled?: boolean;
  className?: string;
  /**
   * When true: pencil opens the date input; value is staged on blur/Enter
   * (not on every keystroke). No per-cell save checkmark.
   */
  staged?: boolean;
  onChange?: (isoOrNull: string | null) => void;
  onSave?: (isoOrNull: string | null) => Promise<void> | void;
};

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

function toDateParts(value?: string | null): { y: number; m: number; d: number } | null {
  if (!value) return null;
  const dt = new Date(value);
  if (Number.isNaN(dt.getTime())) return null;
  return { y: dt.getFullYear(), m: dt.getMonth() + 1, d: dt.getDate() };
}

/** Canonical YYYY-MM-DD for storage comparison. */
function toDateKey(value?: string | null): string {
  const p = toDateParts(value);
  if (!p) return "";
  return `${p.y}-${pad2(p.m)}-${pad2(p.d)}`;
}

/** Edit draft: dd/mm/yy (2-digit year for faster typing). */
function toEditDraft(value?: string | null): string {
  const p = toDateParts(value);
  if (!p) return "";
  return `${pad2(p.d)}/${pad2(p.m)}/${String(p.y).slice(-2)}`;
}

function displayDate(value?: string | null): string {
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleDateString();
}

function toIsoFromKey(dateKey: string): string | null {
  return dateKey ? `${dateKey}T00:00:00+00:00` : null;
}

function expandTwoDigitYear(y: number): number {
  // 26 → 2026 (current century shortcut).
  if (y >= 100) return y;
  return 2000 + y;
}

function validYmd(y: number, m: number, d: number): boolean {
  if (y < 1000 || m < 1 || m > 12 || d < 1 || d > 31) return false;
  const dt = new Date(y, m - 1, d);
  return dt.getFullYear() === y && dt.getMonth() === m - 1 && dt.getDate() === d;
}

/**
 * Auto-insert `/` while typing digits: 101026 → 10/10/26.
 * Also normalizes pasted values. Max 8 digits (ddmmyyyy).
 */
function maskDateInput(raw: string): string {
  const digits = raw.replace(/\D/g, "").slice(0, 8);
  if (digits.length <= 2) return digits;
  if (digits.length <= 4) return `${digits.slice(0, 2)}/${digits.slice(2)}`;
  return `${digits.slice(0, 2)}/${digits.slice(2, 4)}/${digits.slice(4)}`;
}

/**
 * Parse typed dates. Empty → clear.
 * Accepts: dd/mm/yy, dd/mm/yyyy, dd-mm-yy, yyyy-mm-dd, or digit-only ddmmyy.
 * YY expands to 20YY (26 → 2026).
 * Returns YYYY-MM-DD, "" for clear, or null if invalid/incomplete.
 */
function parseFlexibleDate(raw: string): string | null {
  const original = raw.trim();
  if (!original) return "";

  // Prefer ISO / yyyy-mm-dd when pasted (before digit-masking as dd/mm/yy).
  let m = /^(\d{4})[/.-](\d{1,2})[/.-](\d{1,2})$/.exec(original);
  if (m) {
    const y = Number(m[1]);
    const mo = Number(m[2]);
    const d = Number(m[3]);
    if (!validYmd(y, mo, d)) return null;
    return `${y}-${pad2(mo)}-${pad2(d)}`;
  }

  const t = maskDateInput(original);
  m = /^(\d{1,2})[/.-](\d{1,2})[/.-](\d{2}|\d{4})$/.exec(t);
  if (m) {
    const d = Number(m[1]);
    const mo = Number(m[2]);
    const y = expandTwoDigitYear(Number(m[3]));
    if (!validYmd(y, mo, d)) return null;
    return `${y}-${pad2(mo)}-${pad2(d)}`;
  }

  return null;
}

/** Text + edit icon → text date (dd/mm/yy). Immediate: save icons. Staged: blur/Enter. */
export function EditableDate({
  value,
  disabled,
  className = "",
  staged = false,
  onChange,
  onSave,
}: Props) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(toEditDraft(value));
  const [saving, setSaving] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const cancelBlurCommit = useRef(false);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!editing) {
      setDraft(toEditDraft(value));
      setLocalError(null);
    }
  }, [value, editing]);

  const currentKey = toDateKey(value);

  async function saveImmediate(dateKey: string) {
    if (!onSave) {
      setEditing(false);
      return;
    }
    setSaving(true);
    try {
      await onSave(toIsoFromKey(dateKey));
      setEditing(false);
      setLocalError(null);
    } finally {
      setSaving(false);
    }
  }

  function finishEdit(raw: string) {
    const parsed = parseFlexibleDate(raw);
    if (parsed === null) {
      // Incomplete / unparsable — keep editor open so the user can finish (e.g. year).
      setLocalError("Use dd/mm/yy (e.g. 10/10/26)");
      requestAnimationFrame(() => inputRef.current?.focus());
      return;
    }
    setLocalError(null);
    if (parsed !== currentKey) {
      if (staged) onChange?.(toIsoFromKey(parsed));
      else void saveImmediate(parsed);
    }
    setDraft(parsed ? toEditDraft(parsed) : "");
    setEditing(false);
  }

  if (!editing) {
    return (
      <span className={`inline-flex max-w-full items-center gap-1 ${className}`}>
        <span className="truncate whitespace-nowrap" title={displayDate(value)}>
          {displayDate(value)}
        </span>
        <button
          type="button"
          className="shrink-0 rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 disabled:opacity-40"
          title="Edit due date (dd/mm/yy)"
          disabled={disabled}
          onClick={() => {
            setDraft(toEditDraft(value));
            setLocalError(null);
            setEditing(true);
          }}
        >
          <PencilIcon />
        </button>
      </span>
    );
  }

  return (
    <span className={`inline-flex max-w-full flex-col items-stretch gap-0.5 ${className}`}>
      <span className="inline-flex items-center gap-1">
        <input
          ref={inputRef}
          type="text"
          inputMode="numeric"
          placeholder="dd/mm/yy"
          className="w-[7.5rem] min-w-[7.5rem] rounded border bg-white px-1.5 py-0.5 text-xs"
          value={draft}
          disabled={saving || disabled}
          autoFocus
          onChange={(e) => {
            setDraft(maskDateInput(e.target.value));
            if (localError) setLocalError(null);
          }}
          onBlur={(e) => {
            if (cancelBlurCommit.current) {
              cancelBlurCommit.current = false;
              setEditing(false);
              setLocalError(null);
              return;
            }
            finishEdit(e.currentTarget.value);
          }}
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              cancelBlurCommit.current = true;
              setDraft(toEditDraft(value));
              setLocalError(null);
              setEditing(false);
              return;
            }
            if (e.key === "Enter") {
              e.preventDefault();
              finishEdit((e.target as HTMLInputElement).value);
            }
          }}
        />
        {!staged && (
          <>
            <button
              type="button"
              className="shrink-0 rounded p-0.5 text-emerald-700 hover:bg-emerald-50 disabled:opacity-40"
              title="Save"
              disabled={saving || disabled}
              onClick={() => finishEdit(draft)}
            >
              <CheckIcon />
            </button>
            <button
              type="button"
              className="shrink-0 rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 disabled:opacity-40"
              title="Cancel"
              disabled={saving}
              onClick={() => {
                setDraft(toEditDraft(value));
                setLocalError(null);
                setEditing(false);
              }}
            >
              <XIcon />
            </button>
          </>
        )}
      </span>
      {localError && <span className="text-[10px] text-red-600">{localError}</span>}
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
