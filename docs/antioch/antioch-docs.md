# Antioch documentation

> Generated from the same source pages as the console. Start with the quickstart, then follow the links into development, evaluation, and reference.

## [/docs/quickstart/welcome-to-antioch](/docs/quickstart/welcome-to-antioch.md) — Introduction

Antioch is a Physical AI development and simulation platform that gives you:

- **Managed GPU compute:** write simulations in standard Python and run them on cloud GPUs from scripts, shells, or [Jupyter notebooks](/docs/running/notebooks.md), with no local GPU required.
- **Built-in simulation stack:** run [Isaac Sim](/docs/simulation-capabilities/engines/isaac-sim-6-0-1.md), [Isaac Lab](/docs/simulation-capabilities/engines/isaac-lab-3-0.md), solvers, and versioned [asset libraries](/docs/organization/manage-assets.md) out of the box.
- **Coding agent integration:** connect [Claude Code or Codex](/docs/quickstart/set-up-your-agent.md) so your agent can run simulations, inspect results, and search simulator APIs.
- **Parallel evaluation:** run [scenarios and suites](/docs/scenarios/run-scenarios-and-suites.md) concurrently and record telemetry, metrics, and artifacts for review.
- **[Mission Control](/docs/running/mission-control-overview.md):** watch live simulation streams and run example projects in your browser.

You can also run custom containers (such as a ROS 2 stack, solver, or controller) alongside the built-in engines, or run your own containers without a built-in engine.

Install a single Python package, `antioch-sim`, to get both the [`antioch` CLI](/docs/reference/cli.md) and the [Python SDK](/docs/reference/python-sdk.md). Here is the core workflow in the starter project:

```bash
uv run antioch session new
uv run antioch service exec -- python src/main.py
uv run antioch scenario run falling_cube
```

`session new` starts a cloud GPU session for your project. `service exec` syncs your local files and runs a script you can edit and re-run. `scenario run` executes a repeatable test on managed compute and saves its results.

## How it works



Your code runs on ephemeral sessions. Scenario and suite runs persist their inputs, checks, telemetry, and artifacts after the session ends.



A **project** is a directory containing your Python code, a `Dockerfile`, and an `antioch.yaml` manifest defining the containers to run. A **session** runs those containers on dedicated cloud compute: `session new` starts one, and `service exec` runs commands on it. When a session is released, any files left on its container filesystem are deleted.

To save repeatable results, define a **scenario** such as `falling_cube`. A scenario is a Python function with typed parameters and pass/fail checks. Every run records its inputs, metrics, checks, telemetry, and artifacts so you can compare or replay runs later. A **suite** groups scenarios to run together, such as in CI. Antioch provisions dedicated sessions for scenario and suite runs so multiple cases can execute in parallel.

## Next steps

[Install the SDK and sign in](/docs/quickstart/install-the-sdk.md), [set up your agent](/docs/quickstart/set-up-your-agent.md), and [run your first simulation](/docs/quickstart/run-your-first-simulation.md) with the starter project. From there, [develop locally](/docs/running/local-development.md) with your own code or explore the [example projects](/docs/examples/index.md).
## [/docs/quickstart/install-the-sdk](/docs/quickstart/install-the-sdk.md) — Install and sign in

Install the Antioch SDK, set up the starter project, and sign in to your account. Simulations and image builds run in the cloud, so you do not need a local GPU, Docker, or simulator.

## Install uv

Antioch projects use [uv](https://docs.astral.sh/uv/) to manage Python environments. Install `uv` following the [official installation guide](https://docs.astral.sh/uv/getting-started/installation/), then open a new terminal and verify the installation:

```bash
uv --version
```

## Download the project

Download the [starter project](/docs-downloads/antioch-cube-starter.zip), extract it, and open a terminal in the extracted directory (the folder containing `pyproject.toml`). The starter drops a cube in Isaac Sim and includes a script, two scenarios, a `Dockerfile`, and a lockfile pinned to SDK `0.6.21`.

## Install Antioch

From the project directory, install the dependencies, generate `antioch.yaml`, and check the installed version:

```bash
uv sync --locked
uv run antioch init
uv run antioch version
```

`uv sync` creates a Python 3.12 virtual environment in `.venv` (downloading Python 3.12 automatically if needed) and installs the SDK and `antioch` CLI. `antioch init` writes `antioch.yaml` with a new project ID without modifying the starter code. None of these commands start cloud compute.

The SDK's package is `antioch-sim`. `antioch-py` on PyPI is Antioch's previous SDK, not this one, and the two cannot be installed together.

Prefix commands with `uv run` from the project directory so they use the project's pinned SDK version.

## Sign in to Antioch

Authenticate with your Antioch account and verify your active organization:

```bash
uv run antioch auth login
uv run antioch auth whoami
```

`antioch auth login` opens your browser to confirm the device code printed in your terminal. If no browser opens automatically, visit the printed URL manually. `antioch auth whoami` prints your active identity and your limits:

```text
user                          you@example.com
organization                  Acme Robotics
environment                   prod
api                           https://api.antioch.com
max parallel sessions         4
max unfinished workflow runs  20
```

To switch organizations, run `uv run antioch auth switch`. For CI jobs and headless scripts, use a [personal access token](/docs/organization/account-settings.md#create-a-personal-access-token) instead of browser login.

## Next steps

If you use Claude Code or Codex, [set up your agent](/docs/quickstart/set-up-your-agent.md). Otherwise, continue to [Run your first simulation](/docs/quickstart/run-your-first-simulation.md). To add Antioch to an existing codebase, see [Add Antioch to an existing project](/docs/running/install-in-project.md).
## [/docs/quickstart/set-up-your-agent](/docs/quickstart/set-up-your-agent.md) — Set up your agent

Connect Claude Code or Codex to Antioch so your agent can run simulations, inspect results, and search simulator APIs.

From your project directory, run:

```bash
uv run antioch setup
```

`antioch setup` sets up your project for the agent that is running the command and for any agent the project already has files for. If it finds neither, it uses the agents installed on your computer. To choose one yourself, pass `--agent claude-code` or `--agent codex`. Setup also signs you in if you are not signed in yet.

For each agent, setup does two things:

- It adds the MCP server of each Antioch package your project has installed, in `.mcp.json` for Claude Code and in `.codex/config.toml` for Codex. `antioch-sim` brings `antioch-research` and `antioch-jupyter`, and each extension brings one server named `antioch-` followed by the extension's name. In a uv project, each server starts with `uv run`, so it always uses your project's packages and you do not need to activate the environment.
- It copies the skills that come with each installed Antioch package into the folder your agent reads: `.claude/skills` for Claude Code and `.agents/skills` for Codex. A skill is a folder of Markdown instructions. Another installed package can bring skills too, and setup names each such package whose skills it copies.

Your agent loads its servers and skills when a session starts, so start a new Claude Code or Codex session from your project directory after setup. The first time, Claude Code asks about the project's new MCP servers: enable the ones setup names in its last lines. Codex reads a project's settings only in a folder you trust, so choose **Trust and continue** when it asks. Codex's default sandbox keeps `.codex` and `.agents` read-only, so when Codex runs setup for you, approve the command when it asks to run it outside the sandbox.

Add an extension with `uv run antioch extension add thermal`, and remove one with `uv run antioch extension remove thermal`. Each runs `uv add` or `uv remove` and then setup, which adds the new package's server and skills, replaces the copies it made earlier, and removes the server and skills of a package you uninstalled. Upgrade one with `uv lock --upgrade-package antioch-thermal`, then run setup again, and `uv run antioch extension list` shows what your project has and what you can add. If you change Antioch packages with uv directly, run `uv run antioch setup` afterwards. [Extensions](/docs/extensions/overview.md) lists the extensions you can add.

If an SDK before 0.6 installed the global Antioch plugin on your computer, setup leaves it in place, because other projects may still use it, and prints the command that removes it. Once your projects run setup, remove the plugin, or your agent sees every Antioch tool and skill twice.

## Install Antioch packages

Where Antioch serves a private package index, setup also lets uv install from it. It adds the index to `pyproject.toml` and gives uv a personal access token that reads the index and nothing else, so `uv run antioch extension add` and `uv add` of an Antioch package work without asking for a password. `extension add` does this step itself, so it works in a project where setup has not run yet. uv keeps the token in its own credential store, so it never appears in your project or in setup's output. If `ANTIOCH_TOKEN` is set, setup stores nothing and prints the variable uv reads instead.

A teammate who clones a project that uses an Antioch package cannot `uv run` until uv has a credential for the index: uv stops with `401 Unauthorized`. They run `uvx --from antioch-sim antioch setup` once in the clone, which signs them in and gives uv a token of their own.

A CI job never runs setup. To install Antioch packages, it sets `UV_INDEX_ANTIOCH_PASSWORD` from its token secret. It also sets `ANTIOCH_TOKEN`, but only when it runs `antioch` commands.

## What setup changes

The uv token is the only thing setup writes outside your project. Setup never overwrites your own files or entries, prints every file it wrote or left alone, and changes nothing when you run it again. It never touches a skill folder you created, and it leaves a copied skill you edited as you edited it. A small `.antioch-skills.json` file beside the copies tells setup's copies apart from yours. You can commit the copied skills or ignore them.

When your organization has Workflows Alpha and the project has no workflow and no `antioch.yaml`, setup also writes `hello.py`, a first [workflow](/docs/workflows/overview.md), and its last lines give the command that runs it.

Setup does not install Python packages. Only `--env staging` or `--env prod`, which moves the project to that deployment, makes it lock Antioch's packages again from that deployment's index. Pass `--dry-run` to preview what it would change.

Next, [run your first simulation](/docs/quickstart/run-your-first-simulation.md), or see [Work with your agent](/docs/quickstart/work-with-agents.md) for example prompts.
## [/docs/quickstart/run-your-first-simulation](/docs/quickstart/run-your-first-simulation.md) — Run your first simulation

Run the `falling_cube` scenario from the starter project you set up in [Install and sign in](/docs/quickstart/install-the-sdk.md), inspect its checks and telemetry in the console, and replay the recording locally.

## Inspect the project

The starter project includes these files:

| File | Purpose |
| --- | --- |
| `src/scenarios.py` | Two scenarios: `falling_cube` (run below) and `cube_bounce` (a six-case parameter sweep). |
| `src/main.py` | Standalone simulation script for interactive sessions. |
| `antioch.yaml` | Project manifest created by `antioch init`, defining the `sim` service, file sync, and `smoke` and `sweep` suites. |
| `Dockerfile` | Container image definition based on Isaac Sim. |
| `pyproject.toml` | Local Python 3.12 and SDK dependencies. |

Open `src/scenarios.py` and locate `falling_cube`. It drops a 0.5 m cube from `drop_height` meters, steps physics `steps` times, and logs the cube's height and camera frames. Two `run.check` calls determine whether the run passes: the cube's center must finish below 0.4 m, and at least one camera frame must be recorded.

## Preview and run

Preview the scenario locally first. `collect` validates scenario definitions on your machine without starting cloud compute:

```bash
uv run antioch scenario collect falling_cube
```

The output lists one run with `drop_height=2.0` and `steps=180`. Run it in the cloud:

```bash
uv run antioch scenario run falling_cube --no-stream
```

Antioch packages your source files, builds or reuses the container image, starts a managed session, and runs the scenario. The command waits for completion and prints the run ID. The first run takes longer if the image is not yet cached.

You do not need to start a session manually. Antioch starts or reuses a managed session for the run and releases it after five idle minutes.

## Review and share the results

Open [Scenarios](/scenarios) in the console and select the `falling_cube` run:

- **Details** displays the input parameters, recorded metrics (`final_z` and `review_frames`), and both check verdicts.
- **Telemetry** renders the height time series, 3D cube geometry, and camera frames.
- **Output** shows stdout, stderr, and any tracebacks.

`final_z` should be near `0.25` m, the center height of a 0.5 m cube resting on the ground. Because a final height check alone does not prove the cube came to rest, inspect the telemetry plot and camera frames to verify the trajectory.

To replay the recording locally, download the `.rrd` artifact using the run ID printed in your terminal and open it in Rerun:

```bash
uv run antioch scenario download SCENARIO_RUN_ID --artifact telemetry --output outputs/telemetry.rrd
uv run rerun outputs/telemetry.rrd
```

Click **Copy link** in the run header to share the run with teammates in your organization.

## Try a change

Override a parameter from the command line to drop the cube from 4 meters:

```bash
uv run antioch scenario run falling_cube --set drop_height=4.0 --no-stream
```

Compare the two height plots in the console: the 4-meter drop starts higher and takes longer to settle.

## Next steps

- [Develop locally](/docs/running/local-development.md): iterate on scripts on an interactive session.
- [Run scenarios in parallel](/docs/running/parallel-simulations.md): run all six `cube_bounce` cases, up to two at a time by default.
- [Scenarios and suites](/docs/scenarios/run-scenarios-and-suites.md): author your own scenarios and checks.
## [/docs/running/install-in-project](/docs/running/install-in-project.md) — Add Antioch to an existing project

Add the Antioch SDK and CLI to an existing Python repository or a new empty project. If you downloaded one of the [example projects](/docs/examples/index.md), follow its setup instructions instead so you preserve its pinned versions.

## Create a Python project

Antioch needs Python 3.12 or newer. To initialize a new project directory with `uv` on Python 3.12, run:

```bash
uv init --bare --python ">=3.12,<3.13" my-sim
uv --directory my-sim python pin 3.12
cd my-sim
```

In an existing repository, run commands from its root directory with Python 3.12 or newer selected.

## Install Antioch

Install `antioch-sim` with the extra matching your simulation stack, then initialize the project:

```bash
uv add --compile-bytecode "antioch-sim[isaac-sim]>=0.5.0"
uv run antioch init
uv run antioch version
```

The package is `antioch-sim`. `antioch-py` on PyPI is Antioch's previous SDK, not this one, and the two cannot be installed together.

The package extra selects your engine and adds no packages:

- `isaac-sim`: NVIDIA Isaac Sim 6.0.1
- `isaac-lab`: Isaac Lab 3.0 on Isaac Sim 6.0.1
- `base`: custom engines, solvers, or container stacks

The SDK itself carries Isaac Sim's and Isaac Lab's editor types, so your editor completes Isaac code with no simulator installed.

Check [Versions and compatibility](/docs/reference/versions.md) before changing the extra in an existing project.

`antioch init` generates `antioch.yaml`, a `Dockerfile`, and starter files for the selected extra. Skip `antioch init` if the repository already contains `antioch.yaml` so you keep its existing project ID. Next, [sign in](/docs/quickstart/install-the-sdk.md#sign-in-to-antioch) and [develop locally](/docs/running/local-development.md).

## Activate the environment

`uv run` executes a single command inside the project's virtual environment, so you do not need to activate it: prefix each command with `uv run`, as these docs do. A coding agent does not need it either. After [`uv run antioch setup`](/docs/quickstart/set-up-your-agent.md), its Antioch servers start with `uv run`, and its skills tell it to run `uv run antioch`.

To type `antioch` without `uv run` in your own terminal, activate the environment. On macOS or Linux:

```bash
source .venv/bin/activate
```

In Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

To upgrade later, see [Upgrade the SDK](/docs/reference/versions.md#upgrade-the-sdk).
## [/docs/running/local-development](/docs/running/local-development.md) — Develop locally

Edit Python code locally and run it on a cloud GPU session without rebuilding container images on every change. The commands below use the [starter project](/docs/quickstart/install-the-sdk.md#download-the-project).

## Start a session

Start an interactive session from your project directory:

```bash
uv run antioch session new
```

Antioch builds your project's container image if needed, starts your containers on dedicated cloud compute, and prints the session ID. The first launch takes longer while the image builds; subsequent sessions reuse cached layers.

## Run a script

Pass the command to execute on the session after `--`:

```bash
uv run antioch service exec --stream -- python src/main.py --seconds 30
```

`--stream` sends the simulator viewport to [Mission Control](/mission-control), where you can connect to the session and watch live. Pressing `Ctrl-C` stops the script without releasing the session. `service exec` does not record a durable run; define a [scenario](/docs/scenarios/run-scenarios-and-suites.md) when you want saved metrics, checks, and artifacts.

## Edit and run again

Modify `src/main.py`, save it, and run `service exec` again. Antioch syncs changed local files to `/workspace/project` before each command starts, so Python edits take effect immediately:

| Change | Required action |
| --- | --- |
| Python source files | Re-run the command. Processes already running keep the code they loaded at startup. |
| Dependencies, `Dockerfile`, or `antioch.yaml` | Start a new session. Running sessions keep the container image and service spec they started with. |

> [!NOTE]
> File sync is one-way, from your machine to the session. Running another command overwrites any synced file you edited directly on the session.

## Open a shell and copy files

Open an interactive shell inside the default service container:

```bash
uv run antioch service shell
```

Files written on a session persist only until the session ends. Copy files between your machine and a service container using `SERVICE:PATH` (under `/workspace/project`):

```bash
uv run antioch service cp sim:/workspace/project/outputs/result.csv outputs/result.csv
```

## Release the session

Release the session when you finish working:

```bash
uv run antioch session release SESSION_ID
```

Closing your terminal does not release a session. Antioch automatically releases sessions you start after 15 minutes of inactivity. See [Sessions](/docs/platform/sessions.md) for idle timeout rules and multi-session targeting.

## Next steps

- [Build a waypoint controller](/docs/running/work-interactively.md): complete walkthrough of the local edit-and-run loop.
- [Jupyter notebooks](/docs/running/notebooks.md): keep simulator state alive across cells.
- [Configure your project](/docs/running/understand-antioch-yaml.md): add dependencies, secrets, and supporting services.
- [CLI reference](/docs/reference/cli.md): full session and service command options.
## [/docs/platform/sessions](/docs/platform/sessions.md) — Sessions

A session is dedicated cloud compute running one project's containers. You start interactive sessions with `antioch session new`, while Antioch starts and manages separate sessions for scenario and suite runs. Both count toward your organization's concurrency limits and compute usage.

This page covers the sessions of a project with `antioch.yaml`. In Workflows Alpha, [`antioch.Session`](/docs/reference/python-sdk.md#workflow-authoring-and-execution) is a workflow run whose tasks stay up while you work in them.

## Pick a session

Session commands such as `service exec`, `service shell`, and `jupyter lab` never start a session automatically. `antioch session new` always creates an additional session without stopping existing ones. List your sessions or target one by ID:

```bash
uv run antioch session list
uv run antioch session status SESSION_ID
uv run antioch service exec --session SESSION_ID -- python src/main.py
```

Commands resolve their target session in this order:

| Flag | Target session |
| --- | --- |
| `--session SESSION_ID` | The specified session. |
| `--run RUN_ID` | The live session hosting that scenario run, while the session is still active. |
| Neither | The single running session you started in this project. With zero or multiple sessions, the command exits and lists them. |

## Sessions for scenario runs

When you run a scenario or suite without `--session`, Antioch starts or reuses its own managed sessions and never borrows a session you started. `--parallel` caps how many scenarios run concurrently (2 by default).

When you pass `--session`, runs queue on that session and execute one at a time. Each run unpacks the source snapshot captured when you submitted it, so avoid running interactive commands or editing synced files on that session while a run is active.

## Idle timeout

A session counts as busy while executing a command, notebook cell, or scenario run, while a scenario run is queued for it, or while a port forward has an open channel. A reverse forward opens one when it registers, and a local forward when a client first connects or sends to it (including a browser using `antioch jupyter lab`). An idle Jupyter kernel, a local forward no client has used, a live video viewer, or an open console tab does not keep a session busy.

By default, Antioch releases sessions you start after an idle timeout of 15 minutes, and managed run sessions after 5 minutes. Override the idle timeout when starting a session:

```bash
uv run antioch session new --idle-timeout 2h
uv run antioch session new --idle-timeout never
```

`antioch session status` reports what is keeping a session busy and when its idle timer expires.



A session alternates between busy and idle states. Antioch releases the session once an uninterrupted idle period reaches the idle timeout.



## Release a session

Copy off any files you want to keep, then release the session:

```bash
uv run antioch session release SESSION_ID
```

`session release` refuses while an interactive command, shell, or JupyterLab connection is active; pass `--force` to stop them and release immediately. Releasing a session cancels any scenario running on it and deletes its container filesystems. Usage billing stops as soon as Antioch accepts the release, while saved scenario records and uploaded artifacts remain intact.

## Limits

Every organization enforces a per-user session limit and a shared organization total. Both interactive sessions and managed run sessions count toward these limits. Run `uv run antioch auth whoami` to check your personal limit and `uv run antioch session list --all-projects` to view all sessions you currently hold.

When you reach a limit, new runs wait in the queue; Antioch never stops a running session to free capacity. Release finished sessions or cancel queued runs to free slots. Raising `--parallel` does not increase your session limit; contact an organization admin or Antioch support to adjust quotas.
## [/docs/running/understand-antioch-yaml](/docs/running/understand-antioch-yaml.md) — Configure your project

`antioch.yaml` defines your project's services, source sync rules, scenario paths, and suites. Together with your `Dockerfile`, it specifies the container stack that runs on every session. See the [Project configuration reference](/docs/reference/configuration.md) for all supported fields.

## Start with one service

`antioch init` generates a working manifest. In the starter project, it defines a single `sim` service running Isaac Sim:

```yaml
schema_version: 6
id: your-existing-project-id
name: antioch-cube-starter
scenario_paths: [src/scenarios.py]
services:
  sim:
    build:
      context: .
      dockerfile: Dockerfile
    resources:
      gpu: rtx-pro-6000
    sync:
      - source: .
        target: /workspace/project
```

Keep the `id` generated by `antioch init`. Every service declares either `build` or `image`. Service names are arbitrary: Antioch identifies the simulator container from its base image rather than the name `sim`. To pull from a private container registry, run `uv run antioch auth registry login HOST` first. `scenario_paths` lists the files or directories Antioch scans for `@antioch.scenario` functions.

## Sync your source

`sync` copies local files into `/workspace/project` inside the service container. Interactive commands sync changes before starting and continue syncing while the command runs. Scenario and suite runs instead capture a source snapshot at submission and unpack it when each run starts.

Sync skips entries matched by `.gitignore`, virtual environments, `outputs/`, and any `exclude` globs. Because source code is synced rather than copied into the image, editing Python files never triggers an image rebuild.

## Add dependencies to the image

Your simulation executes inside the service container rather than your local `.venv`. Install extra packages in your `Dockerfile` from a pinned requirements file:

```dockerfile
FROM antioch-engine/isaac-sim-6.0.1
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
ENV ANTIOCH_PROJECT_DIR=/workspace/project
WORKDIR /workspace/project
```

Allow `requirements.txt` in `.dockerignore`, which ignores `*` by default so source edits do not invalidate the build cache:

```text
*
!Dockerfile
!requirements.txt
```

Antioch builds images on cloud builders and reuses cached builds when build inputs are unchanged. Running sessions keep the image they booted with, so start a new session after changing `Dockerfile` or `requirements.txt`.

Starter projects pin an explicit engine tag, while untagged engine images follow your installed `antioch-sim` version. Check [Versions and compatibility](/docs/reference/versions.md) before upgrading.

## Add a supporting service

You can run additional containers (such as ROS 2 nodes, controllers, solvers, or perception servers) alongside the simulator, or run custom services without a built-in engine. Services in a session share the same compute and network and reach each other by service name:

```yaml
services:
  sim:
    build: { context: ., dockerfile: Dockerfile }
    resources: { gpu: rtx-pro-6000 }
    sync:
      - { source: ., target: /workspace/project }
  controller:
    image: ros:jazzy
    command: ["ros2", "run", "my_pkg", "controller"]
    depends_on:
      sim: { condition: service_started }
    profiles: [ros]
```

Use `depends_on` to control startup order. When a service needs initialization time before accepting traffic, configure a `healthcheck` and depend on `condition: service_healthy`. Enable optional `profiles` interactively with `uv run antioch session new --profile ros` or per scenario with `@antioch.scenario(profile="ros")`.

To keep a helper container (such as `ros:jazzy`) running without executing its default image command, set `entrypoint: []` and `command: []`, or pass `--idle controller` to `antioch session new`.

File sync updates files on disk without restarting running containers. Run `uv run antioch service restart` after editing a service's code, or set `restart_services=["controller"]` on scenarios that require a fresh process per run.



Synced files reach a running session before each command. Image and service spec changes require a new session.



## Give a service a secret

Do not commit API keys or credentials in `antioch.yaml` or `Dockerfile`. Create an encrypted organization secret from the CLI or under **Settings → Secrets** in the console:

```bash
uv run antioch secret create openai OPENAI_API_KEY="$OPENAI_API_KEY"
```

Passing `KEY="$KEY"` reads the value from your shell environment so the secret stays out of shell history. Attach the secret to each service that needs it:

```yaml
services:
  sim:
    build:
      context: .
      dockerfile: Dockerfile
    secrets: [openai]
```

Antioch injects each key in the secret as an environment variable (such as `OPENAI_API_KEY`) when the container starts. Running sessions keep the secret values they started with; start a new session after updating a secret.

## Pin an organization or region

```yaml
organization_id: org_01abc...
region: us-central
```

Set `organization_id` to bind the project to a single organization. Commands refuse to run if your CLI is signed in to another organization. Run `uv run antioch auth whoami --json` to read your active `tenant_id`.

Set `region` (`us-central` or `uk`) to restrict placement to that region. When omitted, Antioch selects a nearby region with available capacity. Pinning a region can increase queue wait times when that region is full.
## [/docs/running/notebooks](/docs/running/notebooks.md) — Jupyter notebooks

Run JupyterLab on a session to inspect and modify a live simulation scene across cells without restarting the engine on every edit.

## Work in Jupyter

Start a session and launch JupyterLab:

```bash
uv run antioch session new
uv run antioch jupyter lab
```

`antioch jupyter lab` opens JupyterLab in your browser over a port forward. Keep the command running while you work; pressing `Ctrl-C` closes the local port forward without stopping JupyterLab or releasing the session.

Start the simulator once in the first cell:

```python
import antioch

antioch.start_simulation()
```

Subsequent cells share the running simulator and can import your project modules or call native engine APIs directly. Restart the kernel to change `SimulationConfig` startup settings.

Keep reusable simulation logic in `.py` files and import them into the notebook so scripts, notebooks, and scenarios run the same code.

## Run a cell from the terminal

You can also execute cells in the session's persistent kernel from your terminal or coding agent:

```bash
uv run antioch jupyter cell "import antioch; antioch.start_simulation()"
uv run antioch jupyter cell "print([str(prim.GetPath()) for prim in antioch.stage().Traverse()])"
```

The first cell boots the simulator, and the second prints every prim path on the active OpenUSD stage.

## Reload changed code

Local file edits sync to the session automatically, but Python caches imported modules in memory. Reload a modified module explicitly in a cell:

```python
import importlib

import my_scene

importlib.reload(my_scene)
```

Adding packages or modifying `Dockerfile` requires starting a new session.

## Save and finish

> [!WARNING]
> File sync is one-way, from your computer to the session. Download any `.ipynb` notebook you edited in JupyterLab before running another CLI command or releasing the session.

Once your notebook is saved locally, stop JupyterLab and release the session:

```bash
uv run antioch jupyter stop
uv run antioch session release SESSION_ID
```

To turn an interactive experiment into a repeatable check, move the code into a [scenario](/docs/scenarios/run-scenarios-and-suites.md).

## Serve Jupyter from a workflow task

In [Workflows Alpha](/docs/workflows/overview.md), a task can serve JupyterLab instead of a session. Add the [Jupyter extension](/docs/extensions/jupyter.md) to your project, which also gives your agent its tools:

```bash
uv run antioch extension add jupyter
```

Install the package in the task's image and call `antioch.serve_jupyter()` in a task that declares a `lab` port. An `antioch.Session` keeps that task up while you work in it:

```python
import antioch

GPU = antioch.Resources(gpu="rtx-pro-6000")


@antioch.function(image=antioch.Image.isaac_sim().pip_install("antioch-jupyter"), resources=GPU, ports={"lab": 8888})
def lab() -> None:
    antioch.serve_jupyter()


notebook = antioch.Session(lab=lab)
```

Start the session, then open JupyterLab in your browser. `latest` names your newest run:

```bash
uv run antioch workflow submit notebook.py::notebook
uv run antioch jupyter lab --task latest/lab
```

The forwarded JupyterLab has no token, so anyone signed in to your computer can open it and run code in the task; use it on a computer only you use.

A container serves the same JupyterLab when its command is `["antioch", "jupyter", "serve"]`. Your agent reaches the same kernel with `jupyter_connect(task="latest/lab")`.
## [/docs/running/mission-control-overview](/docs/running/mission-control-overview.md) — Mission Control

Mission Control is the live viewport and browser workspace in the Antioch console. Use it to watch running simulations or edit and run example projects without local setup.

## Watch a live simulation

Open [Mission Control](/mission-control), select a session in the **Sessions** pane, and click **Connect**. Sessions started from your terminal appear automatically.

Live video appears once your code renders frames with streaming enabled. Pass `--stream` to `service exec`, `scenario run`, or `jupyter cell`, or set `SimulationConfig(stream=True)` in Python. The **Telemetry** pane streams logged Rerun data whether or not video is enabled.

Watching a stream does not start a simulation or prevent an idle session from timing out. Opening the same stream in another tab or device moves the video receiver to the newest viewer. Clicking **Stop watching** closes your viewer while the simulation keeps running.

### Move the camera

In an Isaac Sim stream, hold the right mouse button to look around and press `W`, `A`, `S`, and `D` to move. You can also navigate with the keyboard alone:

| Keys                          | Action                            |
| ----------------------------- | --------------------------------- |
| Arrow keys                    | Move forward, back, and sideways. |
| Shift + arrows                | Look around.                      |
| Ctrl + Up/Down or Shift + E/Q | Move up or down.                  |
| `-` / `=`                     | Slow down or speed up.            |
| Hold X / Z                    | Double or halve speed while held. |

If your simulation reads keyboard input directly (such as during teleoperation), disable viewport camera controls with `SimulationConfig(keyboard_navigation=False)`.

## Try an example in the browser

Mission Control includes an ephemeral workspace with example repositories, a file editor, and a terminal with a coding agent. You edit files in the workspace while simulations execute on sessions:

1. Open the **Run** tab and select an example project and scenario. Click the code icon to inspect its source.
2. Set the input parameters and submit. Open the run in [Scenarios](/scenarios) to inspect its checks, telemetry, and logs.
3. Open the scenario's `.py` file in **Notebook**, modify an input default or check, and save.
4. Reload the page so **Run** picks up your edit, submit again, and compare the two runs.

**Run** discovers `@antioch.scenario` functions in the files listed under `scenario_paths` across Antioch's public examples and your organization's connected repositories. Scenarios defined inside `.ipynb` notebooks are not collected.

To iterate interactively from the workspace terminal, start a session with `antioch session new` and send cells with `antioch jupyter cell`, as shown in [Jupyter notebooks](/docs/running/notebooks.md#run-a-cell-from-the-terminal).

## Keep your work

The browser workspace is ephemeral. It stays up while its tab is open and visible, and shuts down roughly 15 minutes after you close or hide the tab, deleting uncommitted files. If you reload within those 15 minutes, click **Start workspace** to reconnect to the same files.

When a workspace stops, Antioch cancels runs it submitted and releases sessions it started. Sessions started outside the workspace continue running. Commit or download your edits before leaving.
## [/docs/workflows/overview](/docs/workflows/overview.md) — Workflows overview

A **workflow** is a Python function that runs your simulations as **tasks**, each on its own [compute](/docs/reference/python-sdk.md#workflow-compute-resources), GPU or CPU-only. The output of one task can be the input to the next, so a single workflow can generate test cases, simulate each one on a separate GPU, combine the results, and start a training run on the data.



Mapping a simulation task over a list of test cases runs one task per case, in parallel. A task that combines the results waits for the whole list, so training starts only once the combined dataset is ready.

## Workflow runs

A **workflow run** is one execution of a workflow, with a particular version and set of inputs. It keeps a task graph showing which tasks ran in parallel and which waited, a log for each task, and the workflow's output.

## Saving telemetry with scenarios

A task can also record a [**scenario run**](/docs/scenarios/run-scenarios-and-suites.md) for each simulation, keeping its telemetry, parameters, measurements, and checks. The tray in the diagram collects these as tasks record them. Each links back to the task and workflow run that produced it, so you can [replay a single simulation](/docs/scenarios/telemetry.md) after the workflow finishes.

## Rerunning saved workflows

Once a workflow works, you can save it so teammates can start the same version with their own inputs. Each run keeps its own inputs and results, so a team can try a second set of test cases and compare the two runs.



Both runs use the same saved workflow with different test cases.



## Try Workflows

The next two guides share one example, the "hello world" workflow, which tosses simulated balls at several angles in parallel and reports which flew farthest. If your organization has Workflows Alpha, [run it in the console](/docs/workflows/run-in-the-console.md) first, then [write and run it](/docs/workflows/write-and-run.md) in Python.
## [/docs/workflows/run-in-the-console](/docs/workflows/run-in-the-console.md) — Run a workflow in the console

The console lets you find workflows your team has run, start a saved one with your own inputs, and see what happened during a run. This page walks through each one with the "hello world" workflow, which tosses simulated balls at different angles and checks which lands farthest.

The first time you open [Workflows](/workflows), a short tour walks you through running hello world, and you can reopen it any time with the circled question mark icon in the top right. If you don't see Workflows at all, check that you've selected an organization with **Workflows Alpha**.

## Find a workflow or run

The [Workflows](/workflows) page has three views:



| View | When to use it |
| --- | --- |
| **Runs** | You want to see what ran recently. Newest runs come first; click one to open its [details](/docs/workflows/run-in-the-console.md#inspect-a-run). |
| **Workflows** | You want to open a workflow by name. Each row shows its latest run's status; click one to open its run history. |
| **Saved** | You want to run a version a teammate saved. Open one to read its description and start a run with your own inputs. |



A run started with `antioch.Session`, whose tasks stay up while you work in them, carries a **Session** badge.

## Start a saved workflow

1. Open **Saved** and select the workflow you want to run.
2. In the saved workflow’s header, choose **Start run** to open its input form. The fields show the values from the run your teammate saved.
3. Keep those values or change them, then choose **Start run** at the bottom of the form. This starts a new run of the saved version and opens its run page.

The **Hello world** workflow, for example, has one input, `tosses`, which sets how many launch angles to try:



To add your own workflow to **Saved**, open one of its completed runs and choose **Save**, then give it a title and description your teammates will recognize.

## Inspect a run

A run's page has six tabs. **Details** shows the workflow's result, and **Tasks** shows how it got there. In hello world's **Tasks** graph, follow `plan_angles` into the five `toss` tasks, which all feed `compare_tosses`, and select any task to see its logs and outputs:



Each tab has one job:



| Tab | What you can do |
| --- | --- |
| **Details** | Check the run's status, timing, region, inputs, and what the workflow returned. |
| **Tasks** | Follow the dependencies between tasks and see which ran in parallel. |
| **Scenarios** | Open a [scenario run](/docs/workflows/overview.md#saving-telemetry-with-scenarios) recorded by a task to see its measurements and checks. If it recorded telemetry, open **Telemetry** to [replay the simulation](/docs/scenarios/telemetry.md#open-a-recording-in-rerun). |
| **Livestreams** | Watch a running task's scene, such as Isaac Sim's video or a Viser viewer. Select the task to switch to its other streams, such as live Rerun telemetry. |
| **Logs** | Read task logs together or filter to the tasks you're investigating. Each line names the task that wrote it. |
| **Build** | See which images the run needed. If a task couldn't start because its image failed to build, select the image to read its build log. |



To write a workflow like hello world yourself, see [Write and run a workflow](/docs/workflows/write-and-run.md).
## [/docs/workflows/write-and-run](/docs/workflows/write-and-run.md) — Write and run a workflow

This guide builds the "hello world" workflow from the [console tour](/docs/workflows/run-in-the-console.md) in Python. You'll choose compute, write each task as a typed function, connect the tasks so one's output feeds the next, and start the workflow from the CLI or from Python.

You'll need a project you've [signed in from](/docs/quickstart/install-the-sdk.md). To get the whole file, choose **Copy hello_world.py** on the tour's last card and save it as `hello_world.py`.

## Choose compute for a task

Each task names the compute it needs with `antioch.Resources`. Hello world's tosses are a small physics model, so every task runs on a quarter of a CPU:

```python
import antioch

SMALL = antioch.Resources(cpu=0.25, memory="256Mi")
```

A task that runs a GPU simulator asks for a GPU instead, such as `antioch.Resources(gpu="rtx-pro-6000")`. The [compute reference](/docs/reference/python-sdk.md#workflow-compute-resources) lists every accepted value and default.

## Define the tasks

`@antioch.function` turns a typed function into a task that runs in its own container. Its arguments are its inputs, and its return value can be passed to other tasks. The first task takes a count, caps it at 12, and returns that many launch angles between 15° and 75°:

```python
MOST_TOSSES = 12


@antioch.function(resources=SMALL)
def plan_angles(tosses: int) -> list[float]:
    lowest_deg = 15.0
    highest_deg = 75.0
    # Keep the count between 1 and MOST_TOSSES, so a large input can't start thousands of tasks
    count = min(max(tosses, 1), MOST_TOSSES)

    if count == 1:
        return [45.0]
    step = (highest_deg - lowest_deg) / (count - 1)

    return [round(lowest_deg + step * index, 1) for index in range(count)]
```

The next task handles one angle at a time. Each call to `toss` simulates one launch with `toss_ball`, and the `antioch.Scenario` block records the flight so you can [replay it in the console](/docs/scenarios/telemetry.md#open-a-recording-in-rerun):

```python
@antioch.function(resources=SMALL)
def toss(angle_deg: float) -> dict[str, float]:
    with antioch.Scenario("ball_toss", params={"angle_deg": angle_deg}) as run:
        # Run and record the ball toss simulation
        distance_m, flight_s = toss_ball(angle_deg)
        run.add_results({"distance_m": round(distance_m, 2), "flight_s": round(flight_s, 2)})

        # Pass when the simulated landing matches the predicted range
        predicted_m = predicted_distance(angle_deg)
        landed_close = abs(distance_m - predicted_m) < 0.25
        detail = f"{distance_m:.2f} m vs {predicted_m:.2f} m"
        run.check("Lands where physics predicts", landed_close, detail=detail)
    print(f"Tossed at {angle_deg:g}°: {distance_m:.2f} m in {flight_s:.2f} s")
    return {"angle_deg": angle_deg, "distance_m": round(distance_m, 2)}
```

A task can also take a whole list of results. This one finds the longest toss and returns a summary:

```python
@antioch.function(resources=SMALL)
def compare_tosses(tosses: list[dict[str, float]]) -> str:
    best = max(tosses, key=lambda result: result["distance_m"])
    print(f"Comparing {len(tosses)} tosses")
    return f"{best['angle_deg']:g}° flew farthest: {best['distance_m']:.2f} m"
```

## Connect the tasks in a workflow

`@antioch.workflow` defines a run's inputs and connects the tasks. Passing one task's output to another makes the second wait for the first, and calling `.map()` on a task runs one copy per item in a list, in parallel:

```python
@antioch.workflow
def hello_world(tosses: int = 5) -> str:
    # Toss at every angle at once, then compare the tosses
    results = toss.map(plan_angles(tosses))
    return compare_tosses(results)
```

`plan_angles` produces the list, `toss.map(...)` runs one toss per angle, and `compare_tosses` waits for all of them. Its summary is the workflow's return value, and the [console's task graph](/docs/workflows/run-in-the-console.md#inspect-a-run) shows these same dependencies.

## Run workflows from the CLI

To run the workflow and wait for its result, pass the file to `antioch workflow run`:

```bash
uv run antioch workflow run hello_world.py
```

The CLI submits the run, prints a console link, and waits. Because no inputs were given, `tosses` takes its default of 5 from the function signature.

To get your terminal back right away, use `submit` instead, with `-p name=value` to set an input. Then follow the run, or read one task's log, using the run ID it prints in place of `RUN` (`toss.0` is the first mapped task):

```bash
uv run antioch workflow submit hello_world.py -p tosses=7
uv run antioch workflow status RUN --follow
uv run antioch workflow logs RUN/toss.0
```

## Start workflows from Python

To start a workflow from a script or notebook, import it, call `.submit()` with its inputs, and call `.wait()` on the run handle when you need the result:

```python
from hello_world import hello_world

run = hello_world.submit(tosses=7)
print(run.wait())
```

However you start it, you can [inspect the run in the console](/docs/workflows/run-in-the-console.md#inspect-a-run).
## [/docs/extensions/overview](/docs/extensions/overview.md) — Extensions overview

An Antioch extension is a Python package that adds one engine, tool or capability to the Antioch SDK. You add it to your project with one command, and it brings everything that goes with it: code you import, commands under `antioch`, tools and skills for your coding agent, and, for an engine, the image a workflow task runs it on. This page explains what an extension contains, lists the extensions Antioch publishes, and shows how they work beside the SDK's built-in support.

## What an extension adds

The SDK, `antioch-sim`, is the same small layer for every simulator. Extensions add the parts that belong to one engine or one kind of work. Each extension is an ordinary Python package named `antioch-` followed by its name. Antioch serves extensions from its own package index instead of PyPI, so you need to be signed in to install one.

An installed extension can add any of these:

- Python code under `antioch.extensions`, such as `from antioch.extensions.isaac_sim import start_isaac_sim`.
- A command under `antioch`, such as `uv run antioch thermal bake`. `uv run antioch --help` lists every installed command.
- An MCP server named `antioch-` followed by the extension's name, which gives Claude Code or Codex the same tools as the command.
- Skills, which are folders of instructions that teach your coding agent the extension and the libraries behind it.
- Support for an engine: how Antioch starts it, streams it, keeps its caches and builds the image a workflow task runs it on.

`uv run antioch setup` connects the agent's side. It adds each installed extension's MCP server to your agent's settings and copies its skills into the project, as [Set up your agent](/docs/quickstart/set-up-your-agent.md) describes. `uv run antioch extension add` runs setup for you, so your agent gets the new tools and skills when you start its next session.

## Extensions Antioch publishes

| Package | What it adds |
| --- | --- |
| [`antioch-isaac-sim`](/docs/extensions/isaac-sim.md) | Starts and streams NVIDIA Isaac Sim, keeps its caches, and runs workflow tasks on NVIDIA's Isaac Sim image. |
| [`antioch-isaac-lab`](/docs/extensions/isaac-lab.md) | Starts Isaac Lab the way Lab's own scripts do and runs workflow tasks on NVIDIA's Isaac Lab image. It installs the Isaac Sim extension too. |
| [`antioch-jupyter`](/docs/extensions/jupyter.md) | Serves JupyterLab from a workflow task, opens it in your browser, and lets your agent run cells in it. |
| [`antioch-thermal`](/docs/extensions/thermal.md) | Bakes physically based surface temperatures for a USD scene from measured weather. |
| [`antioch-pir`](/docs/extensions/pir.md) | Models one channel of a PIR motion sensor from its chip's datasheet. |
| `antioch-wind` | Bakes wind for an outdoor USD scene once, with sheltering, wakes and gusts, and samples it at runtime. |

`uv run antioch extension list` shows the extensions your project has installed and every extension your account can add, each with its newest version.

## Extensions and the SDK's built-in support

The SDK still has its own support for Isaac Sim, Isaac Lab and Jupyter, so code written for an earlier release runs unchanged without any extension. When you install one of those three extensions, it takes the place of the built-in support under the same names. For example, with `antioch-isaac-sim` installed, `antioch.start_simulation()` and `antioch.stage()` run the extension's Isaac Sim, and the `antioch-kernel` Jupyter kernel loads the extension's notebook support. If you remove the extension, the SDK's own support comes back.

New code uses each extension's own names, such as `start_isaac_sim` and `IsaacSimConfig`, which the extension pages show.

## Extensions in workflows and sessions

Extensions are made for [workflows](/docs/workflows/overview.md). When a workflow task starts, its image installs the SDK and your extensions at the versions in your project's `uv.lock`, so the task runs the same code you run on your computer. [Task images](/docs/extensions/task-images.md) explains which image each task gets once your project has an extension.

[Sessions](/docs/platform/sessions.md) started with `antioch session new` keep the SDK's built-in support and don't install extensions. Code that runs in a session therefore keeps the SDK's names, such as `antioch.start_simulation()`.

Next, [install your first extension](/docs/extensions/install-and-upgrade.md).
## [/docs/extensions/install-and-upgrade](/docs/extensions/install-and-upgrade.md) — Install extensions

Extensions install with uv, the same way as any other Python package, from Antioch's package index. This page shows how to start a project, add and remove extensions, upgrade them together with the SDK, and use Antioch's staging deployment. It ends with how a teammate and a CI job install a project's extensions.

## Start a project

You need [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer. In an empty folder, make a Python project, add the SDK and run setup:

```bash
uv init my-sim
cd my-sim
uv add antioch-sim
uv run antioch setup
```

`uv run antioch setup` signs you in through your browser and adds Antioch's package index to `pyproject.toml` under the name `antioch`. It also gives uv a personal access token that can read the index and nothing else, and uv keeps that token in its own credential store, outside your project. Finally, setup gives Claude Code or Codex the SDK's tools and skills. You can run setup again at any time: it changes nothing that is already set up, and its last lines say what to do next.

In an existing project, run the last two commands from the folder that holds its `pyproject.toml`. `uv run` uses the project's own environment, so you never need to activate it.

## Add an extension

Add an extension by its short name:

```bash
uv run antioch extension add isaac-sim
```

`extension add` is shorthand for uv. It signs you in if you aren't signed in, adds Antioch's package index to the project if setup hasn't, runs `uv add antioch-isaac-sim` with that index, and then runs setup so your coding agent gets the extension's tools and skills. Start a new agent session afterwards, because an agent loads its tools and skills when a session starts.

You can add several extensions at once, and a name can carry a version and extras as uv accepts them, such as `isaac-sim==0.1.4` or `"thermal[usd]"`. An extension you already have keeps its version unless you name another.

Two more commands complete the set. `uv run antioch extension remove thermal` removes an extension together with its agent tools and skills. `uv run antioch extension list` shows the extensions the project has, with their versions, and every extension your account can add, with its newest version.

## Use uv directly

Once setup has run, the project's `pyproject.toml` names Antioch's package index, so plain uv commands work too. `uv add antioch-thermal` adds an extension, and `uv remove antioch-thermal` removes one. After you change Antioch packages this way, run `uv run antioch setup` so your agent's tools and skills match what is installed.

## Upgrade the SDK and extensions

Upgrade an extension the way you upgrade any uv package: lock its newest version, then run setup, which installs it through `uv run` and copies its new skills for your agent.

```bash
uv lock --upgrade-package antioch-isaac-sim
uv run antioch setup
```

Upgrade the SDK by naming `antioch-sim` instead. Each extension release says which SDK releases it works with, so when a new SDK release needs newer extensions, name them all in one lock:

```bash
uv lock --upgrade-package antioch-sim --upgrade-package antioch-isaac-sim --upgrade-package antioch-jupyter
uv run antioch setup
```

uv picks the newest versions that work together. If the SDK stays on its older release after this, one of your extensions doesn't support the newer SDK yet, and `uv run antioch extension list` shows each installed version beside the newest one. Commit `pyproject.toml` and `uv.lock` together. A workflow task installs the versions in `uv.lock`, so the next run you start uses the upgrade, and runs that already started keep the versions they started with.

## Use staging

Antioch's staging deployment gets each new SDK and extension release before production. A project on staging talks to staging and installs Antioch's packages from staging's package index. To start one, make a project in an empty folder as before, but take the SDK from staging's index:

```bash
uv init my-sim
cd my-sim
uv add --raw --index https://packages.staging.antioch.com/simple/ "antioch-sim>=0.6"
uv run antioch setup --env staging
```

Staging's index serves the SDK without a sign-in, and `--raw` leaves that index out of `pyproject.toml` so setup can add it with the right name. `--env staging` signs you in to staging and records staging's package index in the project. From then on, every command in the project uses staging, including your coding agent's commands. Adding and upgrading extensions works the same way as on production.

To move an existing project to staging, run `uv run antioch setup --env staging`. A project still on a 0.5 SDK, whose setup has no `--env`, runs the two lines above instead: the `>=0.6` moves it onto staging's newest SDK. To move it back, run `uv run antioch setup --env prod`. Each move locks Antioch's packages again from that deployment's index. If the `ANTIOCH_ENV` environment variable is set, it chooses the deployment instead of the project.

## Install on a teammate's computer and in CI

A fresh clone of a project that uses an extension can't install it yet: uv has no credential for Antioch's package index and stops with `401 Unauthorized`. Your teammate runs setup once in the clone, which signs them in and gives uv a token of their own:

```bash
uvx --from antioch-sim antioch setup
```

On staging, they add staging's index to that command: `uvx --index https://packages.staging.antioch.com/simple/ --from antioch-sim antioch setup`. After that, `uv run` works as usual.

A CI job never runs setup. Instead, create a [personal access token](/docs/organization/account-settings.md#create-a-personal-access-token) and save it as a secret named `ANTIOCH_TOKEN`. The job gives the token to uv as `UV_INDEX_ANTIOCH_PASSWORD` so uv can install the extensions. It also sets `ANTIOCH_TOKEN` when it runs `antioch` commands:

```yaml
env:
  UV_INDEX_ANTIOCH_PASSWORD: ${{ secrets.ANTIOCH_TOKEN }}
  ANTIOCH_TOKEN: ${{ secrets.ANTIOCH_TOKEN }}
```

[Run suites in CI](/docs/scenarios/integrating-into-ci.md) shows a complete job.
## [/docs/extensions/task-images](/docs/extensions/task-images.md) — Task images

Every workflow task runs in a container image. Once your project has an extension, some tasks get a different image, so that each task runs the SDK and extensions your project has locked and nothing you didn't ask for. This page explains which image a task gets, what the new images leave out compared with Antioch's engine images, and how to add a tool a task needs.

## The image of a task that names none

In a project without extensions, a task that names no image runs `antioch-engine/base` at your SDK's version. That image has Python, the SDK, `git`, `git-lfs`, `curl`, `rsync` and `uv`.

Once your project has any extension, a task that names no image runs Python's official 3.12 image instead. Antioch installs the SDK and your project's extensions into it, at the versions in `uv.lock`, and adds nothing else. It has no `git`, `git-lfs`, `curl`, `rsync` or `uv`.

## The Isaac Sim and Isaac Lab images

`antioch.Image.isaac_sim()` and `antioch.Image.isaac_lab()` pick the image for the engine your project has:

- Without the Isaac Sim extension, `antioch.Image.isaac_sim()` is Antioch's Isaac Sim 6.0.1 engine image at your SDK's version, the same image a session runs.
- With `antioch-isaac-sim`, it is NVIDIA's own Isaac Sim 6.0.1 image. Antioch pins it by digest and installs the SDK and the extension at your project's versions, behind NVIDIA's own packages so that nothing of Isaac Sim's is replaced.
- Without the Isaac Lab extension, `antioch.Image.isaac_lab()` is Antioch's engine image with Isaac Lab 3.0 Beta 2 on Isaac Sim 6.0.1.
- With `antioch-isaac-lab`, it is NVIDIA's Isaac Lab 3.0.0 image, which runs on Isaac Sim 6.2.0, with the SDK and both Isaac extensions installed the same way.

You never list the Isaac extensions in `pip_install`, because these images install them for you. Any other extension a task needs, such as `antioch-jupyter`, goes in `pip_install` by name, and it installs at the version your project has.

## What NVIDIA's images leave out

NVIDIA's images differ from Antioch's engine images in a few ways that matter to task code:

- `rclpy` imports, and `ros2` runs, only inside Kit, not in a plain Python process.
- On the Isaac Sim image, `torch`, `newton` and `mujoco` import only once Kit has started.
- The Isaac Sim image has no `git`, `git-lfs`, `rsync`, `uv` or `uvx`. The Isaac Lab image has no `git-lfs` or `rsync`.
- Isaac Lab 3.0.0 renames task IDs and modules. `Isaac-Cartpole-v0` is `Isaac-Cartpole`, and `isaaclab_tasks.manager_based` and `isaaclab_tasks.direct` are `isaaclab_tasks.core` and `isaaclab_tasks.contrib`.
- The Isaac Lab image doesn't install `moviepy`, so Lab's `--video` option fails, and `numba` doesn't import.

## Add what a task needs

Add system packages with `apt_install` and Python packages with `pip_install`, in Python, without writing a Dockerfile:

```python
import antioch

IMAGE = antioch.Image.isaac_sim().apt_install("git-lfs").pip_install("trimesh==4.8.3")


@antioch.function(image=IMAGE, resources=antioch.Resources(gpu="rtx-pro-6000"))
def render() -> None: ...
```

`apt_install` takes package names, each with an optional version, as `NAME` or `NAME=VERSION`. A name alone installs the version Ubuntu's archive has when the image builds, and a built image keeps it until the image changes. A pinned version builds only while the archive still carries it; NVIDIA's images run Ubuntu 24.04, and `apt-cache madison NAME` there lists the versions it offers. `pip_install` takes requirements the way pip does. Antioch builds an image once for each recipe and reuses it while the recipe stays the same, so pin a Python package whenever its version matters. `run_commands` runs any other shell command while the image builds.

A task that names no image can't take additions, so name Python's image yourself instead. Install the SDK and the extensions the task uses into it by name, and they install at your project's versions. Then add what the task needs:

```python
IMAGE = antioch.Image.from_registry("python:3.12-slim").pip_install("antioch-sim", "antioch-thermal", "trimesh==4.8.3")
```
## [/docs/extensions/isaac-sim](/docs/extensions/isaac-sim.md) — Isaac Sim extension

The Isaac Sim extension, `antioch-isaac-sim`, runs NVIDIA Isaac Sim through Antioch. It finds Isaac Sim where the image installed it, starts Kit from an `IsaacSimConfig`, streams the viewport to the console, keeps Kit's caches between runs and captures viewport images. This page shows how to add it, start Isaac Sim in a workflow task, keep Kit's caches, and use it in a notebook.

## Add the extension

From your project's folder, run:

```bash
uv run antioch extension add isaac-sim
```

The `isaac-sim-6` skill, which teaches your coding agent Isaac Sim's own APIs and how to start Isaac Sim through this extension, comes with the Antioch SDK, so `uv run antioch setup` has already copied it into your project. The extension never installs Isaac Sim itself, which comes with the image your code runs on, so your project still installs and imports on a laptop with no GPU.

## Start Isaac Sim in a task

Call `start_isaac_sim` before you import any Isaac Sim or OpenUSD module, and import those modules inside functions, so your code still imports where Isaac Sim isn't installed:

```python
import antioch
from antioch.extensions.isaac_sim import IsaacSimConfig, start_isaac_sim

CONFIG = IsaacSimConfig(physics_dt=1 / 120, render_dt=1 / 60, stream=True)


@antioch.function(image=antioch.Image.isaac_sim(), resources=antioch.Resources(gpu="rtx-pro-6000"))
def drop_cube() -> None:
    start_isaac_sim(CONFIG)
    from isaacsim.core.api.objects import DynamicCuboid
    # Build and step your scene here.
```

`IsaacSimConfig` takes the settings Kit starts with: physics and render timing, render quality, the physics engine, extra Kit extensions and arguments, and whether to stream. With `stream=True`, the run's page in the console plays the viewport live. Kit starts once in each process, so a second call with the same settings does nothing, and a call with different settings raises an error.

In a project with this extension, `antioch.Image.isaac_sim()` is NVIDIA's Isaac Sim 6.0.1 image with your SDK and this extension installed. [Task images](/docs/extensions/task-images.md) lists what that image leaves out and how to add it.

## Keep using code you already have

Code written for the SDK's built-in Isaac Sim keeps working. With the extension installed, `antioch.start_simulation(antioch.SimulationConfig(...))`, `antioch.stage()`, `antioch.world()`, `antioch.application()`, `antioch.is_running()` and `antioch.capture_viewport()` run the extension's Isaac Sim. `IsaacSimConfig` is also an `antioch.SimulationConfig`, so `@antioch.scenario(config=...)` accepts either.

A [session](/docs/platform/sessions.md) runs Antioch's engine image, which has the SDK but not this extension. Code that runs in a session therefore keeps `antioch.start_simulation()` and `antioch.SimulationConfig`.

## Keep Kit's caches between runs

On its first frames, Isaac Sim compiles its renderer's shaders and kernels, which can take minutes. Kit can skip that work when it starts with the cache a previous run saved. Pass a folder that later tasks can read too, such as one where a volume is mounted, as `kit_cache`:

```python
start_isaac_sim(CONFIG, kit_cache="/cache")
```

The cache saved in that folder loads before Kit starts. When your code ends cleanly, which means a workflow task returns or a script finishes, the task's cache is saved back to the folder. A task that fails, is stopped or is interrupted saves nothing. Each Isaac Sim release and GPU model keeps its own save in the folder, and when two tasks finish at once, the later save wins. A save holds Kit's shaders and its CUDA, OptiX and Warp caches, a few hundred megabytes that barely grow. It leaves out the textures and materials Kit builds for each scene, because a scene rebuilds them about as fast as it loads. Set `KIT_CACHE_SCENES=1` in the task's `env` to keep them as well. A cache only saves time, so a missing or unreadable cache is reported in the log and never fails a run.

If your code starts Kit itself, for example with NVIDIA's `SimulationApp`, the extension can't see when Kit starts or ends. Call `antioch.load_kit_cache("/cache")` before Kit starts and `antioch.save_kit_cache("/cache")` once the scene has rendered.

`antioch.Image.isaac_sim(cache="/cache")` takes a different approach: Kit writes all its caches straight into that folder while it runs, instead of copying a saved cache in and out. That suits one task at a time.

Kit runs what it loads from the cache, so anyone who can write to a cache folder can change what your tasks run. Trust a shared cache folder as you trust code.

## Use Isaac Sim in a notebook

The [Jupyter extension](/docs/extensions/jupyter.md)'s kernel loads this extension's notebook support whenever both are installed. Kit then keeps drawing frames between cells and while a cell awaits, a cell's output reaches the notebook after Kit takes over the process's output, and the kernel closes Kit cleanly when it shuts down. Start Isaac Sim once in the first cell, as you would in a script. Any other IPython kernel loads the same support with `%load_ext antioch.extensions.isaac_sim.notebook`.

## Go deeper

[Isaac Sim 6.0.1](/docs/simulation-capabilities/engines/isaac-sim-6-0-1.md) covers timing, rendering and the native APIs you call once Isaac Sim is running. NVIDIA's [Isaac Sim 6.0.1 documentation](https://docs.isaacsim.omniverse.nvidia.com/6.0.1/) is the API reference, and [Antioch Research](/docs/agents/antioch-research.md) lets your coding agent search it.
## [/docs/extensions/isaac-lab](/docs/extensions/isaac-lab.md) — Isaac Lab extension

The Isaac Lab extension, `antioch-isaac-lab`, runs NVIDIA Isaac Lab through Antioch. Isaac Lab runs on Isaac Sim, so this extension builds on the [Isaac Sim extension](/docs/extensions/isaac-sim.md) and installs it for you. It finds Isaac Lab where the image installed it, reads its release and starts it through Lab's own `AppLauncher`. Streaming, Kit's caches and viewport capture then work exactly as they do on Isaac Sim. This page shows how to add the extension, start Isaac Lab in a workflow task, and what changes on NVIDIA's Isaac Lab image.

## Add the extension

From your project's folder, run:

```bash
uv run antioch extension add isaac-lab
```

The `isaac-lab-3` skill, which teaches your coding agent Isaac Lab's own APIs (environments, manager terms, training and teleoperation), comes with the Antioch SDK, so `uv run antioch setup` has already copied it into your project. As with Isaac Sim, the extension never installs Isaac Lab itself, which comes with the image your code runs on.

## Start Isaac Lab in a task

Isaac Lab starts with the Isaac Sim extension's names, `start_isaac_sim` and `IsaacSimConfig`. This extension has no names of its own. Where Isaac Lab is installed, `start_isaac_sim` boots it through `AppLauncher`, so your Lab code runs as it would in Lab's own scripts:

```python
import antioch
from antioch.extensions.isaac_sim import IsaacSimConfig, start_isaac_sim


@antioch.function(image=antioch.Image.isaac_lab(), resources=antioch.Resources(gpu="rtx-pro-6000"))
def train(iterations: int = 100) -> None:
    start_isaac_sim(IsaacSimConfig(stream=True))
    import gymnasium as gym
    # Create Lab environments with gym.make and train your policy here.
```

Pass `kit_cache` to `start_isaac_sim` to keep Kit's caches between runs, as [the Isaac Sim extension](/docs/extensions/isaac-sim.md#keep-kits-caches-between-runs) explains. Where Isaac Lab isn't installed, such as on an Isaac Sim image or on your laptop, the extension still loads and the same names start Isaac Sim.

Code written for the SDK's built-in Isaac Lab keeps working: `antioch.start_simulation()` starts the extension's Isaac Lab once it is installed. A [session](/docs/platform/sessions.md) runs Antioch's engine image without this extension, so code that runs in a session keeps `antioch.start_simulation()`.

## NVIDIA's Isaac Lab image

In a project with this extension, `antioch.Image.isaac_lab()` is NVIDIA's Isaac Lab 3.0.0 image, which runs on Isaac Sim 6.2.0. Without the extension, it is Antioch's engine image with Isaac Lab 3.0 Beta 2 on Isaac Sim 6.0.1, the one sessions run. Code moving to NVIDIA's image needs these changes:

- Task IDs drop their version suffix, so `Isaac-Cartpole-v0` is `Isaac-Cartpole`.
- The task modules `isaaclab_tasks.manager_based` and `isaaclab_tasks.direct` are now `isaaclab_tasks.core` and `isaaclab_tasks.contrib`.
- `moviepy` isn't installed, so Lab's `--video` option fails until you add it with `pip_install`, and `numba` doesn't import.
- `rclpy` imports, and `ros2` runs, only inside Kit.
- `git-lfs` and `rsync` aren't installed.

[Task images](/docs/extensions/task-images.md#add-what-a-task-needs) shows how to add a package the image lacks.

## Vectorized environments and parallel tasks

A vectorized Isaac Lab environment steps many copies of a task inside one GPU process. A workflow runs separate tasks in parallel, each on its own GPU. Use both: vectorize inside a task to fill its GPU, and map a task over a list of seeds or settings to run several trainings at once.

## Go deeper

[Isaac Lab 3.0](/docs/simulation-capabilities/engines/isaac-lab-3-0.md) covers Lab on sessions and the built-in engine. [Antioch Research](/docs/agents/antioch-research.md) lets your coding agent search Isaac Lab's docs and source.
## [/docs/extensions/jupyter](/docs/extensions/jupyter.md) — Jupyter extension

The Jupyter extension, `antioch-jupyter`, runs JupyterLab in a workflow task. You keep a simulator running in the task's kernel, open the Lab in your browser, and let your coding agent run cells in the same kernel. This page shows how to add the extension, serve JupyterLab from a task, open it, and reach its kernel from an agent.

## Add the extension

From your project's folder, run:

```bash
uv run antioch extension add jupyter
```

The extension adds the `jupyter` skill and gives your agent's `jupyter_connect` tool a way to reach a task's kernel. Start a new agent session to load them.

The SDK has its own Jupyter support for sessions, and that keeps working as before: in a session project, `uv run antioch jupyter lab`, `cell` and `stop` reach your session's JupyterLab. If you remove the extension with `uv run antioch extension remove jupyter`, the SDK's own Jupyter support comes back.

## Serve JupyterLab from a task

A task serves JupyterLab when it calls `antioch.serve_jupyter()` and declares the port as `lab`. Wrap the task in an `antioch.Session`, which keeps the task up while you work in it and ends it once no one has used it for 15 minutes:

```python
import antioch

IMAGE = antioch.Image.isaac_sim().pip_install("antioch-jupyter")


@antioch.function(image=IMAGE, resources=antioch.Resources(gpu="rtx-pro-6000"), ports={"lab": 8888})
def lab() -> None:
    antioch.serve_jupyter()


notebook = antioch.Session(lab=lab)
```

The Isaac images install only the SDK and the Isaac extensions, so add `antioch-jupyter` to the image with `pip_install`. A package named this way installs at the version your project has. A task that names no image already has every extension your project has, Jupyter included. A kernel that needs no simulator can run on a CPU-only task with `antioch.Resources(cpu=1, memory="2Gi")`.

A container task serves the same JupyterLab when its command is `["antioch", "jupyter", "serve"]`:

```python
lab = antioch.Container(image=IMAGE, command=["antioch", "jupyter", "serve"], ports={"lab": 8888})
```

## Open JupyterLab

Start the session, then open JupyterLab in your browser:

```bash
uv run antioch workflow submit notebook.py::notebook
uv run antioch jupyter lab --task latest/lab
```

`--task` takes `RUN/TASK`, and `latest` names your newest run. The command forwards the task's `lab` port to your computer and opens the Lab. Keep it running while you work; pressing `Ctrl-C` closes the forward without stopping the task.

JupyterLab opens in your project's folder, so a notebook can import your project's modules. After you edit a module, reload it in the next cell with `importlib.reload(module)`. A notebook you save in JupyterLab is saved in the task, not on your computer, so download it from JupyterLab before the session ends.

## Run cells from your agent

Your coding agent reaches the same kernel through the `antioch-jupyter` MCP server's tools. `jupyter_connect(task="latest/lab")` connects to the task's kernel, `jupyter_execute` runs a cell and returns its output, with PNG and JPEG output as images, and `jupyter_kernel` interrupts, restarts or stops the kernel. The server keeps the connection between calls until the next `jupyter_connect`. You and your agent share one kernel, so a simulator the agent started in a cell is the one you see in your notebook.

## Simulators in the kernel

The kernel, `antioch-kernel`, is IPython's own kernel with Antioch's notebook support added. It names no simulator. Instead, each installed engine extension adds what its simulator needs in a notebook, and the kernel loads all of them. With the [Isaac Sim extension](/docs/extensions/isaac-sim.md#use-isaac-sim-in-a-notebook), for example, Kit keeps drawing frames between cells and while a cell awaits, so a streamed scene keeps playing in the console. Start the simulator once in the first cell and keep it running across cells; restart the kernel to start it with different settings.
## [/docs/extensions/thermal](/docs/extensions/thermal.md) — Thermal extension

The thermal extension, `antioch-thermal`, bakes physically based surface temperatures for a USD scene from measured weather, so a thermal sensor such as a PIR sees a realistic background that changes through the day. No one sets a temperature by hand. Measured sun, sky, air, humidity and wind drive a surface energy balance over the real scene geometry, and a fixed sensor reads the result each frame in about a millisecond. This page shows how to add the extension, run its pipeline, and use a baked day in a simulation.

## Add the extension

On your computer, add the extension with its `usd` extra, which lets it read USD files without a simulator:

```bash
uv run antioch extension add "thermal[usd]"
uv run antioch thermal --help
```

In an engine image, install plain `antioch-thermal` without the extra. The engine has its own USD libraries, and the extra's `usd-core` package would overwrite them and stop the engine from starting. The extension's pipeline runs on Python 3.12 to 3.14.

The extension adds the `antioch thermal` commands, the `antioch-thermal` MCP server with one tool for each command, and the `thermal` skill.

## Bake a scene

All the heavy work happens once, offline, in four steps. Each step writes its result to `output/`, and `--workdir` chooses another folder:

```bash
uv run antioch thermal export --usd scene.usd --scene scene.json
uv run antioch thermal prepare --scene scene.json
uv run antioch thermal bake --scene scene.json --day hot
uv run antioch thermal render --sensor pir.json --day hot --hours 9 --hours 12 --hours 16
```

- `export` reads the scene's meshes and the material on each face.
- `prepare` splits the surfaces near the viewpoint into patches and casts rays to find how much sky and how much of the other patches each one sees.
- `bake` steps every patch through a measured day and saves surface temperatures about every 10 minutes.
- `render` draws what the sensor sees at the hours you ask for.

`scene.json` describes your scene: where the viewpoint is and which way it faces, the USD prim to read, which way is north, and which construction each material is, such as `{"Smooth_Asphalt": "asphalt_road", "Lawn": "lawn"}`. The extension ships three measured days, `hot`, `mild` and `cold`, from NOAA weather stations. `bake` and `prepare` run on a CUDA GPU when there is one and on the CPU otherwise.

`uv run antioch thermal validate` checks the solver against measured skin temperatures at those stations and exits with an error when it misses its limits.

## Read a baked day in a simulation

A sensor or stage that a scenario adds at runtime exists only in the running engine, so export from the live stage in that case. In a running Isaac Sim, `antioch.extensions.thermal.usd.export_geometry(antioch.stage(), ...)` writes the same geometry file as `export`.

A live sensor builds its view of the scene once and then asks for radiance at any moment of the baked day:

```python
from pathlib import Path

from antioch.extensions.thermal.bake import BakedDay, Prepared
from antioch.extensions.thermal.scene import Geometry
from antioch.extensions.thermal.sensor import Sensor, SensorView
from antioch.extensions.thermal.tracer import Tracer

prepared = Prepared.load(Path("output/prepared.npz"))
sensor = Sensor.model_validate_json(Path("pir.json").read_text())
view = SensorView(sensor, Tracer(Geometry.load(Path("output/geometry.npz")), prepared.patches), prepared)
radiance = view.radiance(BakedDay.load(Path("output/bake_hot.npz")), local_time_s=16 * 3600.0)
```

The extension can also solve a person walking through the baked scene as heated geometry, with skin, clothing and hair, and draw them over the background. The `thermal` skill covers that part.
## [/docs/extensions/pir](/docs/extensions/pir.md) — PIR extension

The PIR extension, `antioch-pir`, models one channel of a passive infrared (PIR) motion sensor from its chip's datasheet, instead of from fitted gains or tables of distances. It simulates a warm person walking past one lens facet, so the distance changes the output only through geometry. The [thermal extension](/docs/extensions/thermal.md) bakes the scene background that this sensor reads. This page shows how to add the extension and run its two commands.

## Add the extension

From your project's folder, run:

```bash
uv run antioch extension add pir
```

The extension adds the `antioch pir` commands, the `antioch-pir` MCP server with one tool for each command, and the `pir` skill. Start a new agent session to load the tools and skill.

## Predict and fit a sensor

`peak-counts` predicts the channel's peak output for a person who crosses the sensor's view at each distance you give:

```bash
uv run antioch pir peak-counts --distance-m 2 --distance-m 6 --focal-length-mm 6 --thermal-lag-s 0.15 --speed-m-per-s 1 --aperture-mm2 4
```

A datasheet doesn't give four of the values the model needs: the lens facet's focal length and aperture, the sensing element's thermal lag, and the walking speed. `fit` finds them from a table of peaks you measured at known distances:

```bash
uv run antioch pir fit --table peaks.csv
```
## [/docs/scenarios/run-scenarios-and-suites](/docs/scenarios/run-scenarios-and-suites.md) — Scenarios and suites

Scenarios are Python functions with typed parameters and pass/fail checks that execute on managed sessions and save durable results. Suites group scenarios in `antioch.yaml` so you can run and compare a fixed benchmark over time. The examples below build on `falling_cube` from the [starter project](/docs/quickstart/run-your-first-simulation.md).

## Define a scenario

Decorate a Python function with `@antioch.scenario`:

```python
import antioch

HEIGHT = antioch.param(2.0, ge=0.5, le=10.0, description="Initial height in meters")


@antioch.scenario(tags=["smoke"])
def falling_cube(run: antioch.ScenarioRun, drop_height: float = HEIGHT) -> None:
    # Build the scene, step physics, and measure the outcome here.
    ...
```

Antioch passes `run` ([`ScenarioRun`](/docs/reference/python-sdk.md#scenariorun)) as the first argument so your function can record results, checks, and artifacts. Every other parameter becomes a typed scenario input. Antioch starts the simulator before calling your function, so do not call `antioch.start_simulation()` inside a scenario. On an image without Isaac, there is no simulator to start, and your function runs as plain Python. Pass `config=antioch.SimulationConfig(...)` to customize engine startup, or `config=None` when your code starts its own simulator or uses no built-in engine.

> [!WARNING]
> Import simulator modules (such as `isaacsim`, `omni`, `pxr`, or `isaaclab`) inside functions rather than at module top level. `antioch scenario collect` imports scenario files locally, where no simulator is installed.

## Define parameters and cases

Every scenario parameter requires a type annotation (`bool`, `int`, `float`, `str`, or `Literal[...]`) and a default value. Use `antioch.param()` to attach numeric bounds and descriptions.

Use `antioch.case()` to define reusable input presets, Cartesian parameter grids, or explicit combinations:

```python
low = antioch.case({"drop_height": 1.0}, id="low")
heights = antioch.case(grid={"drop_height": [0.5, 2.0, 6.0]}, id="h{drop_height}")
cases = [low, heights]
```

Passing `cases=cases` to `@antioch.scenario` registers four cases: `low` plus one case per height in `grid`. Pass `combinations=[{...}, {...}]` instead of `grid` when you want specific parameter pairs rather than a full cross-product. Assign stable `id` templates so suite comparisons align cases across runs.

## Check the outcome

Record numeric measurements with `run.add_result()` and evaluate pass/fail criteria with `run.check()`:

```python
run.add_result("final_z", final_z)
run.check("final center below 0.4 m", final_z < 0.4, detail=f"Final cube center: {final_z:.3f} m")
```

`run.check()` records a named verdict and continues running. The scenario fails if any check fails. A scenario with zero checks passes whenever it exits without raising an exception, which only verifies that the code finished.

Calling `run.check()` multiple times with the same criterion name overwrites earlier verdicts. To verify an invariant across an entire episode, track the worst value during the loop and check it once at the end. Call `run.fail(reason)` or `assert` to stop immediately as failed, or `run.skip(reason)` to mark the run skipped. Unhandled exceptions mark the run errored.

## Record what happened

Save finite, JSON-serializable scalars or dictionaries with `run.add_result(name, value)` or `run.add_results({...})`. For larger outputs, write a file to disk and upload it with `run.add_artifact`:

```python
run.add_artifact("outputs/trajectory.csv", description="Robot position at each physics step")
```

`run.add_artifact` uploads the file immediately, so write and flush it before calling. Log time series, camera frames, and 3D geometry as [telemetry](/docs/scenarios/telemetry.md) instead.

## Preview and run a scenario

Preview resolved runs locally with `collect`, then execute in the cloud with `run`:

```bash
uv run antioch scenario collect falling_cube
uv run antioch scenario run falling_cube --set drop_height=3.0
```

`collect` lists matching runs locally without starting compute. `run` snapshots your current code and executes the scenario in the cloud with `drop_height=3.0`. Pass `--cases ID` to run named cases or `--all-cases` to run every defined case. See [Run scenarios in parallel](/docs/running/parallel-simulations.md) for concurrent batch execution.

## Define a suite

Define suites under `suites:` in `antioch.yaml` to group runs you execute together:

```yaml
suites:
  sweep:
    description: Compare rebound across heights and materials
    select:
      - scenarios: [cube_bounce]
        all_cases: true
```

A run must match every filter within a selector entry; multiple entries combine their matches without duplicates. Preview the suite with `uv run antioch suite collect sweep` and execute it with `uv run antioch suite run sweep`.



`cube_bounce` declares three drop heights and two restitution values. Each case executes as an independent scenario run, and the `sweep` suite groups all six.



## Evaluate a policy

Policy evaluations follow the same scenario structure:

1. Expose the task name, random seed, and checkpoint asset version as scenario parameters.
2. Download the checkpoint with `antioch.fetch_asset()` and load it with your inference code.
3. Step the environment with policy actions while logging observations, actions, and robot state to telemetry.
4. Save summary metrics with `run.add_result()`, assert success criteria with `run.check()`, and attach raw episode rollouts with `run.add_artifact()`.

Run one episode per scenario case so each failure has an isolated run record and recording.

## Call from Python

Inside a script or notebook on a session, you can import and call a `@antioch.scenario` function directly. Start the simulator first and pass only the scenario's input keyword arguments; Antioch supplies `run` automatically and returns `run.results`:

```python
import antioch
from src.scenarios import falling_cube

antioch.start_simulation()
results = falling_cube(drop_height=3.0)
```

Direct calls save their run record, checks, and telemetry in the console, but cannot be replayed with `antioch scenario rerun`.

## Pick services and handle cancellation

In projects with multiple engine containers, pass `service="..."` to `@antioch.scenario` to select the target container. Use `profile="..."` to enable optional service profiles, and `restart_services=[...]` to restart helper services before each run so they load clean state and synced code.

In long simulation loops, call `run.raise_if_cancelled()` so cancelled runs exit promptly. The check is local and cheap enough to run on every physics step.
## [/docs/running/parallel-simulations](/docs/running/parallel-simulations.md) — Run scenarios in parallel

Run parameter sweeps, multi-seed evaluations, and suites concurrently across managed cloud GPU sessions. Each scenario case gets its own run record and Rerun recording, while Antioch starts or reuses managed sessions across the batch. The examples below use `cube_bounce` from the [starter project](/docs/quickstart/run-your-first-simulation.md).

## Preview the work before submitting

Preview the cases a command selects before starting cloud compute:

```bash
uv run antioch scenario collect cube_bounce --all-cases
```

`collect` runs locally at zero cost and lists all six `cube_bounce` cases (three drop heights across two restitution values).

To sweep ad-hoc parameter values without defining cases in Python, pass comma-separated values to `--set`. Multiple values expand into a Cartesian grid (four runs below):

```bash
uv run antioch scenario collect cube_bounce --set drop_height=1.0,4.0 --set restitution=0.0,0.9
```

## Run up to two at a time

Replace `collect` with `run` to execute the batch in the cloud:

```bash
uv run antioch scenario run cube_bounce --all-cases --parallel 2 --no-stream
```

Antioch starts or reuses managed sessions and runs up to `--parallel` scenarios concurrently (2 by default). `--parallel` is an upper bound rather than a capacity reservation: concurrency remains subject to your personal session limit, your organization's limit, and available regional GPUs. Release idle development sessions before launching large sweeps so they do not hold session slots.

## Run a suite

Use a suite for evaluations you repeat and compare across commits. The starter project's `sweep` suite selects all six `cube_bounce` cases:

```bash
uv run antioch suite collect sweep
uv run antioch suite run sweep --parallel 2 --run-name "Baseline sweep"
```

Open [Suites](/suites) to view the aggregated suite run and drill into any scenario's checks and telemetry. By contrast, `antioch scenario run` with multiple cases creates a one-off batch grouped by an `invocation_id`.

## Compare policy checkpoints

To compare two policy checkpoints, expose the checkpoint's asset version as a scenario parameter and run the same suite once per version. Select both suite runs in [Suites](/suites) and click **Compare**. **Divergent only** filters for cases whose pass/fail verdict changed; compare metric values as well to spot regressions among passing cases.

In Isaac Lab, a vectorized environment steps many task instances inside a single process and single run record; see [Distinguish two kinds of parallelism](/docs/simulation-capabilities/engines/isaac-lab-3-0.md#distinguish-two-kinds-of-parallelism).

## Detach, follow, and cancel

Pass `--detach` to exit as soon as the batch is submitted, then stream progress later with `--follow`:

```bash
uv run antioch suite run sweep --detach
uv run antioch suite show SUITE_RUN_ID --follow
```

Pressing `Ctrl-C` while following detaches your terminal while cloud execution continues. Cancel unfinished runs explicitly with `suite cancel`:

```bash
uv run antioch suite cancel SUITE_RUN_ID
```

Follow or cancel an ad-hoc `scenario run` batch using its invocation ID:

```bash
uv run antioch scenario list --invocation-id INVOCATION_ID --follow
uv run antioch scenario cancel --invocation-id INVOCATION_ID
```

## Set time limits

`--queue-timeout 30m` fails a run if no session starts for it within 30 minutes (default: `1h`). `--timeout 10m` limits per-scenario execution time including simulator startup (default: the scenario's configured timeout, or `15m`).

When runs wait in the queue, read the printed wait reason before taking action. Submitting the command again queues additional runs rather than freeing capacity.

## Rerun saved code

`scenario run` and `suite run` always package your current local code. To replay a completed run with its pinned source bundle, container image digest, and input parameters, use `antioch scenario rerun SCENARIO_RUN_ID` or `antioch suite rerun SUITE_RUN_ID`. Each rerun creates a new run ID and ignores local edits.

Identical inputs do not guarantee identical physics on their own. Pin random seeds, `SimulationConfig` settings, and asset versions when runs must match across replays.
## [/docs/scenarios/telemetry](/docs/scenarios/telemetry.md) — Record telemetry

Log scalar metrics, camera frames, and 3D geometry as Rerun telemetry to watch simulations live in Mission Control or replay them after a run finishes. Scenario runs upload their `.rrd` recording automatically, and standalone scripts and notebooks can [record telemetry](#record-telemetry-from-a-script-or-notebook) on a session as well. Telemetry is independent of `--stream` live video and records whatever your code logs.

## Record measurements over time

Create an `antioch.Logger` with an entity prefix and log values inside your simulation loop:

```python
logger = antioch.Logger("cube")

# Inside the simulation loop, after reading the cube's position:
logger.scalar("height", float(position[2]))
```

The prefix and path form the Rerun entity path (`cube/height`). Antioch stamps each sample with wall-clock time and, when an engine is active, simulation time (`sim_time`). Log scalars frequently enough to capture transient events, and record final summary metrics with `run.add_result()` so you can compare them across runs.

## Record images and 3D state

Capture RGB frames from the viewport between physics steps and log them with `logger.image()`:

```python
pixels = antioch.capture_viewport()
if pixels is not None:
    logger.image("camera/rgb", pixels)
```

Aim the viewport camera and render at least one frame before capturing. `Logger.image` compresses `uint8` RGB or RGBA arrays for viewing; attach lossless arrays with `run.add_artifact()` when exact pixel values matter. For simulated robot cameras, read the sensor output through the engine's native API rather than capturing the viewport.

For 3D state, pass Rerun archetypes (points, boxes, meshes, and transforms) to `logger.value()`. Rerun does not mirror the simulator's USD scene automatically, and logging a transform without geometry draws nothing.

## Record a policy episode

When evaluating a policy, log enough state at each control step to connect every observation to the action and state that followed:

| Data                                 | Purpose                                                                     |
| ------------------------------------ | --------------------------------------------------------------------------- |
| Task, episode ID, and seed           | Identify the trial.                                                         |
| Control step and simulation time     | Align samples when rendering and control run at different rates.            |
| Policy camera inputs and robot state | Inspect exact policy inputs rather than a third-person viewport screenshot. |
| Action and resulting state           | Compare commanded actions against actual motion.                            |
| Outcome metrics                      | Pinpoint the step that triggered success or failure.                        |

Telemetry `.rrd` files are built for interactive review rather than training pipelines. Upload full episode arrays as run artifacts instead.

## Choose a useful layout

Antioch generates a default telemetry layout from your logged entities. To arrange panels yourself, send a Rerun blueprint during the run:

```python
import rerun.blueprint as rrb

camera = rrb.Spatial2DView(origin="/cube/camera/rgb", name="Front camera")
height = rrb.TimeSeriesView(origin="/cube", contents="/cube/height")
side_by_side = rrb.Horizontal(camera, height)
run.set_blueprint(rrb.Blueprint(side_by_side, rrb.TimePanel(timeline="sim_time")))
```

A custom blueprint replaces the default layout completely, so include every view you want displayed. You can also pass a static blueprint to `@antioch.scenario(blueprint=...)`.

You can call the Rerun SDK directly (`rr.log`, `rr.set_time`, `rr.send_blueprint`) alongside `antioch.Logger`. Do not call `rr.init()` or start your own Rerun stream; Antioch manages the recording connection.

## Record telemetry from a script or notebook

Outside a scenario, wrap your code in `antioch.Telemetry` and run it on a session with `antioch service exec -- python src/main.py`:

```python
import antioch
import rerun as rr
import rerun.blueprint as rrb

with antioch.Telemetry("experiment", rrd_path="experiment.rrd") as telemetry:
    rr.send_blueprint(rrb.Blueprint(rrb.TimeSeriesView(origin="/metrics")))
    for step in range(10):
        rr.set_time("step", sequence=step)
        rr.log("metrics/error", rr.Scalars(1.0 / (step + 1)))
```

Select the session in [Mission Control](/mission-control) and open **Telemetry** to watch samples stream live, even without a simulator running. In a notebook, call `telemetry = antioch.Telemetry("experiment", rrd_path="experiment.rrd").start()` in one cell and `telemetry.stop()` in a later cell; without `rrd_path`, the recording normally goes to a temporary folder outside the project, which `antioch service cp` cannot read.

Script and notebook recordings create no scenario run and are not uploaded automatically. Copy the `.rrd` file off the session with `antioch service cp` before releasing the session.

## Open a recording in Rerun

Inspect scenario telemetry in the run's **Telemetry** tab in the console, or download the `.rrd` file and open it locally:

```bash
uv run antioch scenario download SCENARIO_RUN_ID --artifact telemetry --output outputs/telemetry.rrd
uv run rerun outputs/telemetry.rrd
```

Launch `uv run rerun` from your project environment so the viewer version matches the SDK that recorded the file.

## Diagnose missing evidence

| Symptom | What to check |
| --- | --- |
| No camera view | Verify that at least one frame rendered before `capture_viewport()` ran and returned pixels. |
| Empty plot | Check that the blueprint view path matches the logged entity path and selected timeline. |
| Empty 3D view | Log geometry (boxes, meshes, or points) in addition to transforms. |
| No live telemetry | Inspect process output for errors. Only one process per service streams live telemetry at a time, and the error names the process holding the port when it can. If it is another process, stop it. If it is your own, wait for a previous recording to finish stopping; if you called `rerun.serve_grpc()` yourself, disconnect that recording stream and remove the call. Then retry; in a notebook, call `telemetry.stop()` and start a new `antioch.Telemetry` with an unused `rrd_path`, so the retry does not overwrite the first recording. |
| Recording missing after a run | Check the run's **Output** tab for upload errors before releasing the session. |
## [/docs/scenarios/review-results](/docs/scenarios/review-results.md) — Review results

Scenario and suite runs retain their parameters, check verdicts, console output, telemetry recordings, and uploaded artifacts after compute sessions end.

## Review a scenario in the console

Open [Scenarios](/scenarios), filter by project or scenario name, and select a run:

| Tab                | Contents                                                          |
| ------------------ | ----------------------------------------------------------------- |
| Details            | Input parameters, check verdicts, and scalar metrics.             |
| Output             | Captured stdout, stderr, startup messages, and Python tracebacks. |
| Telemetry          | Interactive Rerun viewer for logged plots, images, and 3D data.   |
| Download artifacts | The `.rrd` telemetry recording and any attached files.            |

A **Failed** run recorded a failing `run.check()`, called `run.fail()`, or tripped an `assert`. An unhandled exception makes a run **Errored**, and so does a queue timeout that passes while the run still waits for compute, a build, or room under your session limit, with a queue-timeout reason; once a session is starting for it, the run keeps its place. A **Timed out** run exceeded its execution timeout. Because a run with zero checks passes whenever its function exits cleanly, verify recorded checks and metrics before trusting a passing result.

Click **Copy link** in the run header to share the run with teammates in your organization.

## Download output files

Click **Download artifacts** in the run header, or download all artifacts into `outputs/SCENARIO_RUN_ID/` from the CLI:

```bash
uv run antioch scenario download SCENARIO_RUN_ID
```

Pass `--output DIR` to save into another directory. Files written on a session without `run.add_artifact()` are deleted when the session is released. Attach per-run outputs with `run.add_artifact()`, or [publish reusable files as assets](/docs/organization/manage-assets.md).

## Review a suite

Open [Suites](/suites), select a suite, and open a run. Inspect individual scenario outcomes rather than relying on the overall pass rate alone, which can mask a critical failure or skipped case.

## Compare runs

Select two or more runs and click **Compare**. On suite runs, enable **Divergent only** to filter for cases whose pass/fail verdict changed. On scenario runs, compare **Telemetry**, **Metrics**, and **Parameters** side by side. Verify that both runs used identical inputs, seeds, and check thresholds before attributing differences to a code change.

## Inspect from the CLI

Query run records and logs from your terminal:

```bash
uv run antioch scenario list --mine --since 7d
uv run antioch scenario show SCENARIO_RUN_ID --json
uv run antioch scenario logs SCENARIO_RUN_ID
uv run antioch suite show SUITE_RUN_ID
```

Pass `--json` to print structured records for scripts and coding agents.
## [/docs/scenarios/integrating-into-ci](/docs/scenarios/integrating-into-ci.md) — Run suites in CI

Run suites in CI to gate pull requests and scheduled builds on simulation checks. Start with a small, deterministic suite that already passes reliably from a local checkout.

## Connect your CI job

Create a personal access token in **Settings → Personal access tokens** and store it in your CI provider's secrets as `ANTIOCH_TOKEN`. After checking out the repository and installing `uv`, run the suite:

```yaml
- name: Run simulation checks
  env:
    ANTIOCH_TOKEN: ${{ secrets.ANTIOCH_TOKEN }}
  run: |
    uv sync --locked
    uv run antioch suite run smoke --no-stream --parallel 2 --queue-timeout 30m --timeout 10m
```

When `ANTIOCH_TOKEN` is set, the CLI authenticates as your user without a browser login. `uv sync --locked` installs your pinned Python 3.12 environment, and `antioch suite run` executes the `smoke` suite. Set `organization_id` in `antioch.yaml` so CI fails immediately if pointed at the wrong organization.

If your project installs Antioch packages from Antioch's package index, such as an extension, also set `UV_INDEX_ANTIOCH_PASSWORD: ${{ secrets.ANTIOCH_TOKEN }}` so `uv sync` can install them. A CI job never runs `antioch setup`.

## Run the suite

`antioch suite run` waits for every scenario to finish and exits non-zero if any scenario fails or errors. Do not pass `--detach` on a step that gates the build, and set your CI job timeout higher than `--queue-timeout` plus `--timeout`.



The CI step waits for completion and fails the build when the suite fails. Cancelling the CI job does not cancel cloud runs.



If a CI job is cancelled while waiting, the suite continues running in the cloud. Run `antioch suite cancel SUITE_RUN_ID` in a cleanup step if cancelled builds should stop queued or running scenarios.

## Keep the evidence

Record the suite run ID or console URL in your build logs. When downstream steps need generated artifacts, `antioch suite show SUITE_RUN_ID` lists the member scenario runs, and `antioch scenario download SCENARIO_RUN_ID` downloads one's artifacts. To submit and await runs from Python instead of a shell step, use `antioch.Client` in the [Python SDK](/docs/reference/python-sdk.md#python-client).

Pin scenario cases, check thresholds, random seeds, engine image tags, and asset versions so CI failures reflect code changes rather than environment drift. Run a fast smoke suite on every change and larger sweeps on a schedule. CI runs share your personal and organization session limits.
## [/docs/simulation-capabilities/engines/isaac-sim-6-0-1](/docs/simulation-capabilities/engines/isaac-sim-6-0-1.md) — Isaac Sim 6.0.1

Antioch runs NVIDIA Isaac Sim 6.0.1 on cloud GPUs. Your code calls native `isaacsim` and OpenUSD (`pxr`) APIs directly while Antioch handles simulator startup, rendering, and streaming.

To start a new Isaac Sim project, install `antioch-sim[isaac-sim]` and run `antioch init`, or follow the [quickstart](/docs/quickstart/run-your-first-simulation.md).

## Start and configure Isaac

In standalone scripts, call `antioch.start_simulation()` before importing any Isaac Sim or OpenUSD modules:

```python
import antioch

CONFIG = antioch.SimulationConfig(physics_dt=1 / 120, render_dt=1 / 60, renderer_quality="balanced")


def main() -> None:
    antioch.start_simulation(CONFIG)
    from isaacsim.core.api.objects import DynamicCuboid
    # Build and step your scene here.


if __name__ == "__main__":
    main()
```

Importing Isaac modules inside functions keeps your project importable on machines without a local Isaac Sim installation.

In scenarios, pass `config=CONFIG` to `@antioch.scenario` and let Antioch start the engine before calling your function. In notebooks, call `antioch.start_simulation()` once per kernel and restart the kernel to change startup settings. The first time Isaac Sim renders on fresh compute, it spends a few minutes compiling its renderer's shaders, and later starts reuse them. Let that first render finish before you restart the kernel: a restart before then makes the next start compile them instead.

In a [workflow](/docs/workflows/overview.md) task, `antioch.Image.isaac_sim()` runs Antioch's Isaac Sim 6.0.1 engine image at your project's SDK version. Add the `antioch-isaac-sim` package to your project with `uv run antioch extension add isaac-sim`, and it runs NVIDIA's Isaac Sim 6.0.1 image instead, with your project's SDK and the package installed. NVIDIA's image runs `rclpy` and `ros2` only inside Kit, imports `torch` only once Kit has started, and has no `git`, `git-lfs`, `rsync` or `uv`. New code there starts Isaac Sim with the package's own names, `start_isaac_sim(IsaacSimConfig(...))` from `antioch.extensions.isaac_sim`, which take the same settings. `antioch.start_simulation()` and `antioch.SimulationConfig` keep working and run the same engine. A session's engine image has only the SDK, so code that runs in a session keeps them. [The Isaac Sim extension](/docs/extensions/isaac-sim.md) covers all of this in full.

## Work with native state

Once the simulator is running, `antioch.world()` returns Isaac Sim's `World`, `antioch.stage()` returns the active OpenUSD `Usd.Stage`, and `antioch.application()` returns `SimulationApp`. Use standard Isaac Sim APIs for scenes, sensors, controllers, and physics.

To port a standalone NVIDIA script, replace `SimulationApp(...)` initialization with `antioch.start_simulation()` and keep the rest of your code unchanged.

## Choose timing and rendering

`physics_dt` sets simulated seconds per physics step, and `render_dt` sets simulated seconds between rendered frames. `render_dt` must be an integer multiple of `physics_dt`: the example above steps physics at 120 Hz (`1 / 120`) and renders at 60 Hz (`1 / 60`), rendering one frame every two physics steps.

`renderer_quality` accepts `"performance"`, `"balanced"`, or `"quality"`. Changing `renderer_quality` alters RTX render settings and can affect camera sensor outputs, so keep it fixed when comparing runs. Configure sensor resolution directly on each camera prim.



Physics steps on every tick, rendering runs every second tick, scalar telemetry logs every fourth tick, and camera frames log every eighth tick. Video stream FPS reflects network delivery rather than physics rate.



## Go deeper

See the [NVIDIA Isaac Sim 6.0.1 documentation](https://docs.isaacsim.omniverse.nvidia.com/6.0.1/) for native API reference. If you use Claude Code or Codex, [Antioch Research](/docs/agents/antioch-research.md) searches the indexed 6.0.1 docs and source code directly.
## [/docs/simulation-capabilities/engines/isaac-lab-3-0](/docs/simulation-capabilities/engines/isaac-lab-3-0.md) — Isaac Lab 3.0

Antioch sessions run Isaac Lab 3.0 Beta 2 on Isaac Sim 6.0.1, and so does `antioch.Image.isaac_lab()` in a [workflow](/docs/workflows/overview.md) task. With the `antioch-isaac-lab` package in your project, `antioch.Image.isaac_lab()` runs NVIDIA's Isaac Lab 3.0.0 image instead, on Isaac Sim 6.2.0, with your project's SDK. There, task IDs and modules are renamed, Lab's `--video` fails without `moviepy`, `numba` does not import, and `rclpy` and `ros2` run only inside Kit, as [the Isaac Lab extension](/docs/extensions/isaac-lab.md) explains. Keep your native Isaac Lab environments, managers, and training scripts while running workloads on cloud GPUs and saving durable run results.

## Start a Lab project

After [creating a Python 3.12 project](/docs/running/install-in-project.md#create-a-python-project) and [signing in](/docs/quickstart/install-the-sdk.md#sign-in-to-antioch), install the `isaac-lab` extra and initialize starter files:

```bash
uv add --compile-bytecode "antioch-sim[isaac-lab]>=0.5.0"
uv run antioch init
uv run antioch scenario collect
```

`antioch init` generates a cart-pole script, a scenario, and a `Dockerfile`, and `collect` validates the scenario locally without starting compute. Run the scenario and open the result in [Scenarios](/scenarios):

```bash
uv run antioch scenario run cartpole_balance --no-stream
```

The starter cart-pole scenario exercises environment setup and checks rather than a trained policy.

## Adapt a native Lab workflow

Where standalone Isaac Lab examples use `AppLauncher`, call `antioch.start_simulation()` in your script before importing any simulator or Lab modules. Inside `@antioch.scenario` functions, Antioch starts the simulator automatically before calling your code.

Step the simulation through Lab's `SimulationContext` or environment rather than creating a second `World` with `antioch.world()`.

Run the generated cart-pole script interactively on a session:

```bash
uv run antioch session new
uv run antioch service exec --stream -- python src/main.py --seconds 60
```

If your script reads keyboard input for teleoperation, set `SimulationConfig(keyboard_navigation=False)` so the viewport does not capture key presses.

## Distinguish two kinds of parallelism

A vectorized Isaac Lab environment steps many copies of a task inside a single GPU process and saves one scenario run record. Antioch's `--parallel` flag dispatches separate scenario runs across independent cloud sessions, giving each case its own run record and Rerun recording.



Vectorized Lab environments share one process and run record. `--parallel` executes separate scenarios on independent sessions.



## Go deeper

See the [Isaac Lab 3.0 Beta 2 repository and tutorials](https://github.com/isaac-sim/IsaacLab/tree/v3.0.0-beta2) for environment design, and [Scenarios and suites](/docs/scenarios/run-scenarios-and-suites.md) for authoring checks.
## [/docs/organization/manage-assets](/docs/organization/manage-assets.md) — Assets

Assets are versioned files shared across runs and projects, such as robot USD models, scenes, datasets, and policy checkpoints. Unlike run artifacts, which belong to a single scenario run, assets are published once to your catalog and loaded by version.

## Browse the catalog

In [Assets](/assets), **Organization** lists assets published by your team and **Shared** lists assets provided by Antioch. Select a version to inspect or download it, or query the catalog from the CLI:

```bash
uv run antioch asset list --search robot
uv run antioch asset show ASSET
```

## Upload a version

Publish a new version with **Upload asset** in the console or `antioch asset push` from the CLI:

```bash
uv run antioch asset push robot.usdz --name robots/my-robot --version v1
```

Asset versions are immutable: publish updated files under a new version label. Package USD layers, references, and textures into a self-contained archive (such as `.usdz`), since local filesystem paths will not resolve on cloud sessions.

## Load a published USD asset into Isaac

After starting the simulator, load a published USD asset onto an unused stage prim path:

```python
robot = antioch.load_asset("robots/my-robot", prim_path="/World/Robot", version="v1")
```

`load_asset()` returns a `Usd.Prim`. The asset must be a USD file with a `defaultPrim`; convert Blender or OBJ meshes to USD before uploading. Visual meshes often omit physics properties, so verify scale, collision approximations, masses, and joints before running dynamics.

For non-USD files such as policy weights or datasets, download a local cached copy and load it with your own code:

```python
checkpoint = antioch.fetch_asset("policies/navigation", version="v1")
```

Always pin `version=...` in scenario evaluations. If you omit `version`, Antioch resolves the latest published version, which can change between runs.

## Publish files from Python

Publish a new asset version directly from Python:

```python
antioch.save_asset("policies/navigation", version="v2", source="checkpoint.pt")
```

The source file must exist where `save_asset()` runs. If you omit `source`, `save_asset()` packages and uploads the active OpenUSD stage instead.

## Use Isaac's own robots and environments

NVIDIA's built-in robots, props, and environments live on NVIDIA's asset server rather than in the Antioch catalog. Find the asset path in the [Isaac Sim 6.0.1 USD asset catalog](https://docs.isaacsim.omniverse.nvidia.com/6.0.1/assets/usd_assets_overview.html) and reference it under `isaacsim.storage.native.get_assets_root_path()` after simulator startup. Do not pass NVIDIA stock asset paths to `load_asset()` or `fetch_asset()`.

## Delete an asset

Check that no active projects or suites depend on an asset before deleting it. `antioch asset show` lists an asset's versions, and `antioch asset delete` says how many versions it removes and prompts for confirmation:

```bash
uv run antioch asset delete robots/my-robot
```

Without `--version`, the command deletes every version of the asset. Pass `--version` to delete one version while others remain; the last version goes only with the asset itself. Assets Antioch manages cannot be deleted. Pass `--yes` to skip confirmation in scripts. Runs and reruns referencing a deleted version will fail to fetch it.
## [/docs/quickstart/work-with-agents](/docs/quickstart/work-with-agents.md) — Work with your agent

Once you run [`antioch setup`](/docs/quickstart/set-up-your-agent.md), Claude Code and Codex can write scenarios, dispatch simulations, and inspect recordings directly. Setup copies the SDK's skills for Antioch CLI commands, workflows, scenario design, Isaac Sim, Isaac Lab, and ROS 2 into your project. It also adds two MCP servers: `antioch-research` for [Antioch Research](/docs/agents/antioch-research.md), and `antioch-jupyter`, which runs cells in a session's Jupyter kernel. Each extension you install adds its own server and skills.

## Ask for a guided first run

Start in the [starter project](/docs/quickstart/run-your-first-simulation.md) with a prompt that exercises local collection, cloud execution, and telemetry review:

```prompt
Explain which parts of this starter run locally and which run in the cloud. Show me falling_cube's inputs and checks. Collect it, run it once, and open the result. Explain the height plot and the camera images, download the telemetry recording, and tell me the run ID and which sessions are still running.
```

Your agent executes the same CLI commands as the quickstart so you can follow and verify each step.

## Ask for a bounded change

Next, ask for a scoped modification with explicit pass criteria:

```prompt
Add a measurement of the cube's maximum rebound height. Keep the existing checks. Explain where you sample it, collect the scenario, run one case, and show me the measurement and the recording.
```

For your own robot, specify the task, input parameters, pass/fail thresholds, and run count (such as measuring cross-track error along a path and checking that it stays under `0.2` m). Review the edited files, check verdicts, and telemetry recordings yourself, and verify which sessions remain active when finished.

## Give your agent these docs

Every documentation page is also served as plain Markdown for coding agents:

- [Documentation index](/docs/index.md): all pages in reading order.
- [Complete documentation](/docs/antioch-docs.md): every page combined in a single Markdown file.
- Individual pages: append `.md` to any docs URL, such as [Install and sign in](/docs/quickstart/install-the-sdk.md).

To have an agent guide a teammate through their first run interactively, point the agent at the [Agent onboarding guide](/docs/agents/onboarding.md), which is written directly as agent instructions.

## Research and native APIs

When your agent needs exact simulator APIs across Isaac Sim, OpenUSD, PhysX, Newton, or ROS 2, it queries [Antioch Research](/docs/agents/antioch-research.md) against version-matched docs and source code. For Antioch's own CLI flags, `uv run antioch COMMAND --help` reflects the exact SDK version installed in your project.
## [/docs/agents/antioch-research](/docs/agents/antioch-research.md) — Antioch Research

Antioch Research is an MCP server that lets your coding agent search documentation and source code for your simulation stack at the exact versions Antioch runs. Your agent looks up current API signatures instead of relying on training memory and cites the matching source.

You do not need to mention Research in your prompt. Your agent queries it automatically whenever it needs a simulator API or example; naming the library and file you are editing helps narrow searches. For Antioch's own CLI and configuration, the agent uses the skills that `antioch setup` copies into your project and these docs.

## Check that Research is connected

`antioch-research` ships with `antioch-sim` and is [added to your project](/docs/quickstart/set-up-your-agent.md) by `uv run antioch setup` for Claude Code and Codex. It authenticates using your existing Antioch login with no separate API key. Research is read-only and never modifies your project files or cloud sessions.

Start your agent in your project directory, then verify the connection:

### Claude Code

Run `/mcp` inside a Claude Code session or `claude mcp list` in your terminal. `antioch-research` should appear as connected, and its tool names start with `research_`.

### Codex

Run `/mcp` inside a Codex session to inspect the `antioch-research` server and its tools (`codex mcp list` in a terminal checks local configuration only, not live connectivity).

To verify end-to-end connectivity, ask your agent which Antioch Research corpora are indexed. It should return the list below. If it reports an error, see [Fix common errors](#fix-common-errors).

## Check what's indexed

Every corpus has a version. For a library that publishes versioned docs, the version is its release, such as Isaac Sim `6.0.1`; for a documentation site that does not, it is the date Antioch read the site. Research searches each corpus at its active version, matched to Antioch's runtime images, and Antioch can keep older releases for projects that still use them. When Isaac Sim or Isaac Lab is installed in your project's Python environment, Research searches the versions that release reads: its own docs and source, and the Kit, OpenUSD, PhysX, Warp and Newton releases it ships with. Isaac Sim 5.1 and 6.0 and Isaac Lab 2.3 and 3.0 each have their own. Your agent can always ask for an exact version by naming it as `corpus@version`, such as `isaac-sim-docs@5.1.0`, and the `research_versions` tool lists every version with the engines it matches.

| Corpus ID | Library | Kind | Version |
| --- | --- | --- | --- |
| [`isaac-sim-docs`](https://docs.isaacsim.omniverse.nvidia.com/6.0.1/index.html) | Isaac Sim | Docs | `6.0.1` |
| [`isaac-sim-source`](https://github.com/isaac-sim/IsaacSim/tree/v6.0.1) | Isaac Sim | Source | `v6.0.1` |
| [`isaac-lab-docs`](https://isaac-sim.github.io/IsaacLab/v3.0.0-beta2/index.html) | Isaac Lab | Docs | `3.0.0-beta2` |
| [`isaac-lab-source`](https://github.com/isaac-sim/IsaacLab/tree/v3.0.0-beta2) | Isaac Lab | Source | `v3.0.0-beta2` |
| [`omniverse-docs`](https://docs.omniverse.nvidia.com/ov/latest/index.html) | Omniverse platform, physics, and extensions | Docs | `2026-08-12` (crawl date) |
| [`kit-docs`](https://docs.omniverse.nvidia.com/kit/docs/kit-manual/110.1.2/index.html) | Omniverse Kit manual | Docs | `110.1.2` |
| [`openusd-docs`](https://openusd.org/25.11/intro.html) | OpenUSD | Docs | `25.11` |
| [`physx-docs`](https://nvidia-omniverse.github.io/PhysX/physx/5.8.0/index.html) | PhysX | Docs | `5.8.0` |
| [`newton-docs`](https://newton-physics.github.io/newton/1.2.1/index.html) | Newton | Docs | `1.2.1` |
| [`warp-docs`](https://nvidia.github.io/warp/v1.13/index.html) | Warp | Docs | `1.13` |
| [`warp-source`](https://github.com/NVIDIA/warp/tree/v1.13.0) | Warp | Source | `v1.13.0` |
| [`cosmos-docs`](https://docs.nvidia.com/cosmos/latest/index.html) | Cosmos and the Cosmos Cookbook | Docs | `2026-08-12` (crawl date) |
| [`nurec-docs`](https://docs.nvidia.com/nurec/index.html) | NuRec | Docs | `2026-08-12` (crawl date) |
| [`isaac-ros-docs`](https://nvidia-isaac-ros.github.io/index.html) | Isaac ROS | Docs | `2026-08-12` (crawl date) |
| [`curobo-docs`](https://curobo.org/index.html) | cuRobo | Docs | `2026-08-12` (crawl date) |
| [`curobo-source`](https://github.com/NVlabs/curobo/tree/v0.8.0) | cuRobo | Source | `v0.8.0` |
| [`skrl-docs`](https://skrl.readthedocs.io/en/latest/index.html) | skrl | Docs | `2026-08-12` (crawl date) |
| [`rsl-rl-source`](https://github.com/leggedrobotics/rsl_rl/tree/v5.0.1) | RSL-RL | Source | `v5.0.1` |
| [`rl-games-source`](https://github.com/isaac-sim/rl_games/tree/python3.11) | rl_games | Source | `python3.11` |
| [`gymnasium-source`](https://github.com/Farama-Foundation/Gymnasium/tree/v1.2.1) | Gymnasium | Source | `v1.2.1` |
| [`rerun-docs`](https://rerun.io/docs/0.43.0/overview/what-is-rerun) | Rerun guide and Python reference | Docs | `0.43.0` |
| [`rerun-source`](https://github.com/rerun-io/rerun/tree/0.43.0) | Rerun Python SDK and examples | Source | `0.43.0` |
| [`ros2-docs`](https://docs.ros.org/en/jazzy/index.html) | ROS 2 concepts, tutorials, and guides | Docs | `jazzy` |
| [`ros2-api`](https://docs.ros.org/en/jazzy/API-Docs.html) | ROS 2 Python and message reference | Docs | `jazzy` |
| [`rclpy-source`](https://github.com/ros2/rclpy/tree/7.1.12) | rclpy | Source | `7.1.12` |
| [`nav2-docs`](https://docs.nav2.org/jazzy/) | Nav2 | Docs | `jazzy` |
| [`ros2-control-docs`](https://control.ros.org/jazzy/index.html) | ros2_control | Docs | `jazzy` |
| [`moveit2-docs`](https://moveit.picknik.ai/main/index.html) | MoveIt 2 | Docs | `2026-09-28` (crawl date) |

Notes on specific corpora:

- **rclpy:** Indexed from the Jazzy release source tree because upstream Jazzy API reference pages are empty.
- **MoveIt 2:** MoveIt does not publish separate Jazzy documentation, so `moveit2-docs` tracks Rolling and may include newer APIs. Verify MoveIt signatures against the package installed in your service image.
- **Deprecated Isaac Sim APIs:** Deprecated extensions are excluded from the index, including legacy `isaacsim.core.api` `World`, objects, and scenes. Inspect those symbols directly with `inspect.signature()` or `inspect.getsource()` in a [Jupyter kernel](/docs/running/notebooks.md#work-in-jupyter) on your session.

## Fix common errors

If a tool reports **not signed in**, the error message names the `ANTIOCH_ENV` deployment it checked. Start your agent with the same `ANTIOCH_ENV` as your terminal login, or run the `antioch auth login` command printed in the error. For first-time login, see [Sign in to Antioch](/docs/quickstart/install-the-sdk.md#sign-in-to-antioch).

If a tool reports **research is not configured on this Antioch deployment**, your agent is pointed at an Antioch environment without Research enabled. Verify that your agent uses the same `ANTIOCH_ENV` as your other `antioch` commands.
## [/docs/agents/onboarding](/docs/agents/onboarding.md) — Agent onboarding guide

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
## [/docs/organization/manage-your-team](/docs/organization/manage-your-team.md) — Team and organizations

Organizations group your team's projects, run history, secrets, and assets. Each member signs in with their own account and runs isolated sessions.

## Open the team page

Select **Team** from your account menu in the console. **Members** lists active teammates, **Support** lists Antioch support staff with access, and **Invites** lists pending invitations.

## Invite or change access

Organization admins can invite members and change roles. Click **Invite**, enter an email address, and choose a role. Revoke pending invitations from the **Invites** tab.

Use the menu on a member's row to change their role or remove them from the organization. Removing a member preserves their historical runs, results, and published assets.

| Role          | Permissions                                                      |
| ------------- | ---------------------------------------------------------------- |
| Member        | Use Antioch and view the team list.                              |
| Admin         | All Member permissions, plus inviting people and managing roles. |
| Support staff | Antioch staff granted support access to your organization.       |

Contact an organization admin or Antioch support if you need role or membership changes.

## Switch organizations

If you belong to multiple organizations, click **Switch organization** in the console account menu. The CLI tracks its active organization separately:

```bash
uv run antioch auth whoami
uv run antioch auth switch
```

Set `organization_id` in `antioch.yaml` to bind a project to one organization.
## [/docs/organization/account-settings](/docs/organization/account-settings.md) — Account settings

Manage personal access tokens, organization secrets, and console appearance under **Settings** in your account menu.

## Create a personal access token

A personal access token lets a CI job or script authenticate with Antioch without a browser login. Under **Personal access tokens**, click **Generate token**, enter a name, and select an expiration date.

> [!NOTE]
> Copy the token immediately. Antioch displays the secret value only once. Store it in a secret manager and expose it as `ANTIOCH_TOKEN` in your job's environment so the CLI reads it without writing credentials to disk.

A token acts as your user account for running simulations and calling the API, but cannot manage team members, manage other tokens, or open Mission Control workspaces. To rotate a token, update `ANTIOCH_TOKEN` in your job's secret store before revoking the old token.

## Store a secret for your organization

Organization secrets store named sets of encrypted environment variables shared across your team. Create a secret under **Settings → Secrets** with **Create secret**, or from the CLI:

```bash
uv run antioch secret create openai OPENAI_API_KEY="$OPENAI_API_KEY"
```

Session services load a secret by listing its name under [`secrets:` in `antioch.yaml`](/docs/running/understand-antioch-yaml.md#give-a-service-a-secret), and workflow tasks read secrets via `antioch.Secret.from_name`.

**Settings** displays each secret's variable names without exposing their values. Click **Edit** to update, add, or remove keys. Sessions started after saving receive the updated values, and so does each new workflow run that reads the stored secret by name. A running session keeps the values it started with, including one Antioch reuses for your next scenario run, so to use a rotated key in a scenario run, start a new session and pass its ID with `--session`.

Creating, editing, or deleting secrets requires an interactive browser sign-in. Personal access tokens can list secrets and launch workloads that read them, but cannot modify secret values.

## Account and organization settings

**Settings** shows your profile and active organization; manage teammates on [Team](/docs/organization/manage-your-team.md). Switch your console organization from the account menu, and check or switch your CLI organization separately with `antioch auth whoami` and `antioch auth switch`.

## Appearance

Under **Appearance**, select **Light**, **Dark**, or **System**. Theme preference applies to the current browser only.
## [/docs/organization/track-compute-usage](/docs/organization/track-compute-usage.md) — Usage

Track your organization's workflow compute and session hours by project and team member on the [Usage](/usage) page.

## Review usage

Open [Usage](/usage), choose a date range, and filter by project or member. Recent session intervals can take a few minutes to appear.

## Understand usage

For an organization that runs workflows, Usage shows one figure for sessions and workflows alike:

- **GPU hours** for each GPU type, **CPU hours** in core-hours and **memory hours** in GiB-hours: what each session and workflow task asked for, for as long as it held it. A session counts from its start until its compute is released; a workflow task counts from when it is placed on a machine until it ends, including pulling its image and downloading its inputs. Concurrent work adds together.
- **In use now:** the GPUs and CPU cores sessions and workflow tasks hold right now.

Pick GPU, CPU or memory hours to chart that resource for each day (UTC) of the selected range; the same figures appear for each member below, most first. A GPU task that leaves `cpu` and `memory` unset gets its GPUs' share of the machine, and that share is what it counts. The CLI reports the same figures:

```bash
uv run antioch usage
```

## Understand session time

Usage measures wall-clock session hours: one session running for one hour records one session hour, and two concurrent sessions running for one hour record two. Running multiple services inside a single session does not multiply session hours.

Both interactive sessions (`antioch session new`) and managed sessions started by Antioch for your scenario and suite runs count until released, including idle time before timeout. Image builds and Mission Control browser workspaces do not consume session hours.

Usage reports duration rather than cost. Because a single session can execute multiple commands or scenario runs, session time is tracked per session rather than per scenario.

## Release a session

Usage stops accruing as soon as Antioch accepts a release request. Release a session from its row in the console or from the CLI:

```bash
uv run antioch session release SESSION_ID
```

See [Sessions](/docs/platform/sessions.md#idle-timeout) for automatic idle timeout defaults and overrides.
## [/docs/help/troubleshooting](/docs/help/troubleshooting.md) — Troubleshooting

Diagnose common setup, build, session, and scenario errors by workflow stage. Keep the run, session, or build ID from the error message so you can inspect that exact operation.

## Setup and collection

| Symptom | Resolution |
| --- | --- |
| `antioch` is missing or rejects documented flags | Run `uv run antioch version` from your project directory and check `uv run antioch COMMAND --help`. |
| Wrong organization is active | Run `uv run antioch auth whoami` and `uv run antioch auth switch`. Console and CLI organization selections are separate. |
| `collect` fails importing simulator modules | Move simulator imports (`isaacsim`, `omni`, `pxr`, `isaaclab`) inside functions. Collection runs locally without a simulator installed. |
| Scenario is missing from `collect` | Check `scenario_paths` in `antioch.yaml`, `@antioch.scenario`, parameter type annotations and defaults, and any collection errors. |
| Package works locally but fails on a session | Install the package in your `Dockerfile` and start a new session. |
| `uv run` stops with `401 Unauthorized` in a fresh clone | uv has no credential for Antioch's package index yet. Run `uvx --from antioch-sim antioch setup` once in the clone. A CI job sets `UV_INDEX_ANTIOCH_PASSWORD` from its token secret instead. |
| Your agent has no Antioch tools or skills | Run `uv run antioch setup` in the project and start a new agent session there. In Claude Code, enable the servers whose names start with `antioch-`. |

## Waiting, builds, and startup

When a run stays queued, check the printed wait reason first. Personal session limits, organization limits, `--parallel` caps, and regional GPU capacity each require a different fix; re-running the command only queues additional runs.

When an image build fails, inspect the service name and build log tail printed by the CLI before retrying. If the CLI loses its connection right after submission, your runs may already exist; run the printed lookup command before submitting again.

If a session never becomes `ready`, a service `healthcheck` may be failing, or a helper container (such as `ros:jazzy`) may be exiting immediately because its default command expects a terminal. Set `entrypoint: []` and `command: []` (or pass `--idle SERVICE` to `session new`) for idle helper containers, and check `uv run antioch session status` and `uv run antioch service logs` instead of launching more sessions.

## Running and results

| Symptom | Resolution |
| --- | --- |
| Check fails | Inspect the check detail, input parameters, and telemetry before changing thresholds. |
| Scenario run errors | Open the **Output** tab or run `uv run antioch scenario logs SCENARIO_RUN_ID` to read the traceback. |
| Local file edits have no effect | Check `sync` mappings and `.gitignore` rules, and restart any process or service that was already running. |
| `rerun` ignores local edits | Expected behavior: `rerun` replays the pinned source snapshot from the original run. Use `run` to test local changes. |
| Telemetry panel is empty | Check logger calls, entity paths, and active timelines. See [Record telemetry](/docs/scenarios/telemetry.md#diagnose-missing-evidence). |
| Artifact upload fails | Copy the files named in the error off the session with `antioch service cp` before releasing the session. |

## Notebooks and sessions

A Jupyter kernel retains state only while its session is running and loses state whenever you restart the kernel. Download any `.ipynb` files edited in JupyterLab before running another command or releasing the session.

Closing a terminal or Mission Control viewer does not release a session. Run `uv run antioch session list` and release sessions you no longer need.

## Ask for help

When contacting support, include the run or session ID (or console URL), `uv run antioch version --json`, the command you ran, the full error message, and what you expected. Redact personal access tokens, secret values, and presigned URLs.
## [/docs/examples/index](/docs/examples/index.md) — Examples

Each example walks through runnable code and the commands to run it on Antioch compute. If you're new to Antioch, start with the falling cube.



**[Drop a falling cube](/docs/examples/falling-cube.md)**

Isaac Sim

Drop a cube, inspect its checks and telemetry recording, and sweep six combinations of drop height and restitution in parallel. The quickstart uses this project.





**[Build a waypoint controller](/docs/running/work-interactively.md)**

Isaac Sim

Write a steering function for an NVIDIA Jetbot, watch it drive on an interactive session while you edit, and evaluate it as a scenario across three routes and two speeds.





**[Run an Isaac Lab cart-pole](/docs/examples/cart-pole.md)**

Isaac Lab

Create an Isaac Lab cart-pole project with `antioch init`, run its scenario, and stream its script from a session.





**[Toss balls in parallel with a workflow](/docs/examples/hello-world-workflow.md)**

Workflows

Simulate five ball tosses in parallel as workflow tasks, record each flight as a scenario run, and find the angle that flies farthest.



## Browser examples

If you'd rather work in the browser, open the **Run** tab in [Mission Control](/mission-control) to launch Antioch's public examples or your organization's repositories. Those are separate from the projects on this page; see [Try an example in the browser](/docs/running/mission-control-overview.md#try-an-example-in-the-browser).
## [/docs/examples/falling-cube](/docs/examples/falling-cube.md) — Drop a falling cube

In this example you'll drop a 0.5 m cube onto the ground in Isaac Sim, inspect its checks and telemetry recording, and then sweep six combinations of drop height and restitution in parallel. It uses the quickstart's starter project, so it's the quickest way to see how Antioch runs scenarios and suites on managed compute and saves the results for replay.

Note that you'll need an Antioch account and [uv](https://docs.astral.sh/uv/) installed on your computer. Image builds and simulations run on Antioch compute, so you don't need a local GPU or simulator.

## Get the project

Download the [falling cube project](/docs-downloads/antioch-cube-starter.zip), extract it, and open a terminal in the extracted directory. Install its dependencies, generate `antioch.yaml`, and sign in:

```bash
uv sync --locked
uv run antioch init
uv run antioch auth login
```

The project's two scenarios live in `src/scenarios.py`. `falling_cube` drops a cube once and checks that its center finishes below 0.4 m and that the camera recorded at least one usable frame. `cube_bounce` varies `drop_height` and `restitution`, and the `sweep` suite runs all six combinations.

## Run it

Run the single drop scenario on managed compute:

```bash
uv run antioch scenario run falling_cube --no-stream
```

Antioch builds or reuses the container image, starts compute for the run, and prints a run ID when it finishes. Open the run in [Scenarios](/scenarios) to inspect its checks, then open **Telemetry** to watch the cube's height settle near 0.25 m and review the captured frames.

Next, run all six cases in the `sweep` suite, two at a time:

```bash
uv run antioch suite run sweep --parallel 2 --no-stream
```

Open the batch in [Suites](/suites) to compare how drop height and restitution affect the rebound height. Each case gets its own run record, checks, and telemetry plot.

## Next steps

- [Run your first simulation](/docs/quickstart/run-your-first-simulation.md) walks through this project step by step, including replaying the recording locally in Rerun.
- [Run scenarios in parallel](/docs/running/parallel-simulations.md) explains how to filter cases, adjust concurrency, and compare suites.
- [`src/scenarios.py`](/docs-downloads/antioch-cube-starter/src/scenarios.py) shows how the checks and telemetry in this project are written.
## [/docs/running/work-interactively](/docs/running/work-interactively.md) — Build a waypoint controller

This example teaches you to write a waypoint-following controller for an NVIDIA Jetbot. You'll iterate on it live on a cloud GPU session, then test it as a repeatable scenario, and along the way see how Antioch syncs your local edits to a running session.

Note that you'll need an Antioch account and [uv](https://docs.astral.sh/uv/) installed on your computer. This project is separate from the quickstart's falling cube, and its scene loads NVIDIA's Jetbot from NVIDIA's asset server, so your session needs outbound access to that server.

## Get the project

Download the [waypoint controller project](/docs-downloads/antioch-waypoint-starter.zip), extract it, and open a terminal in the extracted directory. Install its dependencies, generate `antioch.yaml`, and check your login:

```bash
uv sync --locked
uv run antioch init
uv run antioch auth whoami
```

If you aren't signed in yet, run `uv run antioch auth login`. The project contains these files:

| File                         | Purpose                                                                           |
| ---------------------------- | --------------------------------------------------------------------------------- |
| `src/controller.py`          | Computes linear and angular velocity commands from the robot's pose and waypoint. |
| `src/simulation.py`          | Loads the Jetbot, steps physics, reads robot pose, and calls the controller.      |
| `src/main.py`                | Runs the simulation interactively as a script.                                    |
| `src/scenarios.py`           | Evaluates the same simulation as a scenario with checks and telemetry.            |
| `notebooks/controller.ipynb` | Tests steering math offline and inspects scenario outputs.                        |

## Run it

Open `src/controller.py` and find `steer`, which turns heading error into forward and turning speeds. As written, the robot drives forward even when facing away from its next waypoint. Replace the marked `forward` assignment so speed scales down in turns and drops to zero when the waypoint is behind the robot:

```python
forward = min(max_speed, distance) * max(0.0, cos(heading_error))
```

`cos` is already imported, and `steer_reference` in the same file has a completed version to compare against. Verify the steering math locally without starting cloud compute:

```bash
uv run python -m src.check_controller
```

All three checks should pass, including the facing-away check that failed before your edit. These checks verify the steering math, not the robot's physics.

Start an interactive session and note the printed `SESSION_ID`:

```bash
uv run antioch session new
```

The session stays running across script invocations. Run the simulation script on it with live streaming enabled:

```bash
uv run antioch service exec --stream -- python -m src.main
```

By default, `src/main.py` runs the `corner` route at 0.2 m/s (pass `--route` or `--max-speed` to try other values). Open [Mission Control](/mission-control), select your session, and click **Connect** to watch the Jetbot steer toward each waypoint. When the script finishes, your terminal prints the waypoints reached and final distance to the goal.

## Edit and run again

Adjust the turn gain (`2.5`) in `steer`, save `src/controller.py`, and run `service exec` again to see how the robot handles the corner. Antioch syncs changed files to the session before each command starts, though a script that's already running keeps the code it loaded at startup.

## Test it as a scenario

Because `src/scenarios.py` calls the same `run_route` function as the script, you can evaluate your edited controller as a scenario without duplicating code. Once the script finishes, preview and run `follow_waypoints` on the same session:

```bash
uv run antioch scenario collect follow_waypoints
uv run antioch scenario run follow_waypoints --session SESSION_ID --no-stream
```

Don't edit files while the scenario runs. When it finishes, open the run in [Scenarios](/scenarios). **Details** shows the waypoints reached, final distance to the goal, and simulated time, and **Telemetry** plots the planned route against the robot's path. The checks cover only waypoint order and final distance, not obstacle avoidance or real-world safety.

Release the session when you finish:

```bash
uv run antioch session release SESSION_ID
```

## Next steps

- [Run scenarios in parallel](/docs/running/parallel-simulations.md) explains how to evaluate all six `follow_waypoints` cases (three routes across two speeds), up to two at a time by default, by passing `--all-cases` without `--session`, or by running the `sweep` suite.
- [Develop locally](/docs/running/local-development.md) covers interactive shells, copying files off a session, and how source sync works.
- [`src/controller.py`](/docs-downloads/antioch-waypoint-starter/src/controller.py) shows the starter `steer` function alongside `steer_reference`.
## [/docs/examples/cart-pole](/docs/examples/cart-pole.md) — Run an Isaac Lab cart-pole

In this example you'll create an Isaac Lab cart-pole project, run its scenario on managed compute, and stream its script from a session. You'll see how Isaac Lab environments, checks, and live streams run on Antioch. The starter drives the cart with a sine effort rather than a trained policy.

Note that you'll need an Antioch account, [uv](https://docs.astral.sh/uv/), and a [Python 3.12 project](/docs/running/install-in-project.md#create-a-python-project). If you haven't [signed in](/docs/quickstart/install-the-sdk.md#sign-in-to-antioch) yet, run `uv run antioch auth login` after installing the SDK.

## Get the project

You don't need to download an archive because `antioch init` writes the project for you. From your project directory, add `antioch-sim` with the `isaac-lab` extra, initialize the project, and preview its scenarios:

```bash
uv add --compile-bytecode "antioch-sim[isaac-lab]>=0.5.0"
uv run antioch init
uv run antioch scenario collect
```

`antioch init` creates `antioch.yaml`, a `Dockerfile`, `src/main.py`, and `src/scenarios.py`. `antioch scenario collect` lists the generated scenarios (`cartpole_balance` and `cartpole_drive`) locally without starting compute.

## Run it

Run the `cartpole_balance` scenario on managed compute:

```bash
uv run antioch scenario run cartpole_balance --no-stream
```

When the run finishes, open it in [Scenarios](/scenarios) to inspect its checks, pole-angle telemetry, and captured frames.

To watch the script live instead, start a session and note the printed `SESSION_ID`:

```bash
uv run antioch session new
```

Then run `src/main.py` on that session with streaming enabled:

```bash
uv run antioch service exec --session SESSION_ID --stream -- python src/main.py --seconds 60
```

Open [Mission Control](/mission-control), select your session, and click **Connect** to watch the stream. When you finish, release the session:

```bash
uv run antioch session release SESSION_ID
```

## Next steps

- [Isaac Lab 3.0](/docs/simulation-capabilities/engines/isaac-lab-3-0.md) explains how to adapt your own Isaac Lab environments and how vectorized environments differ from Antioch's `--parallel` runs.
- [Sessions](/docs/platform/sessions.md) covers how sessions start, time out when idle, and release.
## [/docs/examples/hello-world-workflow](/docs/examples/hello-world-workflow.md) — Toss balls in parallel with a workflow

In this example you'll run a workflow that simulates ball tosses at five launch angles in parallel and reports which one flew farthest. You'll see how tasks fan out with `.map()`, pass their outputs to a downstream task, and record each simulation as a scenario run you can replay.

Note that you'll need an organization with Workflows Alpha and a project you've [signed in from](/docs/quickstart/install-the-sdk.md).

## Get the project

This workflow lives in a single Python file. Open [Workflows](/workflows) in the console, follow the tour to its last card (reopen it from the top-right help icon if you've dismissed it), choose **Copy hello_world.py**, and save the file in your project directory as `hello_world.py`.

## Run it

Run the workflow and wait for its result:

```bash
uv run antioch workflow run hello_world.py
```

The CLI prints a link to the run in the console and, once it finishes, the angle that flew farthest. To test a different number of angles, pass the `tosses` input with `-p`:

```bash
uv run antioch workflow run hello_world.py -p tosses=7
```

Open the console link and select **Tasks** to see `plan_angles` fan out into the parallel `toss` tasks and feed their results into `compare_tosses`. Open **Scenarios** to inspect or replay any individual toss.

## Next steps

- [Write and run a workflow](/docs/workflows/write-and-run.md) walks through `hello_world.py` task by task.
- [Run a workflow in the console](/docs/workflows/run-in-the-console.md) shows how to save a workflow and start new runs with different inputs.
## [/docs/reference/python-sdk](/docs/reference/python-sdk.md) — Python SDK

Import `antioch` inside simulation containers to author scenarios, start engines, and log telemetry, or use `antioch.Client` from local scripts and CI jobs to submit and inspect cloud runs.

## Workflow authoring and execution

Use these calls to define tasks, connect them in a workflow, and start a run from Python. For a worked example, see [Write and run a workflow](/docs/workflows/write-and-run.md).



| API | What it does |
| --- | --- |
| `@antioch.function` | Defines a typed Python function as a task. Pass `resources=` to the decorator to choose the task’s [compute resources](/docs/reference/python-sdk.md#workflow-compute-resources). |
| `@antioch.workflow` | Defines a workflow. Its parameters are the run’s inputs. Passing one task’s output to another makes the second wait for the first. The workflow’s return value is the run’s result. |
| `task.map(items)` | Calls the task once per item. The calls can run in parallel. A task that takes the resulting list waits for all calls and receives their results in input order. |
| `workflow.submit(...)` | Starts a managed run with the supplied arguments and returns a run handle while the workflow executes. |
| `run.wait()` | Waits for the workflow’s return value. A failed or cancelled run raises `RunFailed`. With `timeout_s=`, an expired wait raises `TimeoutError` and the run continues. |
| `antioch.Session(...)` | Starts the tasks you give it by name, such as `antioch.Session(sim=sim)`, as one run whose tasks stay up while you work in them. Call `start()` and `stop()`, or use a `with` block. It ends once no one has used any of its tasks for 15 minutes. |



## Workflow compute resources

Pass `antioch.Resources(...)` to `@antioch.function(resources=...)` to specify the compute for each call. A task container and each of its sidecars can request their own resources.



| Field | Accepted values | When omitted |
| --- | --- | --- |
| `cpu` | A number of CPU cores, at least `0.001`. For example, `0.25` requests a quarter of a core. | 1 core for CPU-only tasks. GPU tasks receive their GPUs’ share of the node’s available CPU. |
| `memory` | A positive integer in MiB, or a whole-number string ending in `Mi`, `Gi`, or `Ti`. For example, `512` and `"512Mi"` request the same amount. | 2 GiB for CPU-only tasks. GPU tasks receive their GPUs’ share of the node’s available memory. |
| `gpu` | A model name for one GPU, or `"model:count"` for a positive whole number of GPUs of that model. | CPU-only. |
| `disk` | Ephemeral scratch space. Accepts the same units as `memory`, for example `"4Gi"`. | 256 MiB requested, with a 20 GiB limit. |



**GPU models and counts.** In the US Central workflow region, use `"rtx-pro-6000"` for an NVIDIA RTX PRO 6000 or `"h200"` for an NVIDIA H200. You can request one through eight GPUs of the same model per task. For example, `antioch.Resources(gpu="h200:4")` requests four H200s on one node. The task and its sidecars must fit on one node. Antioch checks that fit at submission, and a run that fits can still queue for free capacity.

## Scenario authoring

| Symbol | Description |
| --- | --- |
| `scenario(...)` | Decorates a typed Python function as a scenario. Antioch passes `ScenarioRun` first; all other parameters require a type annotation and default value. |
| `antioch.Scenario(...)` | Use `with antioch.Scenario("name") as run:` inside a task to record one simulation. Log telemetry in the block and use `run` to save results and checks. An optional `blueprint` sets the replay layout. |
| `param(default, ...)` | Attaches numeric bounds (`ge`, `le`) and a `description` to a parameter. |
| `case(...)` | Defines a named input preset, a Cartesian `grid`, or explicit `combinations`. |
| `ScenarioRun` | Reads active inputs and records scalar results, pass/fail checks, and artifacts. |
| `Logger(prefix)` | Logs time-stamped scalars, images, and Rerun values to the active recording. |

`@antioch.scenario` also accepts `name`, `description`, `tags`, `cases`, `config`, `blueprint`, `service`, `profile`, and `restart_services`; see [Scenarios and suites](/docs/scenarios/run-scenarios-and-suites.md).

## ScenarioRun

| Member                                             | Description                                      |
| -------------------------------------------------- | ------------------------------------------------ |
| `params`, `case_id`, `tags`                        | Resolved input parameters, case ID, and tags.    |
| `scenario_run_id`, `suite_run_id`                  | Identifiers for the scenario and parent suite.   |
| `add_result(name, value)` / `add_results(mapping)` | Record finite, JSON-serializable scalar metrics. |
| `check(criterion, passed, detail=...)`             | Record a named pass/fail verdict and continue.   |
| `add_artifact(path, description=...)`              | Upload an existing local file immediately.       |
| `set_blueprint(blueprint)`                         | Override the recording's Rerun viewer layout.    |
| `raise_if_cancelled()`                             | Raise immediately if the run has been cancelled. |
| `fail(reason)` / `skip(reason)`                    | Terminate execution early as failed or skipped.  |

Calling `check()` multiple times with the same `criterion` overwrites earlier verdicts. A run with zero checks passes if it exits without raising an exception.

## Simulation startup and native objects

In standalone scripts and notebooks, `start_simulation(config)` initializes the simulator using `SimulationConfig` (`physics_dt`, `render_dt`, `renderer_quality`, `extensions`, `stream`, `keyboard_navigation`). A dispatched scenario with a `SimulationConfig` starts the engine before calling your function; a scenario that declares a simulator and that you call directly from your own code needs `start_simulation(config)` first. In a workflow task, new code can start Isaac Sim with the `antioch-isaac-sim` package's own names instead; see [Isaac Sim 6.0.1](/docs/simulation-capabilities/engines/isaac-sim-6-0-1.md#start-and-configure-isaac).

Once initialized, `world()`, `stage()`, and `application()` return Isaac Sim's `World`, the OpenUSD `Usd.Stage`, and `SimulationApp`. In Isaac Lab, step through Lab's `SimulationContext` or environment instead. See [Isaac Sim 6.0.1](/docs/simulation-capabilities/engines/isaac-sim-6-0-1.md) and [Isaac Lab 3.0](/docs/simulation-capabilities/engines/isaac-lab-3-0.md).

## Logger

```python
logger = antioch.Logger("robot")
logger.scalar("error_m", error_m)
logger.image("camera/front", rgb)
```

In addition to `scalar()` and `image()`, `value(path, value)` accepts any Rerun archetype. Text methods write to the terminal (`info` to standard output, `warning` and `error` to standard error) and, when recording, to telemetry. Outside an active scenario or `antioch.Telemetry` context, `scalar()`, `image()`, and `value()` are no-ops. See [Record telemetry](/docs/scenarios/telemetry.md).

## Python client

```python
import antioch

with antioch.Client() as client:
    collected = client.scenario.collect("cube_bounce", all_cases=True)
    submission = client.scenario.submit(collected.runs, parallel=2, stream=False)
    print(submission.invocation_id)
    outcome = submission.wait()
    for run in outcome.runs:
        print(run.scenario_run_id, run.outcome, run.results)
```

Run this script from the starter project: `collect()` resolves cases locally, and `submit()` dispatches them to cloud sessions. `Client` executes scenarios defined in your project's `scenario_paths`; it cannot serialize arbitrary local Python functions.

`Client` provides `scenario`, `suite`, `session`, `service`, `jupyter`, and `asset` groups matching the CLI. Submission handles expose run IDs along with `events()`, `wait()`, and `cancel()`. Closing `Client` or interrupting `wait()` detaches locally without cancelling cloud runs or releasing sessions.

If a submission's HTTP response is lost, look up recent runs by invocation before retrying so you do not submit duplicate runs.
## [/docs/reference/cli](/docs/reference/cli.md) — CLI

Use the `antioch` CLI to manage sessions, run scripts and scenarios, and publish assets from your terminal. Run `uv run antioch --help` or `uv run antioch COMMAND --help` for the complete flag list in your installed version.

Prefix commands with `uv run` inside your project directory so they use the project's pinned `antioch-sim` version. Each extension you add with `uv run antioch extension add NAME` brings a command of its own, such as `antioch thermal`, and `uv run antioch --help` lists it.

## Setup and identity

| Command                            | Description                                                            |
| ---------------------------------- | ---------------------------------------------------------------------- |
| `antioch version`                  | Print CLI, platform, plugin, and runtime versions.                     |
| `antioch auth login`               | Sign in via your browser.                                              |
| `antioch auth whoami`              | Display active user, organization, and limits.                         |
| `antioch auth switch`              | Switch the CLI's active organization.                                  |
| `antioch auth registry login HOST` | Store pull credentials for a private container registry.               |
| `antioch init`                     | Generate `antioch.yaml`, `Dockerfile`, and starter files for sessions. |
| `antioch setup`                    | Set up your project for your coding agent and sign in.                 |
| `antioch extension add NAME`       | Add an extension with uv, then run setup (`list` and `remove` too).    |
| `antioch secret create`            | Create an organization secret (`list` and `delete` also exist).        |

## Interactive development

| Command                                      | Description                                               |
| -------------------------------------------- | --------------------------------------------------------- |
| `antioch session new`                        | Build changed images if needed and start a new session.   |
| `antioch session list`                       | List active sessions in the current project.              |
| `antioch session status SESSION_ID`          | Show session state, service health, and idle timer.       |
| `antioch service exec -- python src/main.py` | Sync local files and execute a command on the session.    |
| `antioch service shell`                      | Open an interactive shell inside a service container.     |
| `antioch service cp SRC DST`                 | Copy files between your machine and a service container.  |
| `antioch service ports`                      | List named service ports or forward them (`--serve`).     |
| `antioch service logs`                       | Stream or print service container logs.                   |
| `antioch service restart`                    | Restart service processes after syncing code edits.       |
| `antioch jupyter lab`                        | Start and forward JupyterLab on the session.              |
| `antioch jupyter cell "CODE"`                | Execute a single Python snippet in the persistent kernel. |
| `antioch session release SESSION_ID`         | Release the session and stop usage billing.               |

Pass `--profile NAME` to `session new` to enable optional service profiles, `--idle SERVICE` to keep a container up without running its default command, or `--env KEY=VALUE` to set environment variables. On `service exec`, place `antioch` flags before `--`; everything after `--` executes inside the container. Pass `--stream` to send live video to Mission Control.

## Scenarios and suites

```bash
antioch scenario collect cube_bounce --all-cases
antioch scenario run cube_bounce --all-cases --parallel 2 --no-stream
antioch scenario show SCENARIO_RUN_ID --json
antioch scenario download SCENARIO_RUN_ID --artifact telemetry --output outputs/telemetry.rrd
antioch suite collect sweep
antioch suite run sweep --parallel 2 --detach
antioch suite show SUITE_RUN_ID --follow
antioch suite cancel SUITE_RUN_ID
```

Filter scenarios by name, `--cases`, `--all-cases`, `--tags`, `--paths`, and `--set KEY=VALUE`. Suites resolve the selectors configured in `antioch.yaml`. `run` packages your current local files, while `rerun RUN_ID` replays a finished run using its saved source snapshot and image digest.

| Option                     | Description                                                       |
| -------------------------- | ----------------------------------------------------------------- |
| `--parallel N`             | Maximum concurrent runs on managed sessions (default: `2`).       |
| `--session ID`             | Execute runs sequentially on a specific existing session.         |
| `--detach`                 | Exit immediately after submission instead of waiting for results. |
| `--timeout DURATION`       | Per-scenario execution timeout, including simulator startup.      |
| `--queue-timeout DURATION` | Maximum time a run waits for an available session.                |
| `--json`                   | Emit machine-readable JSON on `stdout`.                           |
| `--verbose`                | Stream per-run stdout/stderr logs while waiting.                  |

## Assets

| Command                               | Description                                     |
| ------------------------------------- | ----------------------------------------------- |
| `antioch asset list`                  | List organization and shared catalog assets.    |
| `antioch asset push PATH --version V` | Upload and publish an immutable asset version.  |
| `antioch asset pull ASSET`            | Download an asset version locally.              |
| `antioch asset verify ASSET`          | Verify stored checksum integrity for an asset.  |
| `antioch asset delete ASSET`          | Delete a specific asset version or whole asset. |

## Output and interruption

By default, `scenario run` and `suite run` block until completion and print summary verdicts. Pressing `Ctrl-C` while waiting detaches your terminal without cancelling cloud execution; run `cancel` explicitly to stop queued or running cases. Pressing `Ctrl-C` during `service exec` stops the remote command while leaving the session active.

With `--json`, structured JSON writes to `stdout` and progress messages write to `stderr`. Read IDs and error fields from the JSON payload rather than parsing text logs. If a submission response is lost over the network, check `scenario list` or `suite list` before submitting again.
## [/docs/reference/configuration](/docs/reference/configuration.md) — Project configuration

`antioch.yaml` configures your project, container services, source sync rules, and scenario suites. For step-by-step setup and examples, read [Configure your project](/docs/running/understand-antioch-yaml.md).

Antioch validates `antioch.yaml` strictly and rejects unknown keys so typos fail immediately.

## Project fields

| Field             | Description                                                         |
| ----------------- | ------------------------------------------------------------------- |
| `schema_version`  | Manifest schema version; current projects use `6`.                  |
| `id`              | Unique project identifier generated by `antioch init`. Keep fixed.  |
| `name`            | Human-readable project display name.                                |
| `organization_id` | Optional. Refuses commands signed in to any other organization.     |
| `region`          | Optional. Restricts placement to one region (`us-central` or `uk`). |
| `scenario_paths`  | Python files or directories scanned for `@antioch.scenario`.        |
| `services`        | Named container definitions. At least one service is required.      |
| `suites`          | Named scenario and case selection rules.                            |

## Service fields

| Field | Description |
| --- | --- |
| `image` or `build` | Exactly one required: a prebuilt image reference or Docker build spec. |
| `command`, `environment`, `working_dir` | Container startup command, environment variables, and working directory. |
| `secrets` | Organization secrets injected as environment variables at startup. |
| `resources` | GPU model plus optional CPU and memory requests. |
| `sync` | Local directory or file mappings synced into `/workspace/project`. |
| `depends_on` | Startup ordering (`service_started` or `service_healthy`). |
| `healthcheck` | Readiness probe command and intervals. |
| `profiles` | Optional profile names enabling this service on demand. |
| `restart` | Process restart policy (`never`, `on-failure`, or `always`). |
| `ports` | Named container ports available for local port forwarding. |
| `viewer` | Live stream protocol configuration for Mission Control. |
| `entrypoint`, `user`, `labels`, `stop_grace_period`, `shm_size`, `ipc`, `cap_add`, `devices`, `tmpfs` | Standard Docker Compose container fields (`cap_add` and `devices` allowlisted). |

Antioch detects the simulator service from its base image rather than the service name `sim`. Services without `sync` mappings run files baked into their container image, and all services in a session share the same compute and network.

## Source mappings

```yaml
sync:
  - source: src
    target: /workspace/project/src
    exclude: ["*.tmp", "cache/**"]
```

`source` is relative to the directory containing `antioch.yaml`, and `target` is an absolute path at or under `/workspace/project`. Target paths within a single service cannot overlap. Sync skips entries matched by `exclude` and `.gitignore`; `.dockerignore` applies only to container image builds.

## Suite selection

```yaml
suites:
  sweep:
    description: Compare all bounce cases
    select:
      - scenarios: [cube_bounce]
        all_cases: true
```

Each entry in `select` can match scenario names, tags, case IDs, `all_cases`, and parameter overrides. A run must satisfy all filters within an entry, and multiple entries combine as a deduplicated union. Preview resolved cases with `uv run antioch suite collect NAME`.
## [/docs/reference/versions](/docs/reference/versions.md) — Versions and compatibility

An Antioch project coordinates three versioned components: your local `antioch-sim` SDK, the container runtime image, and the simulation engine. `antioch version` also reports the global agent plugin, if an SDK before 0.6 installed one on your computer.

## Inspect the environment

```bash
uv run antioch version --json
```

| Component            | Scope                                                          |
| -------------------- | -------------------------------------------------------------- |
| Local `antioch-sim`  | CLI commands, `antioch.Client`, and local scenario discovery.  |
| Remote runtime image | Container execution, simulator bootstrap, and telemetry I/O.   |
| Engine               | Native simulator APIs, physics solver, and rendering behavior. |
| Agent plugin         | The global plugin from an earlier setup, if still there.       |

Commit `uv.lock` to version control. Every session and scenario run pins the exact container image digests it started with, so upgrading your local SDK never modifies an already-running session.

## Starter pins

Downloadable starter projects pin `antioch-sim` to `0.6.21` in `pyproject.toml`. Their `Dockerfile` names the engine image without a tag, so the image follows the installed SDK version.

Starters downloaded before December 4, 2026 pin `0.5.338` and tag the engine image `0.5.338`. That runtime captured viewport frames automatically unless `capture=False` was passed. Newer runtimes capture frames only when you call `antioch.capture_viewport()`. Default live video behavior also changed across releases, so pass `--stream` or `--no-stream` explicitly.

## Upgrade the SDK

Lock the newest SDK, then run setup, which installs it through `uv run` and gives your coding agent the new version's skills:

```bash
uv lock --upgrade-package antioch-sim
uv run antioch setup
```

A project that pins an exact version, as older starter projects pin `==0.5.338`, moves the pin with `uv add`. Keep the extra your project uses, such as `isaac-sim`:

```bash
uv add "antioch-sim[isaac-sim]==0.6.21"
```

Check your `Dockerfile` next: untagged engine images follow your installed SDK version, whereas explicitly tagged images remain on that tag until you edit it.

After upgrading:

1. Start a new session so containers boot with the updated image.
2. If you use a coding agent, start a new agent session.
3. Run `antioch scenario collect` and execute a smoke suite.
4. Commit `pyproject.toml`, `uv.lock`, and any `Dockerfile` changes together.

From 0.6.0, setup writes your agent's files into the project instead of installing a global plugin. It signs you in, gives uv a credential for Antioch's package index, declares that index in `pyproject.toml`, copies the SDK's skills into the project, and adds the SDK's MCP servers to your agent's project settings. Only after that, remove the global plugin an earlier setup installed, using the command setup prints.

`scenario rerun` and `suite rerun` replay completed runs with their original source snapshot and image digest. If an older runtime version is retired, Antioch rejects new session allocations for it before starting compute while keeping its historical run records readable. See the [Antioch 0.5 release notes](/docs/release-notes/antioch-0-5.md) for migration steps.

## Go back to an SDK before 0.6.0

To go back to an SDK older than 0.6.0, first undo what setup added for your agent:

1. Delete the entries named `antioch-research` and `antioch-jupyter` from `.mcp.json` and `.codex/config.toml`. The plugin that the older SDK installs serves the same tools.
2. Delete the skill folders listed in `.claude/skills/.antioch-skills.json` and `.agents/skills/.antioch-skills.json`, then delete those two files. Those skills describe the newer SDK.
3. Install the older SDK and run `uv run antioch setup` again, which installs that SDK's plugin.

The `[[tool.uv.index]]` block named `antioch` in `pyproject.toml` can stay, since uv takes every package the index does not serve from PyPI. uv keeps the token setup gave it until you run `uv auth logout` with the index's address.
## [/docs/release-notes/antioch-0-6](/docs/release-notes/antioch-0-6.md) — Antioch 0.6

Antioch 0.6 sets your coding agent up inside your project and adds extensions: packages that bring their own commands, agent tools and skills. To check your installed versions, read [Versions and compatibility](/docs/reference/versions.md).

## Setup writes into your project

`uv run antioch setup` no longer installs a global agent plugin. It signs you in, gives uv a credential for Antioch's package index, declares that index in `pyproject.toml`, copies the skills of every installed Antioch package into the folder your agent reads, and adds each package's MCP server to the project's `.mcp.json` for Claude Code or `.codex/config.toml` for Codex. The SDK's two servers keep the names the plugin gave them, `antioch-research` and `antioch-jupyter`, and their tools keep theirs. In a uv project every server starts with `uv run`, so you never activate the environment.

## Extensions

An extension is one more package from Antioch's package index. Run setup once in your project, then add an extension with one command and start a new agent session:

```bash
uv run antioch setup
uv run antioch extension add thermal
```

`extension add` is shorthand for `uv add antioch-thermal` followed by setup, so its commands work at once and its tools and skills reach your agent in the next session. A name can carry a version and extras, as `thermal==1.2.0`. Upgrade an extension as any package, with `uv lock --upgrade-package antioch-thermal` and then `uv run antioch setup`. `uv run antioch extension remove thermal` takes one out with its server and skills, and `uv run antioch extension list` shows what your account can add. [Extensions](/docs/extensions/overview.md) describes each one.

## Projects remember their deployment

`uv run antioch setup --env staging` moves a project to Antioch's staging deployment: setup signs you in there, puts staging's package index in `pyproject.toml` and locks Antioch's packages from it, and every later command in the project uses staging. `--env prod` moves it back. `ANTIOCH_ENV` still works and wins when set.

## Isaac Sim, Isaac Lab, and Jupyter packages

Isaac Sim, Isaac Lab, and Jupyter each have a package of their own, `antioch-isaac-sim`, `antioch-isaac-lab`, and `antioch-jupyter`, which takes the place of the SDK's built-in support while it is installed. Code you already have works as before without them; adding the Isaac Sim or Isaac Lab package moves a workflow's Isaac images to NVIDIA's, which differ as listed below.

With `antioch-isaac-sim`, added with `uv run antioch extension add isaac-sim`, new code starts Isaac Sim with `start_isaac_sim(IsaacSimConfig(...))` from `antioch.extensions.isaac_sim`. Pass `kit_cache="/cache"` to keep Isaac Sim's Kit cache in a folder such as a volume's: it loads before Isaac Sim starts and saves when your code ends cleanly. `@antioch.scenario` keeps its `config` and `kit_cache` options as they were. In a workflow, `Image.isaac_sim()` and `Image.isaac_lab()` become NVIDIA's own images with your project's engine package at the version you have; without the package they stay Antioch's engine images. NVIDIA's images differ from those:

- `rclpy` imports, and `ros2` runs, only inside Kit.
- `torch` imports only once Kit has started.
- Isaac Lab is 3.0.0 on Isaac Sim 6.2.0, with renamed task IDs and modules. `moviepy`, which Lab's `--video` needs, is not installed, and `numba` does not import.
- `git`, `git-lfs`, `rsync` and `uv` are not installed.

With `antioch-jupyter`, a workflow task serves JupyterLab with `antioch.serve_jupyter()` or `antioch jupyter serve`, and `uv run antioch jupyter lab --task RUN/TASK` opens it in your browser.

## Sessions in Workflows Alpha

`antioch.Session(sim=...)` starts functions and containers as one workflow run whose tasks stay up while you work in them. It ends once no one has used any of its tasks for 15 minutes, and the console marks its run with a **Session** badge. Sessions from `antioch session new` work as before.

## Upgrade to Antioch 0.6

Upgrade with these commands, which keep your project's engine extra:

```bash
uv lock --upgrade-package antioch-sim
uv run antioch setup
```

A project that pins an exact version, as starter projects pin `==0.5.338`, leaves that pin once with:

```bash
uv add antioch-sim==0.6.0
```

[Upgrade the SDK](/docs/reference/versions.md#upgrade-the-sdk) has the full steps. Existing sessions and saved runs keep their original revisions, and session engine images are unchanged.

### What you may notice

- **The old plugin.** Until you run setup, the plugin an earlier setup installed works as before. After setup, remove it with the command setup prints: kept beside the project's servers, it gives your agent every tool and skill twice, and its skills describe the old setup.
- **Tool permissions.** Claude Code names a project's server without the plugin's prefix, so `mcp__plugin_antioch_antioch-research__research_search` becomes `mcp__antioch-research__research_search`. Update any saved permission rule that names the old ids.
- **`antioch auth registry`** runs in a project with no `antioch.yaml` instead of refusing.
- **`antioch.engine()`** returns `base` outside an engine image instead of raising, so plain Python workflows run anywhere.
- **Dependencies.** The SDK allows Rerun up to 0.43, newer `rich`, `click` and `cryptography`, and every Python from 3.12 on.
- **Workflow images.** A task with no image still runs `antioch-engine/base` at your SDK's version. Once your project has an extension, it runs Python's official 3.12 image with your SDK and extensions and nothing else, so it has no `git`, `git-lfs`, `curl`, `rsync` or `uv`; add what a task needs to an image you name with `.apt_install()` and `.pip_install()`.
## [/docs/release-notes/antioch-0-5](/docs/release-notes/antioch-0-5.md) — Antioch 0.5

Antioch 0.5 unifies session management, syncs local source edits automatically before commands, and streamlines scenario and suite execution. To inspect your installed versions, see [Versions and compatibility](/docs/reference/versions.md).

## One pool of sessions

The CLI and web console now list your interactive sessions alongside managed sessions started by Antioch for scenario and suite runs. Session commands accept `--session ID`, and inspection commands also accept `--run RUN_ID` to target the live session hosting an active run.

`antioch session new` always adds a new session rather than replacing an existing one. Scenario and suite runs allocate dedicated managed sessions unless you pass `--session` explicitly.

## Automatic source sync

Services declare `sync` directory mappings in `antioch.yaml`. Interactive commands sync modified files before starting and continue syncing while running. Scenario and suite runs capture a source snapshot at submission and unpack it when each run starts.

Running an interactive command on a session while a scenario executes on that same session can overwrite synced files mid-run. Omit `--session` when runs require isolated inputs.

## Scenario and suite selection

`collect` previews matched scenarios, tags, cases, and resolved parameters locally without starting compute. `antioch scenario run NAME` executes the default parameters once, and `--all-cases` expands every defined case. Up to two scenarios run concurrently by default; adjust concurrency with `--parallel` or exit immediately after submission with `--detach`.

## Console

Scenario run pages show stdout/stderr logs, check verdicts, downloadable artifacts, and live or recorded Rerun telemetry. Suite history supports named runs (`--run-name`) and side-by-side outcome and metric comparisons, and the Assets catalog supports immutable versioned uploads and previews.

## Upgrade to Antioch 0.5

Follow [Upgrade the SDK](/docs/reference/versions.md#upgrade-the-sdk) to update `antioch-sim`, start new sessions to pick up updated runtime images, and run `uv run antioch setup` to update your coding agent plugin. Running sessions and saved runs keep their original versions. Pass `--stream` or `--no-stream` explicitly rather than relying on pre-0.5 defaults.

### Removed commands and options

| Pre-0.5                         | Antioch 0.5                                                |
| ------------------------------- | ---------------------------------------------------------- |
| `antioch run FILE`              | `antioch service exec -- python FILE`                      |
| `session use`                   | Pass `--session ID` on each command.                       |
| `service sync`, `service watch` | Commands sync local files automatically.                   |
| `--background`                  | Run scenarios or suites without `--session`.               |
| `project …`                     | Console project pages, `antioch init`, or `auth registry`. |
| `plugin`                        | `antioch setup`                                            |

Singular selection flags (`--case`, `--tag`, `--path`) remain supported as aliases for their plural forms, and `--no-follow` remains an alias for `--detach`. Replace `schema_version: 5` watch rules with `schema_version: 6` `sync` mappings.
