import Link from "next/link";

export default function NotFound() {
  return (
    <main className="mx-auto max-w-md px-4 py-20 text-center">
      <h1 className="text-2xl font-bold text-slate-900">Page not found</h1>
      <p className="mt-2 text-slate-700">The link may be wrong, or the page may have moved.</p>
      <Link href="/" className="btn btn-primary mt-6">
        Go to the dashboard
      </Link>
    </main>
  );
}
