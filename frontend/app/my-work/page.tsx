"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api";
import { objectDetailHref } from "@/lib/nav";
import {
  appendFilterParams,
  filterQueryKey,
  useGlobalFilters,
} from "@/lib/globalFilters";

type BO = {
  id: string;
  code: string;
  title: string;
  due_at?: string;
  next_action?: string;
  classification_category?: string;
  object_type?: string;
};
type Bucket = { overdue: BO[]; today: BO[]; this_week: BO[]; waiting: BO[]; new: BO[] };

function Section({ title, items }: { title: string; items: BO[] }) {
  return (
    <section className="rounded-lg border bg-white p-4">
      <h2 className="font-semibold">
        {title} <span className="text-slate-500">({items.length})</span>
      </h2>
      <ul className="mt-2 space-y-2 text-sm">
        {items.map((i) => (
          <li key={i.id} className="flex justify-between gap-2">
            <Link href={objectDetailHref(i.id, { from: "my-work" })} className="text-blue-700 underline">
              {i.code}
              {i.classification_category
                ? ` · ${i.classification_category.replaceAll("_", " ")}`
                : ""}
              {" — "}
              {i.title}
            </Link>
            <span className="text-slate-500">{i.next_action}</span>
          </li>
        ))}
        {items.length === 0 && <li className="text-slate-400">None</li>}
      </ul>
    </section>
  );
}

export default function MyWorkPage() {
  const { filters } = useGlobalFilters();
  const filterKey = filterQueryKey(filters);
  const { data, isLoading, error } = useQuery({
    queryKey: ["my-work", filterKey],
    queryFn: () => {
      const params = new URLSearchParams();
      appendFilterParams(params, filters);
      const qs = params.toString();
      return apiGet<Bucket>(`/api/my-work${qs ? `?${qs}` : ""}`);
    },
  });
  if (isLoading) return <p>Loading…</p>;
  if (error || !data) return <p className="text-red-600">Sign in required.</p>;
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">My Work</h1>
      <Section title="Overdue" items={data.overdue} />
      <Section title="Today" items={data.today} />
      <Section title="This week" items={data.this_week} />
      <Section title="Waiting" items={data.waiting} />
      <Section title="New" items={data.new} />
    </div>
  );
}
