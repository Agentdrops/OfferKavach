"use client";

import { useState } from "react";
import { Spinner } from "@/components/icons";
import { Field, Notice } from "@/components/ui";
import { errorFields, errorMessage, send } from "@/lib/browser/request";

export function LoginForm({ next }: { next: string }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const problems: Record<string, string> = {};
    if (!email.trim()) problems.email = "Enter your email address.";
    if (!password) problems.password = "Enter your password.";
    setFields(problems);
    setError(null);
    if (Object.keys(problems).length > 0) return;

    setBusy(true);
    try {
      await send("POST", "/api/auth/login", { email: email.trim(), password }, { redirectOnSignedOut: false });
      // A full page load, so every screen starts from the new sign-in.
      window.location.assign(next);
    } catch (caught) {
      const fromApi = errorFields(caught);
      setFields(fromApi);
      if (Object.keys(fromApi).length === 0) setError(errorMessage(caught));
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-4">
      {error ? (
        <Notice tone="error" role="alert">
          {error}
        </Notice>
      ) : null}
      <Field id="email" label="Email address" error={fields.email}>
        {(props) => (
          <input
            {...props}
            type="email"
            name="email"
            autoComplete="username"
            inputMode="email"
            autoCapitalize="none"
            spellCheck={false}
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className="input"
          />
        )}
      </Field>
      <Field id="password" label="Password" error={fields.password}>
        {(props) => (
          <input
            {...props}
            type="password"
            name="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="input"
          />
        )}
      </Field>
      <button type="submit" disabled={busy} className="btn btn-primary w-full">
        {busy ? <Spinner className="size-4" /> : null}
        {busy ? "Signing in…" : "Sign in"}
      </button>
    </form>
  );
}
