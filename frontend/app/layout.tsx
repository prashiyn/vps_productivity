import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";
import { Providers } from "@/components/providers";
import { GlobalFilterBar } from "@/components/GlobalFilterBar";
import { NotificationsBell } from "@/components/NotificationsBell";
import { AppNav } from "@/components/AppNav";
import { UserMenu } from "@/components/UserMenu";

export const metadata: Metadata = {
  title: "VPS Work Control Tower",
  description: "Email Control Tower — system of record for commitments and work",
  icons: {
    icon: [{ url: "/icon.svg", type: "image/svg+xml" }],
    apple: [{ url: "/apple-icon.svg", type: "image/svg+xml" }],
  },
};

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
                <AppNav />
                <div className="flex items-center gap-2">
                  <NotificationsBell />
                  <UserMenu />
                </div>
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
