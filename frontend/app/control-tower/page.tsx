"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api";

type CT = {
  overdue: number;
  due_today: number;
  due_this_week: number;
  new_rfqs: number;
  new_service: number;
  waiting_external: number;
  waiting_internal: number;
  unowned: number;
  at_risk: number;
  meetings_today: number;
  meetings_this_week: number;
  rfq_open: number;
  rfq_pipeline_value: number;
  service_open: number;
  service_critical: number;
  supplier_pending: number;
};

function Tile({ label, value, href }: { label: string; value: number | string; href: string }) {
  return (
    <Link href={href} className="rounded-lg border bg-white p-4 shadow-sm hover:border-slate-400">
      <div className="text-2xl font-semibold">{value}</div>
      <div className="text-sm text-slate-600">{label}</div>
    </Link>
  );
}

export default function ControlTowerPage() {
  const { data, isLoading, error } = useQuery({
    queryKey: ["control-tower"],
    queryFn: () => apiGet<CT>("/api/control-tower"),
  });
  if (isLoading) return <p>Loading…</p>;
  if (error || !data) return <p className="text-red-600">Unable to load control tower. Sign in and refresh.</p>;

  return (
    <div className="space-y-6">
      <h1 className="text-xl font-semibold">Control Tower</h1>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <Tile label="Overdue" value={data.overdue} href="/work?preset=overdue" />
        <Tile label="Due today" value={data.due_today} href="/work" />
        <Tile label="Unowned" value={data.unowned} href="/work?preset=unowned" />
        <Tile label="At risk" value={data.at_risk} href="/work?preset=at_risk" />
        <Tile label="Waiting external" value={data.waiting_external} href="/work?preset=waiting_external" />
        <Tile label="New RFQs" value={data.new_rfqs} href="/work?preset=quotations" />
        <Tile label="New service" value={data.new_service} href="/work?preset=service" />
        <Tile label="Meetings today" value={data.meetings_today} href="/work?preset=meetings_events" />
      </div>
      <section className="rounded-lg border bg-white p-4">
        <h2 className="font-semibold">Pipeline</h2>
        <div className="mt-2 grid gap-2 text-sm sm:grid-cols-3">
          <div>
            RFQs open: {data.rfq_open} · ₹ {Number(data.rfq_pipeline_value).toLocaleString("en-IN")}
          </div>
          <div>
            Service open: {data.service_open} · critical: {data.service_critical}
          </div>
          <div>Supplier pending: {data.supplier_pending}</div>
        </div>
      </section>
    </div>
  );
}
