import type { Metadata } from "next";
import { PasswordForm } from "@/components/password-form";
import { ErrorPanel, Notice, PageHeader, Section } from "@/components/ui";
import { load } from "@/lib/server/api";
import { isMock } from "@/lib/server/config";

export const metadata: Metadata = { title: "Account" };

export default async function AccountPage() {
  const me = await load((api) => api.me());
  const officer = me.ok ? me.data : null;

  return (
    <div className="max-w-xl">
      <PageHeader title="Your account" intro="Who you are signed in as, and your password." />

      {me.ok ? (
        <section aria-labelledby="details">
          <h2 id="details" className="mb-3 text-lg font-semibold text-slate-900">
            Signed in as
          </h2>
          <dl className="card grid gap-x-4 gap-y-2 p-4 sm:grid-cols-[8rem_1fr] sm:p-5">
            <dt className="text-sm font-semibold text-slate-700">Name</dt>
            <dd className="break-words text-slate-900">{me.data.name}</dd>
            <dt className="text-sm font-semibold text-slate-700">Email address</dt>
            <dd className="break-all text-slate-900">{me.data.email}</dd>
            <dt className="text-sm font-semibold text-slate-700">College</dt>
            <dd className="break-words text-slate-900">{me.data.college_name}</dd>
          </dl>
          <p className="mt-2 text-sm text-slate-700">
            To change any of these, contact your college&rsquo;s administrator.
          </p>
        </section>
      ) : (
        // The details could not be loaded. Say so, and keep the password form below usable.
        <section aria-labelledby="details">
          <h2 id="details" className="mb-3 text-lg font-semibold text-slate-900">
            Signed in as
          </h2>
          <ErrorPanel message={me.message} retryHref="/account" />
        </section>
      )}

      <Section
        id="password"
        title="Change your password"
        intro="You will need your current password."
      >
        {isMock() ? (
          <div className="mb-3">
            <Notice tone="info" title="Sample data">
              The password starts as <strong>demo</strong>. If you change it, sign in with the new one from then on.
              It goes back to <strong>demo</strong> when the server restarts.
            </Notice>
          </div>
        ) : null}
        <div className="card p-4 sm:p-5">
          <PasswordForm email={officer?.email} />
        </div>
      </Section>
    </div>
  );
}
