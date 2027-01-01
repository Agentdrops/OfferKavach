"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { Icon, Spinner } from "@/components/icons";
import { DateText, Field, Notice } from "@/components/ui";
import type { AlertDetail, DecisionRequest } from "@/lib/api/types";
import { setPending, usePendingDecision } from "@/lib/browser/pending-decision";
import { errorFields, errorMessage, send } from "@/lib/browser/request";

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
type Busy = null | "send" | "reject" | "dismiss";

function SentEmail({ alert }: { alert: AlertDetail }) {
  if (!alert.email_body && !alert.email_subject) return null;
  return (
    <dl className="mt-3 space-y-2 rounded-lg border border-slate-200 bg-white p-3 text-sm text-slate-900">
      <div>
        <dt className="font-semibold">To</dt>
        <dd className="break-all">{alert.email_to || "Not recorded"}</dd>
      </div>
      <div>
        <dt className="font-semibold">Subject</dt>
        <dd className="break-words">{alert.email_subject || "Not recorded"}</dd>
      </div>
      <div>
        <dt className="font-semibold">Message</dt>
        <dd className="break-words whitespace-pre-wrap">{alert.email_body}</dd>
      </div>
    </dl>
  );
}

/**
 * The officer's decision on one alert: edit the drafted email, then approve
 * and send it, reject it, or dismiss the alert. Nothing is sent without the
 * confirmation step. After a decision the panel waits, checking every few
 * seconds, until the backend reports the final state.
 */
export function AlertDecision({
  alert: initial,
  pollMs = 3000,
  slowAfterMs = 60_000,
}: {
  alert: AlertDetail;
  pollMs?: number;
  slowAfterMs?: number;
}) {
  const router = useRouter();
  const [alert, setAlert] = useState(initial);
  const [to, setTo] = useState(initial.email_to ?? "");
  const [subject, setSubject] = useState(initial.email_subject ?? "");
  const [body, setBody] = useState(initial.email_body ?? "");
  const [fields, setFields] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<Busy>(null);
  const [confirming, setConfirming] = useState(false);
  const [dismissing, setDismissing] = useState(false);
  const [note, setNote] = useState("");
  const [slow, setSlow] = useState(false);
  const [checkFailed, setCheckFailed] = useState(false);
  const statusRef = useRef<HTMLDivElement>(null);

  const remembered = usePendingDecision(alert.id);
  const inReview = alert.state === "awaiting_review";
  // The backend says whether a decision is still being carried out. What this tab
  // remembers only adds which decision it was.
  const pending = inReview && alert.decision_pending ? remembered : null;
  const pendingKind = pending?.kind ?? null;
  // Decided in another tab or on another device: we know it is in progress, not what it was.
  const pendingElsewhere = inReview && alert.decision_pending && !remembered;
  const waiting = pendingKind !== null || pendingElsewhere || alert.state === "investigating";
  const alertPath = `/api/alerts/${encodeURIComponent(String(alert.id))}`;

  // While something is in progress, ask for the latest state every few seconds.
  useEffect(() => {
    if (!waiting) return;
    let stopped = false;
    const check = async () => {
      try {
        const latest = await send<AlertDetail>("GET", alertPath);
        if (stopped) return;
        setCheckFailed(false);
        setAlert(latest);
        if (latest.state !== "awaiting_review" && latest.state !== "investigating") {
          setPending(latest.id, null);
          router.refresh();
        } else if (latest.state === "awaiting_review" && !latest.decision_pending) {
          // Either a check finished, or a decision could not be carried out and is open again.
          setPending(latest.id, null);
          // The check finished and there is now something to review.
          setTo(latest.email_to ?? "");
          setSubject(latest.email_subject ?? "");
          setBody(latest.email_body ?? "");
          router.refresh();
        }
      } catch {
        if (!stopped) setCheckFailed(true);
      }
    };
    const timer = setInterval(check, pollMs);
    const slowTimer = setTimeout(() => setSlow(true), slowAfterMs);
    return () => {
      stopped = true;
      clearInterval(timer);
      clearTimeout(slowTimer);
    };
  }, [waiting, pendingKind, alertPath, pollMs, slowAfterMs, router]);

  function validate(): boolean {
    const problems: Record<string, string> = {};
    if (!to.trim()) problems.email_to = "Enter the email address of the company's HR contact.";
    else if (!EMAIL.test(to.trim())) problems.email_to = "This does not look like an email address.";
    if (!subject.trim()) problems.email_subject = "The subject cannot be empty.";
    if (!body.trim()) problems.email_body = "The message cannot be empty.";
    setFields(problems);
    const firstBad = ["email_to", "email_subject", "email_body"].find((name) => problems[name]);
    if (firstBad) document.getElementById(firstBad)?.focus();
    return !firstBad;
  }

  function fail(caught: unknown) {
    const fromApi = errorFields(caught);
    setFields(fromApi);
    setError(errorMessage(caught));
    requestAnimationFrame(() => statusRef.current?.focus());
  }

  async function sendEmail() {
    setConfirming(false);
    setBusy("send");
    setError(null);
    const edited =
      to.trim() !== (initial.email_to ?? "").trim() ||
      subject.trim() !== (initial.email_subject ?? "").trim() ||
      body.trim() !== (initial.email_body ?? "").trim();
    const request: DecisionRequest = edited
      ? { decision: "edit", email_to: to.trim(), email_subject: subject.trim(), email_body: body.trim() }
      : { decision: "approve" };
    try {
      const updated = await send<AlertDetail>("POST", `${alertPath}/decision`, request);
      setSlow(false);
      if (updated.state === "awaiting_review") setPending(updated.id, { kind: "send", to: to.trim(), at: Date.now() });
      setAlert(updated);
      router.refresh();
      requestAnimationFrame(() => statusRef.current?.focus());
    } catch (caught) {
      fail(caught);
    } finally {
      setBusy(null);
    }
  }

  async function reject() {
    setBusy("reject");
    setError(null);
    try {
      const updated = await send<AlertDetail>("POST", `${alertPath}/decision`, { decision: "reject" } satisfies DecisionRequest);
      setSlow(false);
      if (updated.state === "awaiting_review") setPending(updated.id, { kind: "reject", to: null, at: Date.now() });
      setAlert(updated);
      router.refresh();
      requestAnimationFrame(() => statusRef.current?.focus());
    } catch (caught) {
      fail(caught);
    } finally {
      setBusy(null);
    }
  }

  async function dismiss(event: React.FormEvent) {
    event.preventDefault();
    setBusy("dismiss");
    setError(null);
    try {
      const updated = await send<AlertDetail>("POST", `${alertPath}/dismiss`, note.trim() ? { note: note.trim() } : {});
      setPending(updated.id, null);
      setAlert(updated);
      setDismissing(false);
      router.refresh();
      requestAnimationFrame(() => statusRef.current?.focus());
    } catch (caught) {
      fail(caught);
    } finally {
      setBusy(null);
    }
  }

  const companyHref = `/companies/${encodeURIComponent(String(alert.company_id))}`;
  const slowNote = slow ? (
    <p className="mt-2">
      This is taking longer than usual. You can leave this page; the result will show here and in the alerts list.
    </p>
  ) : null;
  const checkNote = checkFailed ? <p className="mt-2">We could not check for an update just now. We will keep trying.</p> : null;

  // ----- states where there is nothing to decide -----

  let settled: React.ReactNode = null;
  if (pending?.kind === "send") {
    settled = (
      <Notice tone="info" title="Sending the email…">
        <p className="flex items-center gap-2">
          <Spinner className="size-4" />
          <span>
            You approved the email{pending.to ? (
              <>
                {" "}
                to <strong className="break-all">{pending.to}</strong>
              </>
            ) : null}
            . It is being sent now. This page will update when it has gone.
          </span>
        </p>
        {slowNote}
        {checkNote}
      </Notice>
    );
  } else if (pending?.kind === "reject") {
    settled = (
      <Notice tone="info" title="Saving your decision…">
        <p className="flex items-center gap-2">
          <Spinner className="size-4" />
          <span>You chose not to send the email. No email will go to the company.</span>
        </p>
        {slowNote}
        {checkNote}
      </Notice>
    );
  } else if (pendingElsewhere) {
    settled = (
      <Notice tone="info" title="A decision is being carried out">
        <p className="flex items-center gap-2">
          <Spinner className="size-4" />
          <span>A decision on this alert was already made. This page will update when it is done.</span>
        </p>
        {slowNote}
        {checkNote}
      </Notice>
    );
  } else if (alert.state === "investigating") {
    settled = (
      <Notice tone="info" title="Still checking">
        <p className="flex items-center gap-2">
          <Spinner className="size-4" />
          <span>We are gathering information about this company. This usually takes a few minutes, and this page will update by itself.</span>
        </p>
        {slowNote}
        {checkNote}
      </Notice>
    );
  } else if (alert.state === "email_sent") {
    settled = (
      <Notice tone="success" title="Email sent to the company">
        <p>
          Sent on <DateText value={alert.updated_at} withTime />. Any reply from the company will not appear on this
          page.
        </p>
        <SentEmail alert={alert} />
      </Notice>
    );
  } else if (alert.state === "rejected") {
    settled = (
      <Notice tone="info" title="Email not sent">
        You decided not to send this email on <DateText value={alert.updated_at} />. Nothing went to the company.
      </Notice>
    );
  } else if (alert.state === "dismissed") {
    settled = (
      <Notice tone="info" title="Alert dismissed">
        This alert was closed on <DateText value={alert.updated_at} />. Nothing went to the company.
      </Notice>
    );
  } else if (alert.state === "failed") {
    settled = (
      <Notice tone="error" title="This did not finish">
        <p>Something went wrong while working on this alert, so there is nothing to decide here.</p>
        {alert.error ? <p className="mt-2 break-words">{alert.error}</p> : null}
        <p className="mt-2">
          <Link href={companyHref} className="link">
            Open the company page
          </Link>{" "}
          and choose &ldquo;Check now&rdquo; to try again.
        </p>
      </Notice>
    );
  }

  if (settled) {
    return (
      <div ref={statusRef} tabIndex={-1} role="status" aria-live="polite" className="outline-none">
        {settled}
      </div>
    );
  }

  // ----- awaiting review: the decision form -----

  const disabled = busy !== null;

  return (
    <div>
      <div ref={statusRef} tabIndex={-1} className="outline-none">
        {!error && alert.error ? (
          <div className="mb-4">
            <Notice tone="warning" role="alert" title="The last decision was not carried out">
              <p>{alert.error}</p>
              <p className="mt-2">Nothing was sent. You can correct the email below and decide again.</p>
            </Notice>
          </div>
        ) : null}
        {error ? (
          <div className="mb-4">
            <Notice tone="error" role="alert" title="That did not go through">
              {error}
            </Notice>
          </div>
        ) : null}
      </div>

      <form
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          setError(null);
          if (validate()) setConfirming(true);
        }}
        className="space-y-4"
      >
        <p className="text-slate-700">
          We drafted this email to ask the company to confirm joining dates. Change anything you like.{" "}
          <strong className="text-slate-900">Nothing is sent until you approve it.</strong>
        </p>
        <Field
          id="email_to"
          label="To (company HR email address)"
          hint={initial.email_to ? undefined : "We could not find an HR address for this company. Please enter one."}
          error={fields.email_to}
        >
          {(props) => (
            <input
              {...props}
              type="email"
              inputMode="email"
              autoCapitalize="none"
              spellCheck={false}
              autoComplete="off"
              value={to}
              disabled={disabled}
              onChange={(e) => setTo(e.target.value)}
              className="input"
            />
          )}
        </Field>
        <Field id="email_subject" label="Subject" error={fields.email_subject}>
          {(props) => (
            <input {...props} type="text" value={subject} disabled={disabled} onChange={(e) => setSubject(e.target.value)} className="input" />
          )}
        </Field>
        <Field id="email_body" label="Message" error={fields.email_body}>
          {(props) => (
            <textarea {...props} rows={12} value={body} disabled={disabled} onChange={(e) => setBody(e.target.value)} className="input leading-relaxed" />
          )}
        </Field>

        <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
          <button type="submit" disabled={disabled} className="btn btn-primary">
            {busy === "send" ? <Spinner className="size-4" /> : <Icon name="mail" className="size-4" />}
            {busy === "send" ? "Sending…" : "Approve and send"}
          </button>
          <button type="button" disabled={disabled} onClick={reject} className="btn btn-secondary">
            {busy === "reject" ? <Spinner className="size-4" /> : null}
            {busy === "reject" ? "Saving…" : "Reject this email"}
          </button>
          <button
            type="button"
            disabled={disabled}
            aria-expanded={dismissing}
            aria-controls="dismiss-panel"
            onClick={() => setDismissing((open) => !open)}
            className="btn btn-secondary"
          >
            Dismiss alert
          </button>
        </div>
        <ul className="list-disc space-y-0.5 pl-5 text-sm text-slate-700">
          <li>
            <strong className="text-slate-900">Approve and send</strong> emails the company. You will be asked to confirm first.
          </li>
          <li>
            <strong className="text-slate-900">Reject this email</strong> sends nothing. The warning stays on the company&rsquo;s page.
          </li>
          <li>
            <strong className="text-slate-900">Dismiss alert</strong> closes it as a false alarm. Nothing is sent.
          </li>
        </ul>
      </form>

      {dismissing ? (
        <form id="dismiss-panel" onSubmit={dismiss} noValidate className="mt-4 space-y-3 rounded-lg border border-slate-300 bg-slate-50 p-4">
          <Field id="dismiss_note" label="Why are you dismissing this? (optional)" hint="For example: different company, old news." error={fields.note}>
            {(props) => (
              <textarea {...props} rows={2} maxLength={500} value={note} disabled={disabled} onChange={(e) => setNote(e.target.value)} className="input" />
            )}
          </Field>
          <div className="flex flex-wrap gap-2">
            <button type="submit" disabled={disabled} className="btn btn-danger">
              {busy === "dismiss" ? <Spinner className="size-4" /> : null}
              {busy === "dismiss" ? "Dismissing…" : "Dismiss without sending"}
            </button>
            <button type="button" disabled={disabled} className="btn btn-secondary" onClick={() => setDismissing(false)}>
              Keep alert
            </button>
          </div>
        </form>
      ) : null}

      {confirming ? (
        <ConfirmDialog
          title="Send this email to the company?"
          confirmLabel="Yes, send the email"
          cancelLabel="Go back"
          onConfirm={sendEmail}
          onCancel={() => setConfirming(false)}
        >
          <p>
            This email will go to the company, <strong>{alert.company_name}</strong>, at{" "}
            <strong className="break-all">{to.trim()}</strong>.
          </p>
          <p className="rounded-lg bg-slate-100 p-3 text-sm break-words">
            <span className="font-semibold">Subject: </span>
            {subject.trim()}
          </p>
          <p className="flex items-start gap-2 font-semibold text-amber-950">
            <Icon name="warning" className="mt-0.5 size-5" />
            Once sent, it cannot be taken back.
          </p>
        </ConfirmDialog>
      ) : null}
    </div>
  );
}
