"use client";

import { useEffect } from "react";
import { Icon } from "@/components/icons";

export default function PageError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <div role="alert" className="card mx-auto max-w-xl border-red-300 bg-red-50 p-6 text-red-900">
      <h1 className="flex items-center gap-2 text-xl font-bold">
        <Icon name="warning" />
        Something went wrong
      </h1>
      <p className="mt-2">This page could not be shown. Your data is safe. Please try again.</p>
      <button type="button" onClick={reset} className="btn btn-secondary mt-4">
        <Icon name="refresh" className="size-4" />
        Try again
      </button>
    </div>
  );
}
