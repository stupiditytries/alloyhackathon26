// Invert the binomial upper tail (Clopper–Pearson). Within one observed sector
// and dust setting, Bonferroni covers every nominated path even for paired trials.
export function lowerSuccessBound(successes, trials, familySize = 1) {
  if (!Number.isSafeInteger(trials) || trials < 1 ||
      !Number.isSafeInteger(successes) || successes < 0 || successes > trials ||
      !Number.isSafeInteger(familySize) || familySize < 1) {
    throw new RangeError('Expected valid whole-number success, trial and candidate counts.');
  }
  if (successes === 0) return 0;
  const alpha = 0.05 / familySize;
  if (successes === trials) return Math.exp(Math.log(alpha) / trials);

  const failures = trials - successes;
  const count = Math.min(successes, failures);
  let logChoose = 0;
  for (let j = 1; j <= count; j++) logChoose += Math.log((trials - count + j) / j);

  let lo = 0;
  let hi = successes / trials;
  for (let step = 0; step < 50; step++) {
    const p = (lo + hi) / 2;
    const odds = p / (1 - p);
    // p <= successes/trials, so all terms after the first one decrease.
    let term = 1;
    let sum = 1;
    for (let k = successes; k < trials; k++) {
      term *= (trials - k) / (k + 1) * odds;
      sum += term;
      if (term < Number.EPSILON * sum) break;
    }
    const logTail = logChoose + successes * Math.log(p) + failures * Math.log1p(-p) + Math.log(sum);
    if (logTail < Math.log(alpha)) lo = p;
    else hi = p;
  }
  return lo;
}
