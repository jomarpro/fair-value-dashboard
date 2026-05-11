// OLS predict + bands ported from python/ml/fit_ols.py.
// fit_state is JSONB persisted from statsmodels; the math is small and pure
// so the dashboard derives forecasts on the server without hitting Python.

export type FitState = {
  model_version: string;
  coef_names: string[];
  coefficients: Record<string, number>;
  cov_matrix: number[][];
  residual_std: number;
  n_obs: number;
  df_resid: number;
};

const Z_95 = 1.96;

function dot(a: readonly number[], b: readonly number[]): number {
  if (a.length !== b.length) throw new Error("dot: length mismatch");
  let s = 0;
  for (let i = 0; i < a.length; i++) s += a[i] * b[i];
  return s;
}

function matVec(M: readonly (readonly number[])[], v: readonly number[]): number[] {
  return M.map((row) => dot(row, v));
}

export type PredictionPoint = {
  predLogReturn: number;
  predStd: number;
};

export function predictLogReturn(
  fit: FitState,
  regressors: Record<string, number>,
): PredictionPoint {
  // Build x = [1, x_1, ..., x_k] in coef_names order.
  const x = fit.coef_names.map((name) => {
    if (name === "const") return 1;
    const v = regressors[name];
    if (v === undefined || Number.isNaN(v)) {
      throw new Error(`missing regressor ${name}`);
    }
    return v;
  });

  const beta = fit.coef_names.map((name) => fit.coefficients[name]);
  const predLogReturn = dot(x, beta);

  // Var(prediction for new obs) = x·Σ·x^T + σ²  (prediction interval, not just CI)
  const Sx = matVec(fit.cov_matrix, x);
  const xSx = dot(x, Sx);
  const variance = xSx + fit.residual_std * fit.residual_std;
  const predStd = Math.sqrt(variance);
  return { predLogReturn, predStd };
}

export type ProjectedPrice = {
  date: string;
  actual: number | null;
  central: number;
  lower: number;
  upper: number;
};

/**
 * Walk historical regressors and produce a model-implied fair-value path.
 * For each period t we anchor on actual price_{t-1} and exponentiate the
 * predicted log-return — so the chart shows "given the prior close and
 * current macros, what does the model say this period's price should be?"
 */
export function projectPath(
  fit: FitState,
  prices: ReadonlyArray<{ date: string; price: number }>,
  regressorsByDate: ReadonlyMap<string, Record<string, number>>,
): ProjectedPrice[] {
  const out: ProjectedPrice[] = [];
  for (let i = 1; i < prices.length; i++) {
    const prev = prices[i - 1];
    const curr = prices[i];
    const regs = regressorsByDate.get(curr.date);
    if (!regs) continue;
    let prediction: PredictionPoint;
    try {
      prediction = predictLogReturn(fit, regs);
    } catch {
      continue;
    }
    const central = prev.price * Math.exp(prediction.predLogReturn);
    const upper = prev.price * Math.exp(prediction.predLogReturn + Z_95 * prediction.predStd);
    const lower = prev.price * Math.exp(prediction.predLogReturn - Z_95 * prediction.predStd);
    out.push({
      date: curr.date,
      actual: curr.price,
      central,
      lower,
      upper,
    });
  }
  return out;
}
