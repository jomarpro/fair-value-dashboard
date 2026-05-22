"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useMemo, useTransition } from "react";
import { groupRegressorsForPair } from "@/lib/regressors";

type Props = {
  pair: string;
  selectedRegressors: string[];
  fitWindowY: number;
  modelKind: string;
};

const WINDOW_CHOICES = [2, 5, 10, 15];
const MODEL_CHOICES: ReadonlyArray<{ id: string; label: string }> = [
  { id: "ols", label: "OLS" },
  { id: "gam", label: "GAM" },
];

function buildHref(
  pair: string,
  regressors: string[],
  window: number,
  model: string,
  carry: URLSearchParams,
): string {
  // Start from the current params so unrelated state (e.g. ?range=) survives
  // sidebar interactions. Sort + dedupe regressors so the URL is canonical —
  // same selections always yield the same href, regardless of click order.
  const params = new URLSearchParams(carry);
  const cleaned = Array.from(new Set(regressors)).sort();
  if (cleaned.length > 0) params.set("regressors", cleaned.join(","));
  else params.delete("regressors");
  params.set("window", String(window));
  // Default 'ols' isn't carried so /pair?regressors=...&window=10 stays the
  // canonical-shape URL. Anything else is sticky.
  if (model && model !== "ols") params.set("model", model);
  else params.delete("model");
  return `/${pair}?${params.toString()}`;
}

export function Sidebar({
  pair,
  selectedRegressors,
  fitWindowY,
  modelKind,
}: Props) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [isPending, startTransition] = useTransition();
  const selected = useMemo(() => new Set(selectedRegressors), [selectedRegressors]);
  const groups = useMemo(() => groupRegressorsForPair(pair), [pair]);

  const navigate = (next: string[], window: number, model: string) => {
    if (next.length === 0) return; // a fit needs ≥1 regressor; ignore the toggle
    startTransition(() => {
      router.replace(buildHref(pair, next, window, model, searchParams), {
        scroll: false,
      });
    });
  };

  const toggleRegressor = (id: string) => {
    const next = selected.has(id)
      ? selectedRegressors.filter((r) => r !== id)
      : [...selectedRegressors, id];
    navigate(next, fitWindowY, modelKind);
  };

  const setWindow = (w: number) => navigate(selectedRegressors, w, modelKind);
  const setModel = (m: string) => navigate(selectedRegressors, fitWindowY, m);

  return (
    <aside className="w-full shrink-0 space-y-6 text-sm md:w-52">
      <section>
        <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-zinc-500">
          Fit window
        </h2>
        <div className="inline-flex rounded-md border border-zinc-200 p-0.5">
          {WINDOW_CHOICES.map((w) => {
            const active = w === fitWindowY;
            return (
              <button
                key={w}
                type="button"
                onClick={() => setWindow(w)}
                disabled={isPending}
                className={`rounded px-3 py-1 text-xs font-medium transition-colors ${
                  active
                    ? "bg-zinc-900 text-white"
                    : "text-zinc-700 hover:bg-zinc-100"
                }`}
              >
                {w}y
              </button>
            );
          })}
        </div>
      </section>

      <section>
        <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-zinc-500">
          Model
        </h2>
        <div className="inline-flex rounded-md border border-zinc-200 p-0.5">
          {MODEL_CHOICES.map((m) => {
            const active = m.id === modelKind;
            return (
              <button
                key={m.id}
                type="button"
                onClick={() => setModel(m.id)}
                disabled={isPending}
                className={`rounded px-3 py-1 text-xs font-medium transition-colors ${
                  active
                    ? "bg-zinc-900 text-white"
                    : "text-zinc-700 hover:bg-zinc-100"
                }`}
              >
                {m.label}
              </button>
            );
          })}
        </div>
        <p className="mt-1 font-mono text-[10px] uppercase tracking-wide text-zinc-400">
          monthly
        </p>
      </section>

      <section>
        <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-zinc-500">
          Regressors{" "}
          <span className="font-normal text-zinc-400">({selected.size})</span>
        </h2>
        <div className="max-h-72 space-y-4 overflow-y-auto rounded-md border border-zinc-200 p-3 md:max-h-none md:border-0 md:p-0">
          {groups.map((g) => (
            <div key={g.heading}>
              <div className="mb-1 text-xs font-medium text-zinc-600">
                {g.heading}
              </div>
              <ul className="space-y-0.5">
                {g.regressors.map((r) => {
                  const checked = selected.has(r.id);
                  return (
                    <li key={r.id}>
                      <label className="flex cursor-pointer items-center gap-2 rounded px-1 py-0.5 hover:bg-zinc-50">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleRegressor(r.id)}
                          disabled={isPending}
                          className="h-3.5 w-3.5"
                        />
                        <span className="text-xs text-zinc-700">{r.label}</span>
                      </label>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </div>
      </section>

      {isPending && (
        <div className="text-xs text-zinc-500" role="status">
          Fitting…
        </div>
      )}
    </aside>
  );
}
