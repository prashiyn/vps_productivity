"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FormEvent, useEffect, useState } from "react";
import { apiGet, apiSend, getApiBase } from "@/lib/api";
import { useMe } from "@/lib/auth";

type AuthMethods = {
  google: boolean;
  password: boolean;
  allowed_domain?: string;
};

export default function SignInPage() {
  const router = useRouter();
  const qc = useQueryClient();
  const { data: me, isLoading: meLoading } = useMe();
  const [apiBase, setApiBase] = useState("http://localhost:8010");
  const [onLocalhost, setOnLocalhost] = useState(true);
  const methods = useQuery({
    queryKey: ["auth-methods"],
    queryFn: () => apiGet<AuthMethods>("/api/auth/methods"),
    retry: 1,
  });
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  useEffect(() => {
    setApiBase(getApiBase());
    const host = window.location.hostname;
    setOnLocalhost(host === "localhost" || host === "127.0.0.1");
  }, []);

  useEffect(() => {
    if (!meLoading && me?.authenticated) {
      router.replace("/");
    }
  }, [me, meLoading, router]);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setPending(true);
    try {
      await apiSend("/api/auth/password", "POST", {
        email: email.trim(),
        password,
      });
      await qc.invalidateQueries({ queryKey: ["me"] });
      router.replace("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign in failed");
    } finally {
      setPending(false);
    }
  }

  const googleLabel =
    methods.data?.google === false
      ? "Continue (local / workspace login)"
      : "Continue with Google";

  return (
    <div className="mx-auto flex min-h-[70vh] max-w-md flex-col justify-center px-4 py-10">
      <h1 className="text-2xl font-semibold text-slate-900">Sign in</h1>
      <p className="mt-1 text-sm text-slate-600">
        {onLocalhost
          ? "Use Google for your Workspace account, or email/password if an admin set one."
          : "On the LAN, sign in with the email and password set in Admin (Google requires localhost)."}
      </p>

      {methods.isError && (
        <p className="mt-3 rounded border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
          Cannot reach the API at <code className="text-xs">{apiBase}</code>. Open the
          UI via this machine&apos;s address (e.g. http://192.168.x.x:3010) and ensure
          port 8010 is reachable.
        </p>
      )}

      {onLocalhost && (
        <a
          href={`${apiBase}/api/auth/login`}
          className="mt-6 flex w-full items-center justify-center rounded bg-slate-900 px-3 py-2.5 text-sm text-white hover:bg-slate-800"
        >
          {googleLabel}
        </a>
      )}

      {onLocalhost && (
        <div className="my-4 flex items-center gap-2 text-xs text-slate-400">
          <span className="h-px flex-1 bg-slate-200" />
          or email / password
          <span className="h-px flex-1 bg-slate-200" />
        </div>
      )}

      <form
        className={`${onLocalhost ? "" : "mt-6 "}space-y-3 rounded-lg border bg-white p-4`}
        onSubmit={onSubmit}
      >
        <label className="block text-sm text-slate-700">
          Email
          <input
            type="email"
            autoComplete="username"
            className="mt-1 w-full rounded border px-3 py-2 text-sm"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
        </label>
        <label className="block text-sm text-slate-700">
          Password
          <input
            type="password"
            autoComplete="current-password"
            className="mt-1 w-full rounded border px-3 py-2 text-sm"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            minLength={8}
          />
        </label>
        {error && <p className="text-sm text-red-600">{error}</p>}
        <button
          type="submit"
          className="w-full rounded border px-3 py-2 text-sm text-slate-800 hover:bg-slate-50 disabled:opacity-50"
          disabled={pending || !email.trim() || password.length < 8}
        >
          {pending ? "Signing in…" : "Sign in with email"}
        </button>
      </form>

      <p className="mt-6 text-center text-sm text-slate-500">
        <Link href="/" className="underline">
          Back to home
        </Link>
      </p>
    </div>
  );
}
