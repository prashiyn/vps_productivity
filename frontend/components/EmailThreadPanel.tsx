"use client";

import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiDownload, apiGet, apiOpenBlob } from "@/lib/api";

export type EmailAttachment = {
  filename?: string | null;
  mime?: string | null;
  document_id?: string | null;
  gmail_attachment_id?: string | null;
};

export type EmailMessage = {
  raw_email_id: string;
  subject?: string | null;
  from_email?: string | null;
  to_emails?: string[];
  cc_emails?: string[];
  received_at?: string | null;
  body_text?: string | null;
  body_html?: string | null;
  mailboxes?: string[];
  attachments?: EmailAttachment[];
  live?: boolean;
  error?: string | null;
};

const URL_RE =
  /\bhttps?:\/\/[^\s<>\[\]()"']+|(?:&lt;|<)(https?:\/\/[^>\s]+)(?:>|&gt;)/gi;

function localPart(m: string) {
  return m.includes("@") ? m.split("@")[0] : m;
}

function Spinner({ label = "Loading from Gmail…" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 py-6 text-sm text-slate-600">
      <span
        className="inline-block h-4 w-4 animate-spin rounded-full border-2 border-slate-300 border-t-slate-800"
        aria-hidden
      />
      <span>{label}</span>
    </div>
  );
}

/** Make anchors open in a new tab so sandboxed iframe can navigate via popups. */
function prepareEmailHtml(html: string): string {
  let out = html;
  if (!/<\s*base\b/i.test(out)) {
    out = `<base target="_blank" rel="noopener noreferrer">${out}`;
  }
  out = out.replace(/<\s*a\b([^>]*)>/gi, (full, attrs: string) => {
    let next = attrs;
    if (!/\btarget\s*=/i.test(next)) {
      next += ' target="_blank"';
    }
    if (!/\brel\s*=/i.test(next)) {
      next += ' rel="noopener noreferrer"';
    }
    return `<a${next}>`;
  });
  return out;
}

/** Turn plain URLs / <url> markers into clickable anchors. */
function linkifyText(text: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  let last = 0;
  const re = new RegExp(URL_RE.source, "gi");
  let match: RegExpExecArray | null;
  let key = 0;
  while ((match = re.exec(text)) !== null) {
    const start = match.index;
    if (start > last) {
      nodes.push(text.slice(last, start));
    }
    const raw = match[0];
    const href = (match[1] || raw.replace(/^<|>$/g, "").replace(/^&lt;|&gt;$/g, "")).replace(
      /[),.]+$/,
      ""
    );
    const display = raw;
    nodes.push(
      <a
        key={`u-${key++}`}
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        className="break-all text-blue-700 underline"
      >
        {display}
      </a>
    );
    last = start + raw.length;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes.length ? nodes : [text];
}

function AttachmentActions({
  att,
  rawEmailId,
}: {
  att: EmailAttachment;
  rawEmailId: string;
}) {
  const [busy, setBusy] = useState(false);
  const name = att.filename || "attachment";
  const docId = att.document_id;
  const gmailAttId = att.gmail_attachment_id;

  let path: string | null = null;
  if (docId) {
    path = `/api/documents/${docId}/download`;
  } else if (gmailAttId) {
    const q = new URLSearchParams({
      attachment_id: gmailAttId,
      filename: name,
    });
    path = `/api/emails/${rawEmailId}/live-attachment?${q.toString()}`;
  }

  if (!path) {
    return <span className="text-slate-500">{name}</span>;
  }

  const canPreview =
    (att.mime || "").startsWith("image/") ||
    (att.mime || "") === "application/pdf" ||
    name.toLowerCase().endsWith(".pdf");

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      alert(e instanceof Error ? e.message : "Failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <span className="text-slate-800">{name}</span>
      {canPreview && (
        <button
          type="button"
          className="text-xs text-blue-700 underline disabled:opacity-50"
          disabled={busy}
          onClick={() => run(() => apiOpenBlob(path!))}
        >
          Open
        </button>
      )}
      <button
        type="button"
        className="text-xs text-blue-700 underline disabled:opacity-50"
        disabled={busy}
        onClick={() => run(() => apiDownload(path!, name))}
      >
        Download
      </button>
    </span>
  );
}

function EmailBody({ message }: { message: EmailMessage }) {
  const hasHtml = Boolean(message.body_html?.trim());
  const hasText = Boolean(message.body_text?.trim());
  const [mode, setMode] = useState<"text" | "html">(hasHtml ? "html" : "text");
  const htmlDoc = useMemo(
    () => (hasHtml ? prepareEmailHtml(message.body_html || "") : ""),
    [hasHtml, message.body_html]
  );

  return (
    <div className="mt-3">
      {hasHtml && hasText && (
        <div className="mb-2 flex gap-2 text-xs">
          <button
            type="button"
            className={`rounded border px-2 py-0.5 ${mode === "html" ? "bg-slate-900 text-white" : "bg-white"}`}
            onClick={() => setMode("html")}
          >
            HTML
          </button>
          <button
            type="button"
            className={`rounded border px-2 py-0.5 ${mode === "text" ? "bg-slate-900 text-white" : "bg-white"}`}
            onClick={() => setMode("text")}
          >
            Text
          </button>
        </div>
      )}
      {mode === "html" && hasHtml ? (
        <iframe
          title="Email HTML"
          sandbox="allow-popups allow-popups-to-escape-sandbox allow-top-navigation-by-user-activation"
          referrerPolicy="no-referrer"
          srcDoc={htmlDoc}
          className="h-[28rem] w-full rounded border bg-white"
        />
      ) : (
        <pre className="max-h-[28rem] overflow-auto whitespace-pre-wrap break-words font-sans text-sm leading-relaxed text-slate-800">
          {hasText
            ? linkifyText(message.body_text || "")
            : hasHtml
              ? "(HTML had no extractable text — switch to HTML)"
              : "(no body)"}
        </pre>
      )}
    </div>
  );
}

function formatRecipients(emails: string[] | undefined | null): string {
  const list = (emails || []).filter(Boolean);
  return list.length ? list.join(", ") : "—";
}

function MessageDetails({ message }: { message: EmailMessage }) {
  const atts = message.attachments || [];
  const to = message.to_emails || [];
  const cc = message.cc_emails || [];
  return (
    <div className="space-y-3 px-4 py-3">
      {message.error && (
        <p className="rounded border border-amber-200 bg-amber-50 px-2 py-1 text-xs text-amber-900">
          Showing stored copy — {message.error}
        </p>
      )}
      {message.live === true && (
        <p className="text-xs text-emerald-700">Live from Gmail</p>
      )}
      <div className="space-y-1 text-sm text-slate-600">
        <div>
          <span className="font-medium text-slate-500">From</span>{" "}
          <span className="break-all">{message.from_email || "—"}</span>
        </div>
        <div>
          <span className="font-medium text-slate-500">To</span>{" "}
          <span className="break-all">{formatRecipients(to)}</span>
        </div>
        {cc.length > 0 && (
          <div>
            <span className="font-medium text-slate-500">Cc</span>{" "}
            <span className="break-all">{formatRecipients(cc)}</span>
          </div>
        )}
        {(message.mailboxes || []).length > 0 && (
          <div>
            <span className="font-medium text-slate-500">Seen in</span>{" "}
            <span className="break-all">{(message.mailboxes || []).join(", ")}</span>
          </div>
        )}
      </div>
      {atts.length > 0 && (
        <div>
          <div className="text-xs font-medium uppercase tracking-wide text-slate-500">
            Attachments
          </div>
          <ul className="mt-1 space-y-1 text-sm">
            {atts.map((a, i) => (
              <li key={`${a.document_id || a.gmail_attachment_id || a.filename}-${i}`}>
                <AttachmentActions att={a} rawEmailId={message.raw_email_id} />
              </li>
            ))}
          </ul>
        </div>
      )}
      <div>
        <div className="text-xs font-medium uppercase tracking-wide text-slate-500">
          Message
        </div>
        <EmailBody
          key={`${message.raw_email_id}-${message.live ? "live" : "stored"}-${(message.body_html || "").length}`}
          message={message}
        />
      </div>
    </div>
  );
}

export function EmailMessageCard({
  message,
  defaultOpen = false,
  fetchLive = false,
  highlighted = false,
}: {
  message: EmailMessage;
  defaultOpen?: boolean;
  /** When true, opening the card re-fetches body/attachments from Gmail. */
  fetchLive?: boolean;
  highlighted?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);

  useEffect(() => {
    if (highlighted) setOpen(true);
  }, [highlighted]);
  const live = useQuery({
    queryKey: ["email-live", message.raw_email_id],
    queryFn: () => apiGet<EmailMessage>(`/api/emails/${message.raw_email_id}/live`),
    enabled: fetchLive && open,
    staleTime: 60_000,
  });

  const display = (fetchLive && live.data) || message;
  const inbox = (display.mailboxes || message.mailboxes || [])
    .map(localPart)
    .filter(Boolean)
    .join(", ");
  const atts = display.attachments || message.attachments || [];
  const toSummary = (display.to_emails || message.to_emails || [])
    .filter(Boolean)
    .join(", ");
  const loading = fetchLive && open && live.isFetching && !live.data;

  return (
    <article
      id={`email-${message.raw_email_id}`}
      className={`rounded-lg border bg-white scroll-mt-20 ${
        highlighted ? "border-sky-400 ring-2 ring-sky-200" : ""
      }`}
    >
      <button
        type="button"
        className="flex w-full items-start justify-between gap-3 px-4 py-3 text-left hover:bg-slate-50"
        onClick={() => setOpen((v) => !v)}
      >
        <div className="min-w-0">
          <div className="truncate font-medium text-slate-900">
            {display.subject || message.subject || "(no subject)"}
          </div>
          <div className="mt-0.5 truncate text-xs text-slate-600">
            {display.from_email || message.from_email || "—"}
            {toSummary ? ` → ${toSummary}` : ""}
            {(display.received_at || message.received_at)
              ? ` · ${new Date(display.received_at || message.received_at!).toLocaleString()}`
              : ""}
            {inbox ? ` · ${inbox}` : ""}
            {atts.length ? ` · ${atts.length} attachment${atts.length === 1 ? "" : "s"}` : ""}
          </div>
        </div>
        <span className="shrink-0 text-xs text-slate-500">{open ? "Hide" : "Show"}</span>
      </button>
      {open && (
        <div className="border-t">
          {loading ? (
            <div className="px-4">
              <Spinner />
            </div>
          ) : (
            <>
              {fetchLive && live.isError && !live.data && (
                <p className="px-4 pt-3 text-sm text-red-600">
                  Could not load from Gmail — showing stored copy.
                </p>
              )}
              <MessageDetails message={display} />
            </>
          )}
        </div>
      )}
    </article>
  );
}

export function EmailThreadPanel({
  objectId,
  title = "Email chain",
  focusRawEmailId,
  onFocusConsumed,
}: {
  objectId: string;
  title?: string;
  /** When set, expand the panel and open/scroll to that message. */
  focusRawEmailId?: string | null;
  onFocusConsumed?: () => void;
}) {
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    if (focusRawEmailId) setExpanded(true);
  }, [focusRawEmailId]);

  const live = useQuery({
    queryKey: ["object-emails-live", objectId],
    queryFn: () =>
      apiGet<{ messages: EmailMessage[]; count: number; live_count?: number }>(
        `/api/objects/${objectId}/emails/live`
      ),
    enabled: expanded,
    staleTime: 60_000,
  });

  const messages = live.data?.messages || [];
  const count = live.data?.count;

  useEffect(() => {
    if (!focusRawEmailId || !live.data) return;
    const el = document.getElementById(`email-${focusRawEmailId}`);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "start" });
      onFocusConsumed?.();
    }
  }, [focusRawEmailId, live.data, onFocusConsumed]);

  return (
    <section id="email-thread-panel" className="rounded-lg border bg-white scroll-mt-16">
      <button
        type="button"
        className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left hover:bg-slate-50"
        onClick={() => setExpanded((v) => !v)}
      >
        <div>
          <h2 className="font-semibold">{title}</h2>
          <p className="text-xs text-slate-500">
            {expanded && count != null
              ? `${count} message${count === 1 ? "" : "s"} · live from Gmail`
              : "Click Show to load from Gmail"}
          </p>
        </div>
        <span className="text-sm text-slate-600">{expanded ? "Hide" : "Show"}</span>
      </button>
      {expanded && (
        <div className="border-t px-4 py-3">
          {live.isFetching && !live.data && <Spinner />}
          {live.isError && (
            <p className="text-sm text-red-600">
              {live.error instanceof Error
                ? live.error.message
                : "Failed to load email chain from Gmail"}
            </p>
          )}
          {live.data && messages.length === 0 && (
            <p className="text-sm text-slate-500">No emails linked yet.</p>
          )}
          {messages.length > 0 && (
            <div className="space-y-2">
              {messages.map((m) => (
                <EmailMessageCard
                  key={m.raw_email_id}
                  message={m}
                  defaultOpen={false}
                  highlighted={focusRawEmailId === m.raw_email_id}
                />
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
