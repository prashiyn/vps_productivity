"use client";

import Link from "next/link";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api";
import { categoryLabel } from "@/lib/categories";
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
  follow_up_at?: string;
  follow_up_note?: string;
  next_action?: string;
  classification_category?: string;
  object_type?: string;
  status?: string;
  priority?: string;
  party_company?: string;
  entity_name?: string;
  latest_email_at?: string;
};

type Bucket = {
  overdue: BO[];
  today: BO[];
  this_week: BO[];
  waiting: BO[];
  new: BO[];
  tasks_assigned: BO[];
  follow_ups: BO[];
  items: BO[];
  categories: string[];
};

function formatDue(due?: string) {
  if (!due) return "—";
  const d = new Date(due);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

function dueClass(due?: string) {
  if (!due) return "text-slate-600";
  const d = new Date(due);
  if (Number.isNaN(d.getTime())) return "text-slate-600";
  const now = new Date();
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const end = new Date(start);
  end.setDate(end.getDate() + 1);
  if (d < start) return "font-medium text-red-700";
  if (d >= start && d < end) return "font-medium text-orange-700";
  return "text-slate-600";
}

function Section({
  title,
  items,
  emphasis,
  when = "due",
}: {
  title: string;
  items: BO[];
  emphasis?: "overdue" | "today";
  when?: "due" | "follow_up";
}) {
  const border =
    emphasis === "overdue"
      ? "border-red-300 bg-red-50/40"
      : emphasis === "today"
        ? "border-amber-300 bg-amber-50/40"
        : "border-slate-200 bg-white";
  const heading =
    emphasis === "overdue"
      ? "text-red-800"
      : emphasis === "today"
        ? "text-amber-900"
        : "text-slate-900";

  return (
    <section className={`rounded-lg border p-4 ${border}`}>
      <h2 className={`font-semibold ${heading}`}>
        {title} <span className="font-normal text-slate-500">({items.length})</span>
      </h2>
      <ul className="mt-3 space-y-3 text-sm">
        {items.map((i) => (
          <li
            key={i.id}
            className="flex flex-col gap-2 border-b border-slate-100 pb-3 last:border-0 last:pb-0 sm:flex-row sm:items-start sm:justify-between"
          >
            <div className="min-w-0">
              <Link
                href={objectDetailHref(i.id, { from: "my-work" })}
                className="font-medium text-blue-700 underline"
              >
                {i.code}
                {i.classification_category
                  ? ` · ${categoryLabel(i.classification_category)}`
                  : ""}
                {" — "}
                {i.title}
              </Link>
              <div className="mt-0.5 text-slate-600">
                <span className={dueClass(when === "follow_up" ? i.follow_up_at : i.due_at)}>
                  {when === "follow_up" ? "Follow up" : "Due"}{" "}
                  {formatDue(when === "follow_up" ? i.follow_up_at : i.due_at)}
                </span>
                {when === "follow_up" && i.follow_up_note ? ` · ${i.follow_up_note}` : ""}
                {i.next_action ? ` · ${i.next_action}` : ""}
              </div>
            </div>
            <div className="flex shrink-0 flex-wrap gap-2">
              <Link
                href={objectDetailHref(i.id, { from: "my-work" })}
                className="rounded border bg-white px-2 py-1 text-xs text-slate-700 hover:border-slate-400"
              >
                Open
              </Link>
              <Link
                href={objectDetailHref(i.id, { from: "my-work", enrich: "call" })}
                className="rounded border bg-white px-2 py-1 text-xs text-slate-700 hover:border-slate-400"
              >
                Log a call
              </Link>
            </div>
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
  const [category, setCategory] = useState<string>("");

  const { data, isLoading, error } = useQuery({
    queryKey: ["my-work", filterKey, category],
    queryFn: () => {
      const params = new URLSearchParams();
      appendFilterParams(params, filters);
      if (category) params.set("category", category);
      const qs = params.toString();
      return apiGet<Bucket>(`/api/my-work${qs ? `?${qs}` : ""}`);
    },
  });

  if (isLoading) return <p>Loading…</p>;
  if (error || !data) return <p className="text-red-600">Sign in required.</p>;

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">My Work</h1>
      <p className="text-sm text-slate-600">
        Items you own, are next-action owner for, or have tasks assigned to you.
      </p>

      <Section title="Overdue" items={data.overdue} emphasis="overdue" />
      <Section title="Today" items={data.today} emphasis="today" />
      <Section title="This week" items={data.this_week} />
      <Section title="Waiting" items={data.waiting} />
      <Section title="New" items={data.new} />
      <Section title="Tasks assigned to me" items={data.tasks_assigned || []} />
      <Section title="Follow-ups" items={data.follow_ups || []} when="follow_up" />

      <section className="rounded-lg border bg-white p-4">
        <h2 className="font-semibold">
          Work list{" "}
          <span className="font-normal text-slate-500">({(data.items || []).length})</span>
        </h2>
        <div className="mt-3 flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setCategory("")}
            className={`rounded border px-2.5 py-1 text-xs ${
              !category ? "border-slate-900 bg-slate-900 text-white" : "bg-white text-slate-700"
            }`}
          >
            All
          </button>
          {(data.categories || []).map((c) => (
            <button
              key={c}
              type="button"
              onClick={() => setCategory(c)}
              className={`rounded border px-2.5 py-1 text-xs ${
                category === c
                  ? "border-slate-900 bg-slate-900 text-white"
                  : "bg-white text-slate-700"
              }`}
            >
              {categoryLabel(c)}
            </button>
          ))}
        </div>
        <div className="mt-4 overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="border-b text-xs uppercase text-slate-500">
              <tr>
                <th className="px-2 py-2 font-medium">Id</th>
                <th className="px-2 py-2 font-medium">Category</th>
                <th className="px-2 py-2 font-medium">Title</th>
                <th className="px-2 py-2 font-medium">Company</th>
                <th className="px-2 py-2 font-medium">Status</th>
                <th className="px-2 py-2 font-medium">Priority</th>
                <th className="px-2 py-2 font-medium">Next</th>
                <th className="px-2 py-2 font-medium">Due</th>
                <th className="px-2 py-2 font-medium">Last email</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {(data.items || []).map((i) => (
                <tr key={i.id} className="hover:bg-slate-50">
                  <td className="px-2 py-2 whitespace-nowrap">
                    <Link
                      href={objectDetailHref(i.id, { from: "my-work" })}
                      className="text-blue-700 underline"
                    >
                      {i.code}
                    </Link>
                  </td>
                  <td className="px-2 py-2 whitespace-nowrap">
                    {categoryLabel(i.classification_category || i.object_type)}
                  </td>
                  <td className="px-2 py-2 max-w-xs truncate">{i.title}</td>
                  <td className="px-2 py-2 whitespace-nowrap">
                    {i.party_company || i.entity_name || "—"}
                  </td>
                  <td className="px-2 py-2 capitalize whitespace-nowrap">
                    {(i.status || "").replace(/_/g, " ")}
                  </td>
                  <td className="px-2 py-2 capitalize whitespace-nowrap">{i.priority || "—"}</td>
                  <td className="px-2 py-2 max-w-[12rem] truncate">{i.next_action || "—"}</td>
                  <td className={`px-2 py-2 whitespace-nowrap ${dueClass(i.due_at)}`}>
                    {formatDue(i.due_at)}
                  </td>
                  <td className="px-2 py-2 whitespace-nowrap text-slate-600">
                    {i.latest_email_at
                      ? new Date(i.latest_email_at).toLocaleDateString("en-IN", {
                          day: "numeric",
                          month: "short",
                        })
                      : "—"}
                  </td>
                </tr>
              ))}
              {(data.items || []).length === 0 && (
                <tr>
                  <td colSpan={9} className="px-2 py-6 text-center text-slate-400">
                    No items match.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
