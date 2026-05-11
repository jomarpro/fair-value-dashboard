// POST /api/fit
//
// Server-side adapter the dashboard uses to fetch a fit row for a given
// spec. Cache lookup is by spec columns (not by inputs_hash), so we don't
// need byte-for-byte canonical-JSON parity with the Python hasher — only
// that the spec is normalized the same way before the query. Sort+dedupe
// of regressors mirrors python/ml/runner.normalize_spec.

import type { NextRequest } from "next/server";
import { pool } from "@/lib/db";
import {
  type FitRow,
  type NormalizedSpec,
  SpecError,
  normalizeSpec,
} from "@/lib/fit";

const FASTAPI_URL = process.env.FASTAPI_URL ?? "http://localhost:8000";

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
    // FastAPI returns {detail: "..."} for HTTPExceptions; pass it through
    // so the caller sees the same message rather than a generic 502.
    const detail = await res.json().catch(() => ({ detail: res.statusText }));
    throw new SpecError(
      `fit service ${res.status}: ${detail.detail ?? res.statusText}`,
      res.status === 422 ? 422 : 502,
    );
  }
  return (await res.json()) as FitRow;
}

export async function POST(request: NextRequest) {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return Response.json({ detail: "invalid JSON body" }, { status: 400 });
  }

  let spec: NormalizedSpec;
  try {
    spec = normalizeSpec(body as Parameters<typeof normalizeSpec>[0]);
  } catch (e) {
    if (e instanceof SpecError) {
      return Response.json({ detail: e.message }, { status: e.status });
    }
    throw e;
  }

  const cached = await lookupCached(spec);
  if (cached) {
    return Response.json({ ...cached, cache: "hit" });
  }

  try {
    const fresh = await fitViaFastAPI(spec);
    return Response.json({ ...fresh, cache: "miss" });
  } catch (e) {
    if (e instanceof SpecError) {
      return Response.json({ detail: e.message }, { status: e.status });
    }
    throw e;
  }
}
