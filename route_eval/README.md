# How much grip does this route need?

An engineer has an estimate of today's floor friction and two possible paths. The evaluator asks which path has enough evidence of finishing under those conditions, then compares travel time among the qualifying paths. The current CLI uses a deterministic synthetic runner. Its output illustrates the decision and has no evidentiary value for a physical robot.

## Reproduce the review example

    python3 route_eval/sweep.py results.json --method statistical --today 0.60 --target 0.90 --margin 0.05 --budget 60

The checked-in output is [statistical-mock.json](examples/statistical-mock.json). For the beam, 55 trials produced an upper crossing estimate of 0.663. Adding the 0.05 friction allowance puts the requirement at 0.713. For the walkway, 50 trials produced 0.503, or 0.553 with the allowance. At 0.60 the picker chooses the walkway. A full 13-level grid with ten trials per level would use 130 trials **per route**. The cap applies independently to each route. Including the exploratory batches, this example used 105 trials in total.

The statistical method is now the CLI default. Pass `--method empirical` to select it explicitly. It uses ten seeds per tested level and the observed 9/10 rule; its output is a useful descriptive baseline.

## What the estimator fits

Each valid trial supplies its configured friction coefficient μ and one finish flag. A fall, timeout or wrong turn is a failure. Infrastructure errors must be recorded separately and retried before analysis. Treating an unavailable GPU as a fall would distort the estimate.

Ten trials are weak evidence for a high success probability. At a fixed setting under independent Bernoulli sampling, ten successes give a one-sided exact 95% lower bound of 0.05^(1/10), about 0.741. Nine of ten gives about 0.606. Even with zero failures it takes 29 independent trials to put the bound above 0.90. An observed fraction and a confidence bound answer different questions.

We pool all valid observations of a route in a logistic model, P(finish | μ) = 1 / (1 + exp(−a − bμ)). Grouping identical coefficients into success and trial counts gives the same likelihood as individual rows. Newton iterations fit the binomial log likelihood with a weak Gaussian penalty (standard deviation 10 on both intercept and slope in x = (μ − 0.7)/0.1 coordinates). The output converts the coefficients back to μ. The penalty makes estimates finite under separation and influences estimates on thin data.

For target R the crossing is (log(R/(1−R)) − a)/b. We withhold a limit for a non-increasing fitted slope, a lack of both passes and failures, an unbracketed crossing, or insufficient distinct settings/outcomes. A negative fitted slope or a lower-friction setting whose Wilson interval is entirely above a higher setting's interval raises a monotonicity warning. This diagnostic can miss real reversals with small samples.

## How the next test is chosen

Start with ten trials at each distinct setting among 0.40, today's estimated coefficient and 1.00. Give each new run a fresh seed within the route. Use batches of five. If levels cleanly separate passes and failures, bisect that bracket. Otherwise place batches alternately just above and below the estimated crossing (offset 0.025), bounded to the tested domain. With no usable slope, explore a sparsely sampled grid level. This staircase targets uncertainty near the decision boundary. It is a heuristic. Stop at the per-route budget, on a monotonicity warning, or when the preliminary 5th-to-95th percentile crossing span is at most 0.04 and the upper bound is supported.

## Uncertainty and route choice

Resample complete trial rows with replacement within each route and refit. The preliminary stopping check uses 80 bootstrap samples; the reported estimate uses 1,000 with a fixed random seed. A resample with no usable increasing curve contributes an infinite crossing. The 95th percentile is a one-sided **model-based** upper bound on required friction. Suppress the limit if the bound exceeds the observed range. The pair of 5th and 95th percentiles describes the central 90% span.

Accept a route when reliable_friction_limit + friction_margin ≤ today's estimated friction and it has a successful timed trial at today's setting. Choose the smallest median successful time there. If none qualifies, report the closest supported route and its friction shortfall. If all bounds are unavailable there is no numeric shortfall. The default 0.05 allowance is an engineering assumption, with no hardware calibration.

## Data contract and limitations

The v1 run rows remain importable by the existing graph and Alloy tools. Aggregates live under `route_eval.routes[]`. Each contains `route`, `min_passing_friction` (observed 90% with ≥10 trials at that level and no higher tested level below 90%), `reliable_friction_limit` (nullable model estimate), `target_reliability`, `confidence`, `n_runs`, `curve_params`, `crossing_interval`, `tested`, and `status`. Each tested setting includes finishes, valid trials and its pointwise Wilson interval. All friction fields are dimensionless.

For a measured sweep, keep route, geometry revision, controller, deadline, wind distribution and material profile fixed. Zak's default_course_surface coefficient controls the course default; explicit materials can override it. It is not a measurement of effective foot traction. Keep environmental seeds separate from planner seeds. Repeated draws from the same seed within a route are correlated; paired or clustered observations would need a cluster bootstrap. The included mock seeds repeat a deterministic pattern and serve only as software fixtures.

Percentile bootstrap coverage is approximate. The resampling holds the observed experiment as its input and does not replay adaptive stopping or jointly correct for picking among routes. Unmodelled hazards, friction calibration error, and genuine non-monotonicity can invalidate the estimate. Report the tested counts and range with the estimate. A prospective check on fresh seeds at the proposed limit would test whether the model's prediction holds.

## Measured First Footing pilot

Run `python3 -m route_eval.measured report.json` from the repository root.
This consumes the published v2 index through the simulation team's pilot validator.
It checks the scene and deduplicates by underlying environmental seed per treatment.
Only the matched First Footing cohort contributes. The two friction levels reuse
the same environmental draws; mixed-outcome paired data needs cluster-aware
analysis before reporting uncertainty. The pilot is screening only.

For clean separation, report the highest all-fail level and the lowest all-pass
level separately. At the latter setting the one-sided, pointwise 95% exact
success lower bound is 0.05^(1/n) for n independent passes. Only expose that
setting as a screening limit if its bound meets the target. The pointwise bound
does not correct for searching across levels. Continue bisecting a clean bracket.
When every level passes or every level fails, no failure boundary is bracketed.

The eight measured G1 trials used MuJoCo on Antioch. At both 0.60 and 0.80 the
climb finished twice and the bank fell twice. No qualified route or physical
friction limit follows from these draws. Start the next exploratory climb batch
at 0.50 with five fresh seeds. A predeclared holdout is a separate experiment.
