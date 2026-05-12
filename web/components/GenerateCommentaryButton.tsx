"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

type Props = {
  inputs_hash: string;
};

export function GenerateCommentaryButton({ inputs_hash }: Props) {
  const router = useRouter();
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const generate = async () => {
    setIsLoading(true);
    setError(null);
    try {
      const res = await fetch(`/api/explanation/${inputs_hash}`, {
        method: "POST",
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(
          typeof body.detail === "string" ? body.detail : `status ${res.status}`,
        );
      }
      // Refresh re-renders the page server-side, which now reads the new
      // explanation row from the DB. The button unmounts as a result.
      router.refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "unknown error");
      setIsLoading(false);
    }
  };

  return (
    <div className="flex items-center gap-3">
      <button
        type="button"
        onClick={generate}
        disabled={isLoading}
        className="inline-flex items-center gap-2 rounded-md border border-zinc-300 bg-white px-3.5 py-2 text-sm font-medium text-zinc-700 shadow-sm transition-colors hover:bg-zinc-50 disabled:cursor-not-allowed disabled:opacity-70"
      >
        {isLoading ? (
          <Spinner />
        ) : (
          <SparkleIcon className="h-4 w-4 text-zinc-500" />
        )}
        <span>
          {isLoading ? "Generating commentary…" : "Generate AI commentary"}
        </span>
      </button>
      {error && (
        <p className="text-xs text-red-600">
          Failed: {error}{" "}
          <button
            type="button"
            onClick={generate}
            className="underline hover:text-red-800"
          >
            retry
          </button>
        </p>
      )}
    </div>
  );
}

function Spinner() {
  return (
    <svg
      className="h-4 w-4 animate-spin text-zinc-500"
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden
    >
      <circle
        cx="12"
        cy="12"
        r="10"
        stroke="currentColor"
        strokeOpacity="0.25"
        strokeWidth="4"
      />
      <path
        d="M22 12a10 10 0 0 1-10 10"
        stroke="currentColor"
        strokeWidth="4"
        strokeLinecap="round"
      />
    </svg>
  );
}

function SparkleIcon({ className }: { className?: string }) {
  return (
    <svg
      className={className}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      <path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1" />
    </svg>
  );
}
