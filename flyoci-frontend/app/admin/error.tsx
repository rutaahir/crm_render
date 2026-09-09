"use client";

import { useEffect } from "react";

export default function AdminError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error("Admin layout error:", error);
  }, [error]);

  return (
    <div className="flex min-h-screen items-center justify-center bg-[#F5F7FA] p-4">
      <div className="max-w-md text-center">
        <div className="mb-4">
          <div className="inline-flex h-12 w-12 items-center justify-center rounded-full bg-red-100">
            <span className="text-2xl text-red-600">⚠</span>
          </div>
        </div>
        <h1 className="mb-2 text-xl font-semibold text-slate-900">Something went wrong</h1>
        <p className="mb-4 text-sm text-slate-600">{error.message || "An unexpected error occurred"}</p>
        <button
          onClick={reset}
          className="inline-flex items-center gap-2 rounded-lg bg-[#009877] px-4 py-2 text-sm font-medium text-white hover:bg-[#00826b] transition-colors"
        >
          Try again
        </button>
      </div>
    </div>
  );
}
