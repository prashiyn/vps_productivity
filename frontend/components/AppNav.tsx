"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import { isManagerRole, useMe } from "@/lib/auth";

const ALL_NAV = [
  { href: "/triage", label: "Triage", managerOnly: true },
  { href: "/work", label: "Work List", managerOnly: true },
  { href: "/my-work", label: "My Work", managerOnly: false },
  { href: "/waiting", label: "Waiting", managerOnly: true },
  { href: "/promises", label: "Promises", managerOnly: true },
  { href: "/control-tower", label: "Control Tower", managerOnly: true },
  { href: "/admin", label: "Admin", managerOnly: true },
] as const;

const MEMBER_ONLY_PREFIXES = ["/my-work", "/object"];

export function AppNav() {
  const { data: me, isLoading } = useMe();
  const pathname = usePathname();
  const router = useRouter();
  const manager = isManagerRole(me?.role);
  const signedIn = Boolean(me?.authenticated);

  useEffect(() => {
    if (isLoading || !signedIn || manager) return;
    const allowed =
      pathname === "/" ||
      MEMBER_ONLY_PREFIXES.some(
        (p) => pathname === p || pathname.startsWith(`${p}/`)
      );
    if (!allowed) {
      router.replace("/my-work");
    } else if (pathname === "/") {
      router.replace("/my-work");
    }
  }, [isLoading, signedIn, manager, pathname, router]);

  const items = ALL_NAV.filter((item) => manager || !item.managerOnly);

  return (
    <nav className="flex flex-wrap gap-3 text-sm">
      {items.map((item) => (
        <Link
          key={item.href}
          href={item.href}
          className={
            pathname === item.href || pathname.startsWith(`${item.href}/`)
              ? "font-medium text-slate-900"
              : "text-slate-600 hover:text-slate-900"
          }
        >
          {item.label}
        </Link>
      ))}
      {signedIn && me?.role && (
        <span className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-600">
          {me.role}
        </span>
      )}
    </nav>
  );
}
