"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useId, useRef, useState } from "react";
import { Icon, Spinner } from "@/components/icons";
import { Notice } from "@/components/ui";
import type { UploadResult } from "@/lib/api/types";
import { errorFields, errorMessage, send } from "@/lib/browser/request";
import { MAX_UPLOAD_BYTES, MAX_UPLOAD_LABEL } from "@/lib/upload-limit";

function checkFile(file: File): string | null {
  const name = file.name.toLowerCase();
  if (!name.endsWith(".csv") && !name.endsWith(".xlsx")) {
    return "This file type is not accepted. Choose a .csv or .xlsx file.";
  }
  if (file.size === 0) return "This file is empty.";
  if (file.size > MAX_UPLOAD_BYTES) {
    return `This file is larger than ${MAX_UPLOAD_LABEL}. Remove unused sheets or columns and try again.`;
  }
  return null;
}

function fileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} bytes`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

const plural = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`;

export function UploadForm() {
  const router = useRouter();
  const inputId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const resultRef = useRef<HTMLDivElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<UploadResult | null>(null);

  function choose(next: File | null | undefined) {
    setResult(null);
    if (!next) return;
    const problem = checkFile(next);
    setError(problem);
    setFile(problem ? null : next);
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!file) {
      setError("Choose a .csv or .xlsx file first.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("file", file, file.name);
      const uploaded = await send<UploadResult>("POST", "/api/offers/upload", form);
      setResult(uploaded);
      setFile(null);
      if (inputRef.current) inputRef.current.value = "";
      router.refresh();
      requestAnimationFrame(() => resultRef.current?.focus());
    } catch (caught) {
      setError(errorFields(caught).file ?? errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  const errors = result?.errors ?? [];
  // An older backend changes student numbers on existing offers without sending this count.
  // A missing count is therefore unknown. It must not be read as "nothing was updated".
  const updated = result?.offers_updated;
  const added = result !== null && (result.offers_created > 0 || result.companies_created > 0);
  const nothingChanged = result !== null && !added && updated === 0;
  const nothingAdded = result !== null && !added && updated === undefined;

  return (
    <div>
      <form onSubmit={submit} noValidate>
        <label
          htmlFor={inputId}
          onDragOver={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragging(false);
            choose(event.dataTransfer.files[0]);
          }}
          className={`flex cursor-pointer flex-col items-center rounded-xl border-2 border-dashed px-4 py-8 text-center transition-colors focus-within:outline-3 focus-within:outline-offset-2 focus-within:outline-brand-700 ${
            dragging ? "border-brand-700 bg-brand-50" : "border-slate-400 bg-white hover:bg-slate-50"
          }`}
        >
          <Icon name="upload" className="size-8 text-brand-700" />
          <span className="mt-2 text-base font-semibold text-slate-900">
            {dragging ? "Drop the file here" : "Drag your sheet here, or choose a file"}
          </span>
          <span className="mt-1 text-sm text-slate-700">.csv or .xlsx, up to {MAX_UPLOAD_LABEL}</span>
          <input
            ref={inputRef}
            id={inputId}
            type="file"
            name="file"
            accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            className="sr-only"
            aria-describedby={error ? `${inputId}-error` : undefined}
            aria-invalid={Boolean(error)}
            onChange={(event) => choose(event.target.files?.[0])}
          />
        </label>

        {file ? (
          <p className="mt-3 flex flex-wrap items-center gap-2 text-slate-900">
            <Icon name="file" className="size-5 text-slate-700" />
            <span className="font-semibold break-all">{file.name}</span>
            <span className="text-sm text-slate-700">({fileSize(file.size)})</span>
          </p>
        ) : null}

        {error ? (
          <div id={`${inputId}-error`} className="mt-3">
            <Notice tone="error" role="alert" title="The sheet was not uploaded">
              {error}
            </Notice>
          </div>
        ) : null}

        <button type="submit" disabled={busy || !file} className="btn btn-primary mt-4 w-full sm:w-auto">
          {busy ? <Spinner className="size-4" /> : <Icon name="upload" className="size-4" />}
          {busy ? "Uploading…" : "Upload sheet"}
        </button>
        <p role="status" className="sr-only">
          {busy ? "Uploading your sheet." : ""}
        </p>
      </form>

      {result ? (
        <div ref={resultRef} tabIndex={-1} className="mt-6 outline-none" aria-labelledby="upload-result-title">
          <Notice tone={nothingChanged ? "warning" : nothingAdded ? "info" : "success"} role="status">
            <h2 id="upload-result-title" className="text-base font-semibold">
              {nothingChanged ? "Nothing was added or changed" : nothingAdded ? "Nothing new was added" : "Sheet uploaded"}
            </h2>
            <ul className="mt-1 list-disc space-y-0.5 pl-5">
              <li>{plural(result.offers_created, "offer", "offers")} added</li>
              <li>{plural(result.companies_created, "new company", "new companies")} added</li>
              <li>
                {updated === undefined
                  ? "The number of students on existing offers may have been updated. Check the dashboard."
                  : `${plural(updated, "existing offer", "existing offers")} updated with a new number of students`}
              </li>
              <li>
                {plural(result.rows_skipped, "row", "rows")} skipped
                {result.rows_skipped > 0 ? ". See the list below." : ""}
              </li>
            </ul>
            {added ? (
              <p className="mt-2">
                We have started checking the new companies. Their status shows as &ldquo;Not enough information&rdquo;
                until the first check finishes.
              </p>
            ) : null}
          </Notice>

          {errors.length > 0 ? (
            <div className="mt-4">
              <h3 className="font-semibold text-slate-900">Rows that were skipped</h3>
              <p className="text-sm text-slate-700">Fix these rows in your sheet and upload it again. Rows already added will not be added twice.</p>
              <div className="card mt-2 overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-slate-200 bg-slate-50">
                    <tr>
                      <th scope="col" className="w-20 px-4 py-2 font-semibold">Row</th>
                      <th scope="col" className="px-4 py-2 font-semibold">What is wrong</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200">
                    {errors.map((item, index) => (
                      <tr key={`${item.row}-${index}`}>
                        <td className="px-4 py-2 tabular-nums">{item.row}</td>
                        <td className="px-4 py-2 break-words">{item.message}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}

          <Link href="/" className="btn btn-primary mt-4">
            Go to the dashboard
            <Icon name="arrow-right" className="size-4" />
          </Link>
        </div>
      ) : null}
    </div>
  );
}
