"use client";

import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { apiGet, apiSend } from "@/lib/api";

type Notification = {
  id: string;
  kind: string;
  title: string;
  body?: string | null;
  object_id?: string | null;
  is_read: boolean;
  created_at?: string | null;
};

type UnreadCount = { unread: number; critical_unread: number };

function isCritical(kind: string) {
  return kind.startsWith("critical");
}

export function NotificationsBell() {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const panelRef = useRef<HTMLDivElement>(null);

  const count = useQuery({
    queryKey: ["notifications-unread"],
    queryFn: () => apiGet<UnreadCount>("/api/notifications/unread-count"),
    refetchInterval: 60_000,
  });

  const list = useQuery({
    queryKey: ["notifications"],
    queryFn: () => apiGet<Notification[]>("/api/notifications"),
    enabled: open,
  });

  const markRead = useMutation({
    mutationFn: (ids: string[]) =>
      apiSend("/api/notifications/mark-read", "POST", { ids }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["notifications"] });
      qc.invalidateQueries({ queryKey: ["notifications-unread"] });
    },
  });

  const markAll = useMutation({
    mutationFn: () => apiSend("/api/notifications/mark-all-read", "POST", {}),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["notifications"] });
      qc.invalidateQueries({ queryKey: ["notifications-unread"] });
    },
  });

  useEffect(() => {
    if (!open) return;
    function onDoc(e: MouseEvent) {
      if (panelRef.current && !panelRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [open]);

  const unread = count.data?.unread ?? 0;
  const critical = count.data?.critical_unread ?? 0;

  return (
    <div className="relative" ref={panelRef}>
      <button
        type="button"
        className="relative rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-sm text-slate-700 hover:bg-slate-50"
        aria-label="Notifications"
        onClick={() => setOpen((v) => !v)}
      >
        Alerts
        {unread > 0 && (
          <span
            className={`ml-1.5 inline-flex min-w-[1.25rem] items-center justify-center rounded-full px-1 text-[10px] font-semibold text-white ${
              critical > 0 ? "bg-red-600" : "bg-slate-700"
            }`}
          >
            {unread > 99 ? "99+" : unread}
          </span>
        )}
      </button>
      {open && (
        <div className="absolute right-0 z-40 mt-2 w-[22rem] max-w-[90vw] rounded-lg border bg-white shadow-lg">
          <div className="flex items-center justify-between border-b px-3 py-2">
            <p className="text-sm font-medium text-slate-900">Notifications</p>
            <button
              type="button"
              className="text-xs text-blue-700 underline disabled:opacity-40"
              disabled={!unread || markAll.isPending}
              onClick={() => markAll.mutate()}
            >
              Mark all read
            </button>
          </div>
          <ul className="max-h-80 overflow-y-auto text-sm">
            {(list.data || []).length === 0 && (
              <li className="px-3 py-4 text-slate-500">No notifications yet.</li>
            )}
            {(list.data || []).map((n) => (
              <li
                key={n.id}
                className={`border-b px-3 py-2.5 last:border-0 ${
                  n.is_read ? "bg-white" : "bg-amber-50/60"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="font-medium text-slate-900">
                      {isCritical(n.kind) && (
                        <span className="mr-1 rounded bg-red-100 px-1 text-[10px] font-semibold uppercase text-red-800">
                          critical
                        </span>
                      )}
                      {n.title}
                    </p>
                    {n.body && (
                      <p className="mt-0.5 text-xs text-slate-600">{n.body}</p>
                    )}
                    {n.created_at && (
                      <p className="mt-1 text-[10px] text-slate-400">
                        {new Date(n.created_at).toLocaleString()}
                      </p>
                    )}
                  </div>
                  {!n.is_read && (
                    <button
                      type="button"
                      className="shrink-0 text-[10px] text-blue-700 underline"
                      onClick={() => markRead.mutate([n.id])}
                    >
                      Read
                    </button>
                  )}
                </div>
                {n.object_id && (
                  <Link
                    href={`/object/${n.object_id}`}
                    className="mt-1 inline-block text-xs text-blue-700 underline"
                    onClick={() => {
                      if (!n.is_read) markRead.mutate([n.id]);
                      setOpen(false);
                    }}
                  >
                    Open object
                  </Link>
                )}
              </li>
            ))}
          </ul>
          <p className="border-t px-3 py-2 text-[10px] text-slate-500">
            Exceptions only — daily digests and critical alerts.
          </p>
        </div>
      )}
    </div>
  );
}
