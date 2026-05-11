// POST /api/fit
//
// Thin wrapper around getOrFitSpec so the sidebar (and any future external
// caller) doesn't have to talk to FastAPI directly. The pair page calls
// getOrFitSpec server-side instead of going through this handler — same
// underlying lookup, one less HTTP hop on SSR.

import type { NextRequest } from "next/server";
import {
  type NormalizedSpec,
  SpecError,
  getOrFitSpec,
  normalizeSpec,
} from "@/lib/fit";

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

  try {
    return Response.json(await getOrFitSpec(spec));
  } catch (e) {
    if (e instanceof SpecError) {
      return Response.json({ detail: e.message }, { status: e.status });
    }
    throw e;
  }
}
