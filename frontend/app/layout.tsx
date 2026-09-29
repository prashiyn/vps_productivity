import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";
import { Providers } from "@/components/providers";
import { GlobalFilterBar } from "@/components/GlobalFilterBar";

export const metadata: Metadata = {
  title: "VPS Work Control Tower",
  description: "Email Control Tower — system of record for commitments and work",
  icons: {
    icon: [{ url: "/icon.svg", type: "image/svg+xml" }],
    apple: [{ url: "/apple-icon.svg", type: "image/svg+xml" }],
  },
};

const nav = [
  { href: "/triage", label: "Triage" },
  { href: "/work", label: "Work List" },
  { href: "/my-work", label: "My Work" },
  { href: "/control-tower", label: "Control Tower" },
  { href: "/admin", label: "Admin" },
];

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <Providers>
          <div className="min-h-screen flex flex-col">
            <header className="border-b bg-white">
              <div className="mx-auto max-w-[1600px] px-4 py-3 flex items-center justify-between gap-4">
                <Link href="/" className="font-semibold text-slate-900">
                  VPS Work Control Tower
                </Link>
                <nav className="flex flex-wrap gap-3 text-sm">
                  {nav.map((item) => (
                    <Link
                      key={item.href}
                      href={item.href}
                      className="text-slate-600 hover:text-slate-900"
                    >
                      {item.label}
                    </Link>
                  ))}
                </nav>
                <a
                  href={`${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"}/api/auth/login`}
                  className="text-sm rounded-md bg-slate-900 text-white px-3 py-1.5"
                >
                  Sign in
                </a>
              </div>
            </header>
            <GlobalFilterBar />
            <main className="flex-1 mx-auto w-full max-w-[1600px] px-4 py-6">{children}</main>
          </div>
        </Providers>
      </body>
    </html>
  );
}
