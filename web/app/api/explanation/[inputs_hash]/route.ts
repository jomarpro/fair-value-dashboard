// POST /api/explanation/[inputs_hash]
//
// Thin wrapper around FastAPI's /explanation endpoint. Idempotent: a second
// call with the same hash returns the cached row without re-spending on the
// LLM. The browser's <GenerateCommentaryButton> calls this on click.

import type { NextRequest } from "next/server";

const FASTAPI_URL = process.env.FASTAPI_URL ?? "http://localhost:8000";

export async function POST(
  _request: NextRequest,
  context: RouteContext<"/api/explanation/[inputs_hash]">,
) {
  const { inputs_hash } = await context.params;
  if (!/^[0-9a-f]{64}$/.test(inputs_hash)) {
    return Response.json(
      { detail: "inputs_hash must be a 64-char hex string" },
      { status: 400 },
    );
  }

  const res = await fetch(`${FASTAPI_URL}/explanation`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ inputs_hash }),
  });
  if (!res.ok) {
    const detail = await res
      .json()
      .catch(() => ({ detail: res.statusText }));
    return Response.json(
      { detail: detail.detail ?? res.statusText },
      { status: res.status === 422 ? 422 : res.status === 503 ? 503 : 502 },
    );
  }
  return Response.json(await res.json());
}
