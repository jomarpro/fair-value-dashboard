// Spec normalization + cache-or-fit lookup shared by /api/fit and the pair
// page (which calls it directly to keep SSR fast). normalizeSpec mirrors
// python/ml/runner.normalize_spec so a spec normalized here matches what
// Python persisted, and the column-keyed cache lookup succeeds.

import { pool } from "@/lib/db";
import type { FitState } from "@/lib/fairValue";

export type FitRow = {
  inputs_hash: string;
  pair: string;
  regressors: string[];
  frequency: string;
  fit_window_y: number;
  model_kind: string;
  model_version: string;
  data_asof: string;
  fit_state: FitState;
  diagnostics: Record<string, number | null>;
  is_canonical: boolean;
};

export type SpecInput = {
  pair: string;
  regressors: readonly string[];
  frequency?: string;
  fit_window_y?: number;
  model_kind?: string;
  model_version?: string;
};

export type NormalizedSpec = {
  pair: string;
  regressors: string[];
  frequency: string;
  fit_window_y: number;
  model_kind: string;
  model_version: string;
};

// Keep in lockstep with the MODEL_VERSION constants in python/ml/*.
// Bumping a model version on the Python side requires a bump here so the
// route handler's cache lookup queries the right rows.
const MODEL_VERSIONS: Record<string, string> = {
  ols: "ols-v1",
  gam: "gam-v1",
};

const SUPPORTED_MODEL_KINDS = Object.keys(MODEL_VERSIONS);
const SUPPORTED_FREQUENCIES = ["monthly"];
const FIT_WINDOW_MIN = 2;
const FIT_WINDOW_MAX = 30;
const DEFAULT_FREQUENCY = "monthly";
const DEFAULT_FIT_WINDOW_Y = 10;
const DEFAULT_MODEL_KIND = "ols";

export class SpecError extends Error {
  readonly status: number;
  constructor(message: string, status = 400) {
    super(message);
    this.status = status;
  }
}

export function normalizeSpec(input: SpecInput): NormalizedSpec {
  if (typeof input?.pair !== "string" || !/^[A-Za-z]{6}$/.test(input.pair)) {
    throw new SpecError("pair must be a 6-letter code");
  }
  if (!Array.isArray(input.regressors) || input.regressors.length === 0) {
    throw new SpecError("regressors must be a non-empty list");
  }
  if (input.regressors.some((r) => typeof r !== "string" || r.length === 0)) {
    throw new SpecError("regressors must contain non-empty strings");
  }

  const frequency = input.frequency ?? DEFAULT_FREQUENCY;
  if (!SUPPORTED_FREQUENCIES.includes(frequency)) {
    throw new SpecError(`unsupported frequency '${frequency}'`);
  }

  const fit_window_y = input.fit_window_y ?? DEFAULT_FIT_WINDOW_Y;
  if (
    !Number.isInteger(fit_window_y) ||
    fit_window_y < FIT_WINDOW_MIN ||
    fit_window_y > FIT_WINDOW_MAX
  ) {
    throw new SpecError(
      `fit_window_y must be an integer in [${FIT_WINDOW_MIN}, ${FIT_WINDOW_MAX}]`,
    );
  }

  const model_kind = input.model_kind ?? DEFAULT_MODEL_KIND;
  if (!SUPPORTED_MODEL_KINDS.includes(model_kind)) {
    throw new SpecError(
      `unsupported model_kind '${model_kind}'; supported: ${SUPPORTED_MODEL_KINDS.join(", ")}`,
    );
  }

  const model_version = input.model_version ?? MODEL_VERSIONS[model_kind];

  // Sort + dedupe so the row's TEXT[] equals what Python persisted (which
  // sorts + dedupes via shared/hashing._normalize before insert).
  const regressors = Array.from(new Set(input.regressors)).sort();

  return {
    pair: input.pair.toUpperCase(),
    regressors,
    frequency,
    fit_window_y,
    model_kind,
    model_version,
  };
}

const FASTAPI_URL = process.env.FASTAPI_URL ?? "http://localhost:8000";

export type CachedFit = FitRow & { cache: "hit" | "miss" };

async function lookupCached(spec: NormalizedSpec): Promise<FitRow | null> {
  const { rows } = await pool.query<FitRow>(
    `SELECT inputs_hash, pair, regressors, frequency, fit_window_y,
            model_kind, model_version, data_asof, fit_state, diagnostics,
            is_canonical
     FROM fx_fair_value_fits
     WHERE pair = $1
       AND regressors = $2::text[]
       AND frequency = $3
       AND fit_window_y = $4
       AND model_kind = $5
       AND model_version = $6
     ORDER BY data_asof DESC
     LIMIT 1`,
    [
      spec.pair,
      spec.regressors,
      spec.frequency,
      spec.fit_window_y,
      spec.model_kind,
      spec.model_version,
    ],
  );
  return rows[0] ?? null;
}

async function fitViaFastAPI(spec: NormalizedSpec): Promise<FitRow> {
  const res = await fetch(`${FASTAPI_URL}/fit`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(spec),
  });
  if (!res.ok) {
    // FastAPI returns {detail: "..."} for HTTPExceptions; pass it through so
    // callers (route handler, server page) surface the same message rather
    // than a generic 502.
    const detail = await res.json().catch(() => ({ detail: res.statusText }));
    throw new SpecError(
      `fit service ${res.status}: ${detail.detail ?? res.statusText}`,
      res.status === 422 ? 422 : 502,
    );
  }
  return (await res.json()) as FitRow;
}

export async function getOrFitSpec(spec: NormalizedSpec): Promise<CachedFit> {
  const cached = await lookupCached(spec);
  if (cached) return { ...cached, cache: "hit" };
  const fresh = await fitViaFastAPI(spec);
  return { ...fresh, cache: "miss" };
}
