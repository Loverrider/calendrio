// Dense Levenberg-Marquardt for small nonlinear least-squares problems (tens to a few hundred unknowns,
// thousands of residuals). Minimises 0.5 * sum(r_i^2) of the residual function plus optional soft priors.
//
//  - Jacobian: analytic callback (row-major m x n) or forward differences.
//  - Robust loss: Huber per residual (delta > 0 and finite), applied as r~ = sign(r) sqrt(2 d |r| - d^2) so that
//    0.5 r~^2 is the Huber cost; Jacobian rows are scaled consistently.
//  - Bounds: soft priors (extra residuals (x_i - mean) / sigma) and/or hard clamping of the step (box).
//  - Damping: Marquardt scaling (diag of J^T J), gain-ratio schedule of Nielsen.
//  - The normal equations exploit row sparsity of J, so problems where each residual touches few unknowns
//    are cheap to assemble.

export type LMPrior = { index: number; mean: number; sigma: number };

export type LMOptions = {
  maxIterations?: number;
  // Stop when the relative cost decrease of an accepted step is below this.
  ftol?: number;
  // Stop when the step is below xtol * (|x| + xtol).
  xtol?: number;
  // Stop when max |gradient| is below this.
  gtol?: number;
  initialLambda?: number;
  // Analytic Jacobian of the (non-robust, non-prior) residuals, m x n row-major. Forward differences if absent.
  jacobian?: (x: Float64Array, residuals: Float64Array) => Float64Array;
  // Relative step of the forward differences.
  epsilon?: number;
  priors?: LMPrior[];
  lower?: ArrayLike<number>;
  upper?: ArrayLike<number>;
  // Per-parameter cap on the absolute change in one iteration (trust region by clipping). Infinity = no cap.
  maxStep?: ArrayLike<number>;
  // One value for all residuals or one per residual; <= 0 or Infinity disables the robust loss for that residual.
  huber?: number | ArrayLike<number>;
};

export type LMResult = {
  x: Float64Array;
  initialCost: number;
  cost: number;
  // sqrt(2 * cost / m) over residuals and priors.
  rms: number;
  iterations: number;
  evaluations: number;
  converged: boolean;
  reason: 'ftol' | 'xtol' | 'gtol' | 'max-iterations' | 'stalled';
};

export type ResidualFunction = (x: Float64Array) => ArrayLike<number>;

export function solveCholesky(a: Float64Array, b: Float64Array, n: number): Float64Array | undefined {
  // In-place lower Cholesky of the symmetric matrix a (row-major n x n, lower triangle used).
  const l = Float64Array.from(a);
  for (let j = 0; j < n; j++) {
    let diagonal = l[j * n + j];
    for (let k = 0; k < j; k++) diagonal -= l[j * n + k] * l[j * n + k];
    if (!(diagonal > 1e-300)) return undefined;
    const root = Math.sqrt(diagonal);
    l[j * n + j] = root;
    for (let i = j + 1; i < n; i++) {
      let sum = l[i * n + j];
      for (let k = 0; k < j; k++) sum -= l[i * n + k] * l[j * n + k];
      l[i * n + j] = sum / root;
    }
  }
  const y = Float64Array.from(b);
  for (let i = 0; i < n; i++) {
    let sum = y[i];
    for (let k = 0; k < i; k++) sum -= l[i * n + k] * y[k];
    y[i] = sum / l[i * n + i];
  }
  for (let i = n - 1; i >= 0; i--) {
    let sum = y[i];
    for (let k = i + 1; k < n; k++) sum -= l[k * n + i] * y[k];
    y[i] = sum / l[i * n + i];
  }
  return y;
}

export function levenbergMarquardt(residualFunction: ResidualFunction, x0: ArrayLike<number>, options: LMOptions = {}): LMResult {
  const n = x0.length;
  const {
    maxIterations = 100, ftol = 1e-9, xtol = 1e-9, gtol = 1e-10, initialLambda = 1e-3, epsilon = 1e-6,
    priors = [], lower, upper, maxStep, huber,
  } = options;
  const x = Float64Array.from(x0);
  let evaluations = 0;

  const huberAt = (i: number) => {
    const d = typeof huber === 'number' ? huber : huber ? huber[i] : 0;
    return d > 0 && Number.isFinite(d) ? d : 0;
  };
  // Residuals after the robust transform, followed by the priors.
  const evaluate = (point: Float64Array): Float64Array => {
    evaluations++;
    const raw = residualFunction(point);
    const m = raw.length;
    const out = new Float64Array(m + priors.length);
    for (let i = 0; i < m; i++) {
      const r = raw[i], d = huber === undefined ? 0 : huberAt(i);
      out[i] = d > 0 && Math.abs(r) > d ? Math.sign(r) * Math.sqrt(2 * d * Math.abs(r) - d * d) : r;
    }
    for (let k = 0; k < priors.length; k++) out[m + k] = (point[priors[k].index] - priors[k].mean) / priors[k].sigma;
    return out;
  };
  const costOf = (r: Float64Array) => {
    let sum = 0;
    for (let i = 0; i < r.length; i++) sum += r[i] * r[i];
    return sum / 2;
  };
  const clampPoint = (point: Float64Array) => {
    if (lower) for (let i = 0; i < n; i++) if (point[i] < lower[i]) point[i] = lower[i];
    if (upper) for (let i = 0; i < n; i++) if (point[i] > upper[i]) point[i] = upper[i];
  };

  clampPoint(x);
  let r = evaluate(x);
  const m = r.length - priors.length;
  const totalRows = r.length;
  let cost = costOf(r);
  const initialCost = cost;
  const result = (iterations: number, converged: boolean, reason: LMResult['reason']): LMResult => ({
    x, initialCost, cost, rms: Math.sqrt(2 * cost / Math.max(1, totalRows)), iterations, evaluations, converged, reason,
  });
  if (n === 0 || !Number.isFinite(cost)) return result(0, false, 'stalled');

  const jacobian = new Float64Array(totalRows * n);
  const computeJacobian = () => {
    jacobian.fill(0);
    if (options.jacobian) {
      const analytic = options.jacobian(x, r);
      for (let i = 0; i < m; i++) {
        const d = huber === undefined ? 0 : huberAt(i);
        let factor = 1;
        // r holds the transformed residual r~; d r~ / d r = d / r~ where the loss is in its linear regime (r~ > d).
        if (d > 0 && Math.abs(r[i]) > d) factor = d / Math.abs(r[i]);
        for (let j = 0; j < n; j++) jacobian[i * n + j] = analytic[i * n + j] * factor;
      }
    } else {
      const probe = Float64Array.from(x);
      for (let j = 0; j < n; j++) {
        const h = epsilon * Math.max(1, Math.abs(x[j]));
        probe[j] = x[j] + h;
        const shifted = evaluate(probe);
        probe[j] = x[j];
        for (let i = 0; i < m; i++) jacobian[i * n + j] = (shifted[i] - r[i]) / h;
      }
    }
    for (let k = 0; k < priors.length; k++) jacobian[(m + k) * n + priors[k].index] = 1 / priors[k].sigma;
  };

  let lambda = initialLambda;
  let nu = 2;
  const hessian = new Float64Array(n * n);
  const gradient = new Float64Array(n);
  const nonzero = new Int32Array(n);
  for (let iteration = 1; iteration <= maxIterations; iteration++) {
    computeJacobian();
    hessian.fill(0);
    gradient.fill(0);
    for (let i = 0; i < totalRows; i++) {
      let count = 0;
      const row = i * n;
      for (let j = 0; j < n; j++) if (jacobian[row + j] !== 0) nonzero[count++] = j;
      for (let a = 0; a < count; a++) {
        const ja = nonzero[a], va = jacobian[row + ja];
        gradient[ja] += va * r[i];
        for (let b = a; b < count; b++) hessian[ja * n + nonzero[b]] += va * jacobian[row + nonzero[b]];
      }
    }
    for (let a = 0; a < n; a++) for (let b = a + 1; b < n; b++) hessian[b * n + a] = hessian[a * n + b];
    let gmax = 0;
    for (let a = 0; a < n; a++) gmax = Math.max(gmax, Math.abs(gradient[a]));
    if (gmax < gtol) return result(iteration - 1, true, 'gtol');

    let accepted = false;
    for (let attempt = 0; attempt < 30; attempt++) {
      const damped = Float64Array.from(hessian);
      for (let a = 0; a < n; a++) damped[a * n + a] += lambda * Math.max(hessian[a * n + a], 1e-12);
      const negative = gradient.map(value => -value);
      const step = solveCholesky(damped, negative, n);
      if (!step) { lambda *= nu; nu *= 2; continue; }
      const candidate = Float64Array.from(x);
      for (let a = 0; a < n; a++) {
        const cap = maxStep ? maxStep[a] : Infinity;
        candidate[a] += Math.max(-cap, Math.min(cap, step[a]));
      }
      clampPoint(candidate);
      let stepNorm = 0, xNorm = 0;
      for (let a = 0; a < n; a++) { stepNorm += (candidate[a] - x[a]) ** 2; xNorm += candidate[a] ** 2; }
      stepNorm = Math.sqrt(stepNorm);
      if (stepNorm <= xtol * (Math.sqrt(xNorm) + xtol)) return result(iteration - 1, true, 'xtol');
      const next = evaluate(candidate);
      const nextCost = costOf(next);
      if (Number.isFinite(nextCost) && nextCost < cost) {
        const decrease = cost - nextCost;
        // Predicted decrease of the gauss-newton model, for the gain ratio.
        let predicted = 0;
        for (let a = 0; a < n; a++) predicted += (candidate[a] - x[a]) * (lambda * Math.max(hessian[a * n + a], 1e-12) * (candidate[a] - x[a]) - gradient[a]);
        const gain = predicted > 0 ? decrease / (predicted / 2) : 1;
        lambda *= Math.max(1 / 3, 1 - (2 * gain - 1) ** 3);
        nu = 2;
        x.set(candidate);
        r = next;
        cost = nextCost;
        accepted = true;
        if (decrease <= ftol * cost) return result(iteration, true, 'ftol');
        break;
      }
      lambda *= nu;
      nu *= 2;
    }
    if (!accepted) return result(iteration, true, 'stalled');
  }
  return result(maxIterations, false, 'max-iterations');
}
