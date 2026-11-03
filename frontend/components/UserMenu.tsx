"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { apiSend } from "@/lib/api";
import { useMe } from "@/lib/auth";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

function initial(name?: string, email?: string) {
  const source = (name || email || "?").trim();
  return source.charAt(0).toUpperCase() || "?";
}

export function UserMenu() {
  const { data: me, isLoading } = useMe();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [pictureFailed, setPictureFailed] = useState(false);
  const panelRef = useRef<HTMLDivElement>(null);
  const signedIn = Boolean(me?.authenticated);
  const picture = signedIn && me?.picture && !pictureFailed ? me.picture : "";

  useEffect(() => {
    setPictureFailed(false);
  }, [me?.picture]);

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

  if (isLoading) {
    return <span className="inline-block h-8 w-8 rounded-full bg-slate-100" aria-hidden />;
  }

  if (!signedIn) {
    return (
      <a
        href={`${API}/api/auth/login`}
        className="rounded-md bg-slate-900 px-3 py-1.5 text-sm text-white"
      >
        Sign in
      </a>
    );
  }

  const label = me?.name || me?.email || "Account";

  return (
    <div className="relative" ref={panelRef}>
      <button
        type="button"
        className="flex h-8 w-8 items-center justify-center overflow-hidden rounded-full bg-slate-900 text-sm font-medium text-white"
        aria-label={label}
        title={label}
        onClick={() => setOpen((value) => !value)}
      >
        {picture ? (
          <img
            src={picture}
            alt=""
            referrerPolicy="no-referrer"
            className="h-full w-full object-cover"
            onError={() => setPictureFailed(true)}
          />
        ) : (
          initial(me?.name, me?.email)
        )}
      </button>
      {open && (
        <div className="absolute right-0 z-20 mt-2 w-56 rounded-md border bg-white p-3 text-sm shadow-lg">
          <div className="font-medium text-slate-900">{me?.name || "Signed in"}</div>
          {me?.email && <div className="truncate text-slate-500">{me.email}</div>}
          <button
            type="button"
            className="mt-3 w-full rounded border px-2 py-1 text-left text-slate-700 hover:bg-slate-50"
            onClick={async () => {
              await apiSend("/api/auth/logout", "POST", {});
              setOpen(false);
              await qc.invalidateQueries({ queryKey: ["me"] });
              window.location.href = "/";
            }}
          >
            Sign out
          </button>
        </div>
      )}
    </div>
  );
}
