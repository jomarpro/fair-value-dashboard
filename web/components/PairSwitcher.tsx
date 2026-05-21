"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useTransition } from "react";

type Props = {
  current: string;
  pairs: string[];
};

function formatPair(pair: string): string {
  return `${pair.slice(0, 3)}/${pair.slice(3)}`;
}

export function PairSwitcher({ current, pairs }: Props) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [isPending, startTransition] = useTransition();

  const onChange = (next: string) => {
    if (next === current) return;
    // Drop pair-specific spec params (regressors, window) — they only make
    // sense for the current pair. Preserve range so a 5y zoom stays put when
    // switching pairs.
    const params = new URLSearchParams();
    const range = searchParams.get("range");
    if (range) params.set("range", range);
    const qs = params.toString();
    startTransition(() => {
      router.push(qs ? `/${next}?${qs}` : `/${next}`);
    });
  };

  return (
    <span className="relative inline-flex items-baseline">
      <select
        value={current}
        onChange={(e) => onChange(e.target.value)}
        disabled={isPending}
        aria-label="Switch currency pair"
        className="appearance-none bg-transparent pr-5 font-semibold tracking-tight outline-none focus:underline disabled:opacity-60"
      >
        {pairs.map((p) => (
          <option key={p} value={p}>
            {formatPair(p)}
          </option>
        ))}
      </select>
      <span
        aria-hidden
        className="pointer-events-none absolute right-0 top-1/2 -translate-y-1/2 text-zinc-400"
      >
        ▾
      </span>
    </span>
  );
}
