import type { Metadata } from "next";
import { LoginForm } from "@/components/login-form";
import { Notice } from "@/components/ui";
import { isMock } from "@/lib/server/config";
import { safeNextPath } from "@/lib/session-token";

export const metadata: Metadata = { title: "Sign in" };

type Search = Promise<Record<string, string | string[] | undefined>>;
const first = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value);

export default async function LoginPage({ searchParams }: { searchParams: Search }) {
  const params = await searchParams;
  const next = safeNextPath(first(params.next));

  return (
    <main className="mx-auto flex min-h-dvh max-w-md flex-col justify-center px-4 py-10">
      <div className="mb-6 text-center">
        <span aria-hidden="true" className="mx-auto mb-3 grid size-12 place-items-center rounded-xl bg-brand-700 text-lg font-bold text-white">
          OK
        </span>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">Sign in to OfferKavach</h1>
        <p className="mt-1 text-slate-700">Early warnings about campus offers, with the proof.</p>
      </div>
      <div className="card space-y-4 p-5 sm:p-6">
        {first(params.expired) ? (
          <Notice tone="warning" role="status">
            Your sign-in has expired. Please sign in again.
          </Notice>
        ) : null}
        {first(params.signed_out) ? (
          <Notice tone="success" role="status">
            You have signed out.
          </Notice>
        ) : null}
        {isMock() ? (
          <Notice tone="info" title="Sample data">
            Use any email address and the password <strong>demo</strong>. If you changed the password on the
            Account page, use the new one. It goes back to <strong>demo</strong> when the server restarts.
          </Notice>
        ) : null}
        <LoginForm next={next} />
      </div>
      <p className="mt-4 text-center text-sm text-slate-700">
        Accounts are set up by your college. If you cannot sign in, contact your administrator.
      </p>
    </main>
  );
}
