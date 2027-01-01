"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/", label: "Dashboard", match: (path: string) => path === "/" || path.startsWith("/companies") },
  { href: "/alerts", label: "Alerts", match: (path: string) => path.startsWith("/alerts") },
  { href: "/upload", label: "Upload sheet", match: (path: string) => path.startsWith("/upload") },
  { href: "/account", label: "Account", match: (path: string) => path.startsWith("/account") },
];

export function NavLinks({ openAlerts }: { openAlerts: number | null }) {
  const pathname = usePathname() ?? "/";
  return (
    <ul className="flex items-stretch gap-1">
      {LINKS.map((link) => {
        const active = link.match(pathname);
        return (
          <li key={link.href}>
            <Link
              href={link.href}
              aria-current={active ? "page" : undefined}
              className={`inline-flex min-h-11 items-center gap-1.5 border-b-[3px] px-2.5 text-sm font-semibold whitespace-nowrap sm:px-3 ${
                active ? "border-brand-700 text-brand-800" : "border-transparent text-slate-700 hover:border-slate-300 hover:text-slate-900"
              }`}
            >
              {link.label}
              {link.href === "/alerts" && openAlerts ? (
                <span className="rounded-full bg-amber-100 px-1.5 py-0.5 text-xs font-bold text-amber-950 ring-1 ring-amber-400">
                  {openAlerts}
                  <span className="sr-only"> waiting for your review</span>
                </span>
              ) : null}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
