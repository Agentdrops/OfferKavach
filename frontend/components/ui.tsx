import Link from "next/link";
import { Icon, type IconKey } from "@/components/icons";
import { formatDate, formatDateTime, machineDate, relativeDays } from "@/lib/format/date";

export function PageHeader({
  title,
  intro,
  back,
  actions,
}: {
  title: string;
  intro?: React.ReactNode;
  back?: { href: string; label: string };
  actions?: React.ReactNode;
}) {
  return (
    <header className="mb-6">
      {back ? (
        <Link href={back.href} className="link mb-3 inline-flex min-h-11 items-center gap-1 text-sm">
          <Icon name="arrow-left" className="size-4" />
          {back.label}
        </Link>
      ) : null}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-2xl font-bold tracking-tight break-words text-slate-900 sm:text-3xl">{title}</h1>
          {intro ? <p className="mt-1 max-w-2xl text-slate-700">{intro}</p> : null}
        </div>
        {actions ? <div className="flex flex-wrap gap-2">{actions}</div> : null}
      </div>
    </header>
  );
}

export function Section({
  title,
  id,
  intro,
  children,
  aside,
}: {
  title: string;
  id: string;
  intro?: React.ReactNode;
  children: React.ReactNode;
  aside?: React.ReactNode;
}) {
  return (
    <section aria-labelledby={id} className="mt-8">
      <div className="mb-3 flex flex-wrap items-end justify-between gap-2">
        <div>
          <h2 id={id} className="text-lg font-semibold text-slate-900">
            {title}
          </h2>
          {intro ? <p className="mt-0.5 text-sm text-slate-700">{intro}</p> : null}
        </div>
        {aside}
      </div>
      {children}
    </section>
  );
}

export function EmptyState({
  icon = "file",
  title,
  children,
  action,
}: {
  icon?: IconKey;
  title: string;
  children?: React.ReactNode;
  action?: { href: string; label: string };
}) {
  return (
    <div className="card flex flex-col items-center px-5 py-10 text-center">
      <span className="mb-3 rounded-full bg-brand-50 p-3 text-brand-700">
        <Icon name={icon} className="size-7" />
      </span>
      <h2 className="text-lg font-semibold text-slate-900">{title}</h2>
      {children ? <div className="mt-1 max-w-md text-slate-700">{children}</div> : null}
      {action ? (
        <Link href={action.href} className="btn btn-primary mt-5">
          {action.label}
          <Icon name="arrow-right" className="size-4" />
        </Link>
      ) : null}
    </div>
  );
}

/** Shown in place of content that could not be loaded. */
export function ErrorPanel({ message, retryHref }: { message: string; retryHref?: string }) {
  return (
    <div role="alert" className="card flex flex-col items-start gap-3 border-red-300 bg-red-50 p-5 text-red-900">
      <div className="flex items-start gap-2">
        <Icon name="warning" className="mt-0.5 size-5" />
        <div>
          <p className="font-semibold">We could not load this</p>
          <p className="mt-0.5">{message}</p>
        </div>
      </div>
      {retryHref ? (
        // A plain link reloads the page and asks the backend again.
        <a href={retryHref} className="btn btn-secondary">
          <Icon name="refresh" className="size-4" />
          Try again
        </a>
      ) : null}
    </div>
  );
}

export function Notice({
  tone = "info",
  title,
  children,
  role,
}: {
  tone?: "info" | "success" | "warning" | "error";
  title?: string;
  children: React.ReactNode;
  role?: "alert" | "status";
}) {
  const styles = {
    info: "border-sky-300 bg-sky-50 text-sky-950",
    success: "border-emerald-300 bg-emerald-50 text-emerald-950",
    warning: "border-amber-400 bg-amber-50 text-amber-950",
    error: "border-red-300 bg-red-50 text-red-900",
  }[tone];
  const icon: IconKey = tone === "success" ? "check" : tone === "info" ? "bell" : "warning";
  return (
    <div role={role} className={`flex items-start gap-2 rounded-lg border p-3 ${styles}`}>
      <Icon name={icon} className="mt-0.5 size-5" />
      <div className="min-w-0">
        {title ? <p className="font-semibold">{title}</p> : null}
        <div className="text-sm">{children}</div>
      </div>
    </div>
  );
}

/** A date as "14 Jun 2027", optionally followed by "in 12 days". */
export function DateText({
  value,
  relative = false,
  withTime = false,
  fallback = "Not set",
}: {
  value: string | null | undefined;
  relative?: boolean;
  withTime?: boolean;
  fallback?: string;
}) {
  const machine = machineDate(value);
  if (!machine) return <span className="text-slate-600">{fallback}</span>;
  const rel = relative ? relativeDays(value) : null;
  return (
    <>
      <time dateTime={machine}>{withTime ? formatDateTime(value) : formatDate(value)}</time>
      {rel ? <span className="text-slate-600"> ({rel})</span> : null}
    </>
  );
}

export function ExternalLink({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className="link inline-flex items-center gap-1">
      {children}
      <Icon name="external" className="size-3.5" />
      <span className="sr-only">(opens in a new tab)</span>
    </a>
  );
}

/** A label, an input and its error message, wired together for screen readers. */
export function Field({
  id,
  label,
  hint,
  error,
  children,
}: {
  id: string;
  label: string;
  hint?: string;
  error?: string;
  children: (props: { id: string; "aria-invalid": boolean; "aria-describedby": string | undefined }) => React.ReactNode;
}) {
  const hintId = hint ? `${id}-hint` : undefined;
  const errorId = error ? `${id}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(" ") || undefined;
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-semibold text-slate-900">
        {label}
      </label>
      {hint ? (
        <p id={hintId} className="mb-1 text-sm text-slate-700">
          {hint}
        </p>
      ) : null}
      {children({ id, "aria-invalid": Boolean(error), "aria-describedby": describedBy })}
      {error ? (
        <p id={errorId} className="mt-1 flex items-start gap-1 text-sm font-medium text-red-800">
          <Icon name="warning" className="mt-0.5 size-4" />
          {error}
        </p>
      ) : null}
    </div>
  );
}
