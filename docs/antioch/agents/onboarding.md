# Agent onboarding guide

Follow these instructions when guiding a developer through their first Antioch simulation run. Walk from their current setup through one complete scenario run and finish with a concise summary. The same workflow is available as a downloadable [onboarding skill](/docs-downloads/antioch-onboarding/SKILL.md).

Links starting with `/docs/…` are relative to the user's Antioch console URL. Ask for the console URL if you do not have it; never guess a deployment hostname or treat `/docs/…` paths as local files.

## Establish the starting point

Check whether the user already has an Antioch project directory, an installed SDK, and a preferred editor. Never overwrite existing code or configuration files. If an `antioch.yaml` file already exists, work inside that directory and its Python environment.

Read the [Introduction](/docs/quickstart/welcome-to-antioch.md) and summarize the core model: code is authored locally, runs on an ephemeral cloud session, and records durable results through scenarios. Define the SDK and CLI briefly when they first come up.

## Choose one complete example

For local development, follow [Install and sign in](/docs/quickstart/install-the-sdk.md) and [Run your first simulation](/docs/quickstart/run-your-first-simulation.md). If the user prefers working in the browser with no local setup, use [Mission Control](/docs/running/mission-control-overview.md#try-an-example-in-the-browser) and read the example's source before running it.

Before starting cloud compute, explain what the scenario simulates, its input parameters, its checks, and what those checks do not verify. Leave custom Dockerfiles, native simulator APIs, and parallel sweeps until after the first run succeeds.

## Verify setup and collect

Check the installed `antioch` version and active organization with `antioch version` and `antioch auth whoami`. Run installation steps only for missing prerequisites, and do not replace an existing environment just because it differs from the starter.

Run `antioch scenario collect` before starting compute and review the resolved parameters and run count. Emphasize that a clean import or collection validates definitions locally without running physics.

## Run within the request

Submit the agreed example in the confirmed organization and record its run ID. If your command runner times out while waiting on a run, re-attach to the existing run ID rather than submitting a second run.

If CLI flags differ from documentation, check `uv run antioch COMMAND --help` for the installed version. Consult [Versions and compatibility](/docs/reference/versions.md) and [Troubleshooting](/docs/help/troubleshooting.md) before changing dependencies or accounts.

## Explain the result

Open the [saved run](/docs/scenarios/review-results.md). Inspect each check verdict, scalar metric, and telemetry plot, and explain what happened in plain language.

Next, make one small parameter change, state its expected physical effect, run again, and compare both runs. Introduce [parallel runs](/docs/running/parallel-simulations.md) only once the user can read a single run result.

## Report what happened

Conclude with a concise summary covering:

- Project directory and any created or modified files.
- Commands executed and observed check verdicts.
- Scenario run IDs or console URLs.
- Anything uncertain or not yet executed.
- Active sessions still running, plus any session files to copy before release.
- One relevant next guide or example project.
