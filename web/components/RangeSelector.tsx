"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useTransition } from "react";
import { DEFAULT_RANGE, RANGE_CHOICES, type Range } from "@/lib/range";

const LABELS: Record<Range, string> = {
  "2y": "2Y",
  "5y": "5Y",
  "10y": "10Y",
  all: "All",
};

type Props = {
  range: Range;
};

export function RangeSelector({ range }: Props) {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const [isPending, startTransition] = useTransition();

  const select = (next: Range) => {
    const params = new URLSearchParams(searchParams);
    if (next === DEFAULT_RANGE) {
      params.delete("range");
    } else {
      params.set("range", next);
    }
    const qs = params.toString();
    startTransition(() => {
      router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
    });
  };

  return (
    <div className="flex items-center gap-2 text-xs text-zinc-500">
      <span className="uppercase tracking-wide">History</span>
      <div className="inline-flex rounded-md border border-zinc-200 p-0.5">
        {RANGE_CHOICES.map((r) => {
          const active = r === range;
          return (
            <button
              key={r}
              type="button"
              onClick={() => select(r)}
              disabled={isPending}
              className={`rounded px-2.5 py-0.5 font-medium transition-colors ${
                active
                  ? "bg-zinc-900 text-white"
                  : "text-zinc-600 hover:bg-zinc-100"
              }`}
            >
              {LABELS[r]}
            </button>
          );
        })}
      </div>
    </div>
  );
}
