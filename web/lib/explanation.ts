// Read-side access to model_explanations. Mirrors the structured output
// in python/ml/explain.py's _OUTPUT_TOOL; both sides must agree on keys.

import { pool } from "@/lib/db";

export type ExplanationOutput = {
  strengths: string[];
  risks: string[];
  when_this_breaks: string[];
  verdict_sentence: string;
};

export type ExplanationRow = {
  inputs_hash: string;
  llm_model: string;
  prompt_version: string;
  facts_version: string;
  output: ExplanationOutput;
  generated_at: string;
};

export async function loadExplanation(
  inputs_hash: string,
): Promise<ExplanationRow | null> {
  const { rows } = await pool.query<ExplanationRow>(
    `SELECT inputs_hash, llm_model, prompt_version, facts_version,
            output, generated_at
     FROM model_explanations
     WHERE inputs_hash = $1`,
    [inputs_hash],
  );
  return rows[0] ?? null;
}

/**
 * The LLM occasionally leaks a markdown blockquote prefix into the verdict
 * sentence (`">` at the start). Strip any opening punctuation before the
 * first alphanumeric character so the rendered text reads cleanly.
 */
export function cleanVerdict(s: string): string {
  return s.replace(/^[^A-Za-z0-9]+/, "").trim();
}
