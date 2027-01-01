"use client";

import { useRef, useState } from "react";
import { Spinner } from "@/components/icons";
import { Field, Notice } from "@/components/ui";
import { errorFields, errorMessage, send } from "@/lib/browser/request";

export const MIN_PASSWORD_LENGTH = 10;

const FIELDS = ["current_password", "new_password", "confirm_password"] as const;
type FieldName = (typeof FIELDS)[number];
type Problems = Partial<Record<FieldName, string>>;

// Counted the way the backend counts, so an emoji is one character.
const length = (text: string) => [...text].length;

/** Lets the signed-in officer change their own password. */
export function PasswordForm({ email }: { email?: string }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fields, setFields] = useState<Problems>({});
  const formRef = useRef<HTMLFormElement>(null);
  const doneRef = useRef<HTMLDivElement>(null);

  function show(problems: Problems) {
    setFields(problems);
    const first = FIELDS.find((name) => problems[name]);
    if (first) requestAnimationFrame(() => formRef.current?.querySelector<HTMLInputElement>(`#${first}`)?.focus());
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setDone(false);
    setError(null);

    const problems: Problems = {};
    if (!current) problems.current_password = "Enter your current password.";
    if (!next) problems.new_password = "Enter a new password.";
    else if (length(next) < MIN_PASSWORD_LENGTH) problems.new_password = `Use at least ${MIN_PASSWORD_LENGTH} characters.`;
    else if (next === current) problems.new_password = "Choose a password that is different from your current one.";
    if (!confirm) problems.confirm_password = "Enter the new password again.";
    else if (next && confirm !== next) problems.confirm_password = "The two new passwords do not match.";
    show(problems);
    if (Object.keys(problems).length > 0) return;

    setBusy(true);
    try {
      await send("POST", "/api/auth/password", { current_password: current, new_password: next });
      setCurrent("");
      setNext("");
      setConfirm("");
      setDone(true);
      requestAnimationFrame(() => doneRef.current?.focus());
    } catch (caught) {
      const fromApi = errorFields(caught);
      const known: Problems = {};
      if (fromApi.current_password) known.current_password = fromApi.current_password;
      if (fromApi.new_password) known.new_password = fromApi.new_password;
      show(known);
      if (Object.keys(known).length === 0) setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form ref={formRef} onSubmit={submit} noValidate className="space-y-4">
      <div ref={doneRef} tabIndex={-1} className="outline-none empty:hidden">
        {done ? (
          <Notice tone="success" role="status" title="Your password has been changed">
            Use your new password the next time you sign in.
          </Notice>
        ) : null}
      </div>
      {error ? (
        <Notice tone="error" role="alert" title="Your password was not changed">
          {error}
        </Notice>
      ) : null}
      {/* Not shown. It tells password managers which account the new password belongs to. */}
      {email ? <input type="text" name="username" autoComplete="username" value={email} readOnly hidden /> : null}
      <Field id="current_password" label="Current password" error={fields.current_password}>
        {(props) => (
          <input
            {...props}
            type="password"
            name="current_password"
            autoComplete="current-password"
            required
            value={current}
            onChange={(e) => setCurrent(e.target.value)}
            className="input"
          />
        )}
      </Field>
      <Field
        id="new_password"
        label="New password"
        hint={`At least ${MIN_PASSWORD_LENGTH} characters, and different from your current password.`}
        error={fields.new_password}
      >
        {(props) => (
          <input
            {...props}
            type="password"
            name="new_password"
            autoComplete="new-password"
            required
            minLength={MIN_PASSWORD_LENGTH}
            value={next}
            onChange={(e) => setNext(e.target.value)}
            className="input"
          />
        )}
      </Field>
      <Field id="confirm_password" label="Confirm new password" hint="Type the new password once more." error={fields.confirm_password}>
        {(props) => (
          <input
            {...props}
            type="password"
            name="confirm_password"
            autoComplete="new-password"
            required
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            className="input"
          />
        )}
      </Field>
      <button type="submit" disabled={busy} className="btn btn-primary w-full sm:w-auto">
        {busy ? <Spinner className="size-4" /> : null}
        {busy ? "Changing password…" : "Change password"}
      </button>
    </form>
  );
}
