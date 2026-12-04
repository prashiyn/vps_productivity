"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api";

type CT = {
  overdue: number;
  due_today: number;
  due_this_week: number;
  new_rfqs: number;
  new_service: number;
  new_supplier: number;
  waiting_external: number;
  waiting_internal: number;
  waiting_supplier: number;
  unowned: number;
  at_risk: number;
  meetings_today: number;
  meetings_this_week: number;
  rfq_open: number;
  rfq_awaiting_response: number;
  rfq_overdue: number;
  rfq_pipeline_value: number;
  service_open: number;
  service_critical: number;
  service_overdue: number;
  supplier_pending: number;
  supplier_overdue: number;
};

/** Preset id === Control Tower metric — counts reconcile with Work List. */
function workHref(preset: string) {
  return `/work?preset=${encodeURIComponent(preset)}`;
}

function Tile({
  label,
  value,
  href,
  emphasis,
}: {
  label: string;
  value: number | string;
  href: string;
  emphasis?: boolean;
}) {
  return (
    <Link
      href={href}
      className={`rounded-lg border p-4 shadow-sm hover:border-slate-400 ${
        emphasis ? "border-red-300 bg-red-50/50" : "border-slate-200 bg-white"
      }`}
    >
      <div className="text-2xl font-semibold">{value}</div>
      <div className="text-sm text-slate-600">{label}</div>
    </Link>
  );
}

function Group({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <section className="space-y-2">
      <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500">{title}</h2>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{children}</div>
    </section>
  );
}

function PipelineLink({
  href,
  children,
}: {
  href: string;
  children: ReactNode;
}) {
  return (
    <Link href={href} className="text-blue-700 underline hover:text-blue-900">
      {children}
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
      <p className="text-sm text-slate-600">
        Every count opens the matching Work List preset (same filter as the count).
      </p>

      <Group title="Urgent">
        <Tile label="Overdue" value={data.overdue} href={workHref("overdue")} emphasis />
        <Tile label="Due today" value={data.due_today} href={workHref("due_today")} emphasis />
        <Tile label="Due this week" value={data.due_this_week} href={workHref("due_this_week")} />
      </Group>

      <Group title="New">
        <Tile label="New RFQs" value={data.new_rfqs} href={workHref("new_rfqs")} />
        <Tile label="Service requests" value={data.new_service} href={workHref("new_service")} />
        <Tile label="Supplier comms" value={data.new_supplier} href={workHref("new_supplier")} />
      </Group>

      <Group title="Waiting">
        <Tile
          label="Waiting on customers"
          value={data.waiting_external}
          href={`/waiting?direction=external`}
        />
        <Tile
          label="Waiting on suppliers"
          value={data.waiting_supplier}
          href={`/waiting?direction=supplier`}
        />
        <Tile
          label="Waiting internal"
          value={data.waiting_internal}
          href={`/waiting?direction=internal`}
        />
      </Group>

      <Group title="Meetings">
        <Tile label="Meetings today" value={data.meetings_today} href={workHref("meetings_today")} />
        <Tile
          label="Meetings this week"
          value={data.meetings_this_week}
          href={workHref("meetings_this_week")}
        />
      </Group>

      <Group title="Ownership & risk">
        <Tile label="Unowned" value={data.unowned} href={workHref("unowned")} emphasis />
        <Tile label="At risk" value={data.at_risk} href={workHref("at_risk")} />
      </Group>

      <section className="rounded-lg border bg-white p-4">
        <h2 className="font-semibold">Business pipeline</h2>
        <div className="mt-3 grid gap-3 text-sm sm:grid-cols-3">
          <div className="space-y-1">
            <div className="font-medium text-slate-700">RFQs</div>
            <div>
              <PipelineLink href={workHref("rfq_open")}>open {data.rfq_open}</PipelineLink>
              {" · "}
              <PipelineLink href={workHref("rfq_awaiting_response")}>
                awaiting {data.rfq_awaiting_response}
              </PipelineLink>
              {" · "}
              <PipelineLink href={workHref("rfq_overdue")}>overdue {data.rfq_overdue}</PipelineLink>
            </div>
            <div className="text-slate-600">
              ₹ {Number(data.rfq_pipeline_value).toLocaleString("en-IN")} pipeline
            </div>
          </div>
          <div className="space-y-1">
            <div className="font-medium text-slate-700">Service</div>
            <div>
              <PipelineLink href={workHref("service_open")}>open {data.service_open}</PipelineLink>
              {" · "}
              <PipelineLink href={workHref("service_critical")}>
                critical {data.service_critical}
              </PipelineLink>
              {" · "}
              <PipelineLink href={workHref("service_overdue")}>
                overdue {data.service_overdue}
              </PipelineLink>
            </div>
          </div>
          <div className="space-y-1">
            <div className="font-medium text-slate-700">Supplier</div>
            <div>
              <PipelineLink href={workHref("supplier_pending")}>
                pending {data.supplier_pending}
              </PipelineLink>
              {" · "}
              <PipelineLink href={workHref("supplier_overdue")}>
                overdue {data.supplier_overdue}
              </PipelineLink>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
