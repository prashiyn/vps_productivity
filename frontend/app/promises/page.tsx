"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api";

type Row = {
  id: string;
  object_id: string;
  code: string;
  title: string;
  party: string;
  text: string;
  due_at?: string | null;
  status: string;
};

function Table({ title, rows }: { title: string; rows: Row[] }) {
  return (
    <section className="rounded-lg border bg-white p-4">
      <h2 className="font-semibold">
        {title} <span className="font-normal text-slate-500">({rows.length})</span>
      </h2>
      <ul className="mt-3 space-y-2 text-sm">
        {rows.map((row) => (
          <li key={row.id} className="rounded border border-slate-100 px-2 py-2">
            <Link href={`/object/${row.object_id}`} className="font-medium text-blue-700 underline">
              {row.code}
            </Link>
            <span className="text-slate-500"> · {row.title}</span>
            <div>
              <span className="capitalize">{row.party}</span>: {row.text}
              {row.due_at ? ` · due ${row.due_at.slice(0, 10)}` : ""}
            </div>
          </li>
        ))}
        {rows.length === 0 && <li className="text-slate-500">None open.</li>}
      </ul>
    </section>
  );
}

export default function PromisesPage() {
  const data = useQuery({
    queryKey: ["promises"],
    queryFn: () => apiGet<{ ours: Row[]; theirs: Row[] }>("/api/promises"),
  });
  if (data.isLoading) return <p>Loading…</p>;
  if (data.error || !data.data) return <p className="text-red-600">Sign in required.</p>;
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Commitments</h1>
      <Table title="What did we promise?" rows={data.data.ours} />
      <Table title="What did they promise?" rows={data.data.theirs} />
    </div>
  );
}
