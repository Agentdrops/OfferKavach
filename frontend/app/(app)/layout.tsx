import Link from "next/link";
import { NavLinks } from "@/components/nav-links";
import { load } from "@/lib/server/api";
import { isMock } from "@/lib/server/config";

export default async function AppLayout({ children }: { children: React.ReactNode }) {
  // Both are best effort: the page still renders if either fails.
  const [me, summary] = await Promise.all([load((api) => api.me()), load((api) => api.dashboardSummary())]);
  const officer = me.ok ? me.data : null;

  return (
    <>
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-lg focus:bg-white focus:px-4 focus:py-2 focus:font-semibold focus:text-brand-800 focus:shadow-lg"
      >
        Skip to main content
      </a>
      {isMock() ? (
        <p className="bg-slate-900 px-4 py-1.5 text-center text-sm text-white">
          Sample data. Every company shown here is invented, and no email is really sent.
        </p>
      ) : null}
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 px-4 pt-3 sm:px-6">
          <Link href="/" className="inline-flex min-h-11 items-center gap-2 text-lg font-bold tracking-tight text-slate-900">
            <span aria-hidden="true" className="grid size-8 place-items-center rounded-lg bg-brand-700 text-sm font-bold text-white">
              OK
            </span>
            OfferKavach
          </Link>
          <div className="flex min-w-0 items-center gap-3 text-sm">
            {officer ? (
              <p className="min-w-0 text-right leading-tight">
                <span className="block truncate font-semibold text-slate-900">{officer.name}</span>
                <span className="block truncate text-slate-700">{officer.college_name}</span>
              </p>
            ) : null}
            <form action="/api/auth/logout" method="post">
              <button type="submit" className="btn btn-secondary">
                Sign out
              </button>
            </form>
          </div>
        </div>
        <nav aria-label="Main" className="mx-auto max-w-6xl overflow-x-auto px-2 sm:px-4">
          <NavLinks openAlerts={summary.ok ? summary.data.open_alerts : null} />
        </nav>
      </header>
      <main id="main" tabIndex={-1} className="mx-auto max-w-6xl px-4 py-6 outline-none sm:px-6 sm:py-8">
        {children}
      </main>
      <footer className="mx-auto max-w-6xl px-4 pb-8 text-sm text-slate-700 sm:px-6">
        <p>
          Every warning links to its source. Nothing is sent to a company until you approve it. Your data is visible only
          to your college.
        </p>
      </footer>
    </>
  );
}
