"use client";

import { useRouter } from "next/navigation";
import { useId, useState } from "react";
import { Spinner } from "@/components/icons";
import { Field, Notice } from "@/components/ui";
import { OUTCOMES, type OfferOut, type Outcome } from "@/lib/api/types";
import { errorFields, errorMessage, send } from "@/lib/browser/request";
import { OUTCOME_HELP, OUTCOME_LABELS } from "@/lib/status";

/** Records what finally happened to one offer: honoured, delayed or cancelled, with an optional note. */
export function OutcomeForm({ offer }: { offer: OfferOut }) {
  const router = useRouter();
  const id = useId();
  const [open, setOpen] = useState(false);
  const [outcome, setOutcome] = useState<Outcome | null>(offer.outcome);
  const [note, setNote] = useState(offer.outcome_note ?? "");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});

  if (!open) {
    return (
      <div>
        <button type="button" className="btn btn-secondary" onClick={() => { setOpen(true); setSaved(false); }}>
          {offer.outcome ? "Change outcome" : "Record outcome"}
          <span className="sr-only"> for {offer.role}</span>
        </button>
        <p role="status" className="mt-1 text-sm font-medium text-emerald-900">
          {saved ? "Outcome saved." : ""}
        </p>
      </div>
    );
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    if (!outcome) {
      setFields({ outcome: "Choose what happened." });
      return;
    }
    setFields({});
    setBusy(true);
    try {
      const body = note.trim() ? { outcome, note: note.trim() } : { outcome };
      await send<OfferOut>("POST", `/api/offers/${encodeURIComponent(String(offer.id))}/outcome`, body);
      setSaved(true);
      setOpen(false);
      router.refresh();
    } catch (caught) {
      const fromApi = errorFields(caught);
      setFields(fromApi);
      if (!fromApi.outcome && !fromApi.note) setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} noValidate className="mt-1 space-y-3 rounded-lg border border-slate-300 bg-slate-50 p-3">
      <fieldset aria-describedby={fields.outcome ? `${id}-outcome-error` : undefined}>
        <legend className="mb-1 text-sm font-semibold text-slate-900">What happened with this offer?</legend>
        <div className="grid gap-2 sm:grid-cols-3">
          {OUTCOMES.map((value) => (
            <label
              key={value}
              className="flex min-h-11 cursor-pointer items-start gap-2 rounded-lg border border-slate-400 bg-white p-2.5 has-checked:border-brand-700 has-checked:bg-brand-50"
            >
              <input
                type="radio"
                name={`${id}-outcome`}
                value={value}
                checked={outcome === value}
                onChange={() => setOutcome(value)}
                className="mt-1 size-4 accent-brand-700"
              />
              <span>
                <span className="block text-sm font-semibold text-slate-900">{OUTCOME_LABELS[value]}</span>
                <span className="block text-sm text-slate-700">{OUTCOME_HELP[value]}</span>
              </span>
            </label>
          ))}
        </div>
        {fields.outcome ? (
          <p id={`${id}-outcome-error`} className="mt-1 text-sm font-medium text-red-800">
            {fields.outcome}
          </p>
        ) : null}
      </fieldset>
      <Field id={`${id}-note`} label="Note (optional)" hint="For example, the new joining date or what HR told you." error={fields.note}>
        {(props) => (
          <textarea {...props} rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} className="input" />
        )}
      </Field>
      {error ? (
        <Notice tone="error" role="alert">
          {error}
        </Notice>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={busy} className="btn btn-primary">
          {busy ? <Spinner className="size-4" /> : null}
          {busy ? "Saving…" : "Save outcome"}
        </button>
        <button type="button" disabled={busy} className="btn btn-secondary" onClick={() => setOpen(false)}>
          Cancel
        </button>
      </div>
    </form>
  );
}
