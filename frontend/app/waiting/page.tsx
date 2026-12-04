"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api";

type Row = {
  id: string;
  code: string;
  title: string;
  status: string;
  owner_name?: string | null;
  days_waiting: number;
  last_activity_at?: string | null;
  waiting_on: string;
};

type Payload = {
  external: Row[];
  internal: Row[];
  items: Row[];
};

const TITLES: Record<string, string> = {
  external: "Waiting on customers",
  internal: "Waiting internal",
  supplier: "Waiting on suppliers",
};

function Register() {
  const params = useSearchParams();
  const direction = params.get("direction") || "";
  const data = useQuery({
    queryKey: ["waiting", direction],
    queryFn: () => apiGet<Payload>(`/api/waiting${direction ? `?direction=${direction}` : ""}`),
  });

  if (data.isLoading) return <p>Loading…</p>;
  if (data.error || !data.data) return <p className="text-red-600">Sign in required.</p>;

  const groups = direction
    ? [{ title: TITLES[direction] || "Waiting", rows: data.data.items }]
    : [
        { title: "Waiting on customers", rows: data.data.external },
        { title: "Waiting internal", rows: data.data.internal },
      ];

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Waiting register</h1>
      <p className="text-sm text-slate-600">
        Days waiting use the same Admin threshold as at-risk. Counts match Control Tower.
      </p>
      {groups.map((group) => (
        <section key={group.title} className="rounded-lg border bg-white p-4">
          <h2 className="font-semibold">
            {group.title} <span className="font-normal text-slate-500">({group.rows.length})</span>
          </h2>
          <table className="mt-3 min-w-full text-left text-sm">
            <thead className="text-xs uppercase text-slate-500">
              <tr>
                <th className="px-2 py-2">Id</th>
                <th className="px-2 py-2">Title</th>
                <th className="px-2 py-2">Owner</th>
                <th className="px-2 py-2">Days</th>
                <th className="px-2 py-2">Waiting on</th>
                <th className="px-2 py-2">Last activity</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {group.rows.map((row) => (
                <tr key={row.id}>
                  <td className="px-2 py-2">
                    <Link href={`/object/${row.id}`} className="text-blue-700 underline">
                      {row.code}
                    </Link>
                  </td>
                  <td className="px-2 py-2">{row.title}</td>
                  <td className="px-2 py-2">{row.owner_name || "Unowned"}</td>
                  <td className="px-2 py-2">{row.days_waiting}</td>
                  <td className="px-2 py-2 capitalize">{row.waiting_on}</td>
                  <td className="px-2 py-2 text-slate-600">
                    {row.last_activity_at ? new Date(row.last_activity_at).toLocaleDateString() : "—"}
                  </td>
                </tr>
              ))}
              {group.rows.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-2 py-4 text-slate-400">
                    None
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </section>
      ))}
    </div>
  );
}

export default function WaitingPage() {
  return (
    <Suspense fallback={<p>Loading…</p>}>
      <Register />
    </Suspense>
  );
}
