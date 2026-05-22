// Predict + bands from a fit_state JSONB blob. fit_state is persisted by
// Python (statsmodels for OLS, pygam for GAM); the math is small and pure
// so the dashboard derives forecasts on the server without hitting Python.
//
// Shape is a discriminated union — OLS carries coefficients + covariance,
// GAM carries per-feature 1-D grids of the partial effect and stderr.

export type OlsFitState = {
  model_version: string;
  coef_names: string[];
  coefficients: Record<string, number>;
  cov_matrix: number[][];
  residual_std: number;
  n_obs: number;
  df_resid: number;
};

export type GamFeatureGrid = {
  name: string;
  x_min: number;
  x_max: number;
  y_grid: number[];
  stderr_grid: number[];
};

export type GamFitState = {
  model_version: string;
  feature_names: string[];
  x_base: number[];
  intercept_effective: number;
  feature_grids: GamFeatureGrid[];
  residual_std: number;
  n_obs: number;
};

export type FitState = OlsFitState | GamFitState;

const Z_95 = 1.96;

function isGam(fit: FitState): fit is GamFitState {
  return "feature_grids" in fit;
}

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

function predictOls(
  fit: OlsFitState,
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
  return { predLogReturn, predStd: Math.sqrt(variance) };
}

// Linear interpolation over a uniform grid spanning [x_min, x_max].
// Out-of-range inputs are clamped to the grid edges rather than
// extrapolated — splines are unreliable outside their training support.
function interpUniform(
  x: number,
  x_min: number,
  x_max: number,
  ys: readonly number[],
): number {
  const n = ys.length;
  if (n === 0) return 0;
  if (n === 1 || x_max <= x_min) return ys[0];
  const xc = Math.max(x_min, Math.min(x_max, x));
  const t = ((xc - x_min) / (x_max - x_min)) * (n - 1);
  const i = Math.floor(t);
  if (i >= n - 1) return ys[n - 1];
  const frac = t - i;
  return ys[i] * (1 - frac) + ys[i + 1] * frac;
}

function predictGam(
  fit: GamFitState,
  regressors: Record<string, number>,
): PredictionPoint {
  // Total = intercept_effective + sum_i g_i(x_i) where g_i is the partial
  // effect centered at x_base[i]; g_i(x_base[i]) ≈ 0 by construction.
  // Variance is approximated as residual_var + sum_i stderr_i(x_i)^2,
  // assuming term posteriors are independent (good enough for bands).
  let predLogReturn = fit.intercept_effective;
  let varSum = fit.residual_std * fit.residual_std;
  for (const grid of fit.feature_grids) {
    const x = regressors[grid.name];
    if (x === undefined || Number.isNaN(x)) {
      throw new Error(`missing regressor ${grid.name}`);
    }
    predLogReturn += interpUniform(x, grid.x_min, grid.x_max, grid.y_grid);
    const stderr = interpUniform(x, grid.x_min, grid.x_max, grid.stderr_grid);
    varSum += stderr * stderr;
  }
  return { predLogReturn, predStd: Math.sqrt(varSum) };
}

export function predictLogReturn(
  fit: FitState,
  regressors: Record<string, number>,
): PredictionPoint {
  return isGam(fit) ? predictGam(fit, regressors) : predictOls(fit, regressors);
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
