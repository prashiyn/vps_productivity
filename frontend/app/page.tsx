"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { isManagerRole, useMe } from "@/lib/auth";

export default function HomePage() {
  const { data: me, isLoading } = useMe();
  const router = useRouter();

  useEffect(() => {
    if (isLoading) return;
    if (me?.authenticated && !isManagerRole(me.role)) {
      router.replace("/my-work");
    }
  }, [isLoading, me, router]);

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-semibold">Work Control Tower</h1>
      <p className="text-slate-600 max-w-2xl">
        Every relevant inbound business email becomes a visible, owned, and traceable business
        object. Email is a source — never the master record.
      </p>
      <ul className="list-disc pl-5 text-slate-700 space-y-1">
        <li>What happened?</li>
        <li>What is happening?</li>
        <li>What needs to happen next?</li>
      </ul>
    </div>
  );
}
