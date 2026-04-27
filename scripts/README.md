# Scripts

This directory contains shell entrypoints for the OpenClaw warmup workflow.

Recommended server flow:

```bash
cd /mnt/petrelfs/zhangxinyu/openclaw-runtime/openclaw_warmup_project
./scripts/run_online_server.sh
```

The full workflow is:

```text
sample json
  -> prepare_workload.sh
  -> synced workload in openclaw-workspace/workspaces/{user-sim,target-a}
  -> run_dialogue.sh
  -> run artifacts under openclaw_warmup_project/runs/<run_id>
  -> eval_run.sh
```

## Common Environment Variables

- `OPENCLAW_WARMUP_PROJECT_ROOT`: project root. Defaults to the parent of this `scripts/` directory.
- `OPENCLAW_HOME`: OpenClaw runtime root. Defaults to `../openclaw-workspace`.
- `OPENCLAW_CONFIG_PATH`: OpenClaw config path. Defaults to `$OPENCLAW_HOME/openclaw.json`.
- `OPENCLAW_WORKSPACE_ROOT`: OpenClaw agent workspace root. Defaults to `$OPENCLAW_HOME/workspaces`.
- `OPENCLAW_TARGET_WORKSPACE`: target agent workspace. Defaults to `$OPENCLAW_WORKSPACE_ROOT/target-a`.
- `OPENCLAW_TRANSPORT`: `websocket` for current server OpenClaw gateway, or `http` for older HTTP gateway flow.
- `OPENCLAW_USER_SIM_MODE`: `sample` for deterministic user messages, or `agent` to call user-sim as a real OpenClaw agent.
- `OPENCLAW_TIMEOUT_SEC`: OpenClaw send timeout in seconds.
- `OPENCLAW_BIN`: OpenClaw executable name or path.
- `OPENCLAW_REUSE_SESSIONS`: set to `1` only when you intentionally want to append to OpenClaw's default agent sessions.

## `run_online_server.sh`

One-command server entrypoint. It runs prepare, online dialogue, eval, and prints the workload source used by dialogue.

```bash
cd /mnt/petrelfs/zhangxinyu/openclaw-runtime/openclaw_warmup_project
./scripts/run_online_server.sh
```

Optional explicit sample and run directory:

```bash
OPENCLAW_USER_SIM_MODE=agent ./scripts/run_online_server.sh \
  inputs/openclaw_research_workflow_sample.json \
  runs/server-online
```

Default behavior:

- writes a prepare snapshot under `runs/server-prepare-<timestamp>`;
- writes dialogue artifacts under `runs/server-ws-<timestamp>`;
- syncs prepared workload into `openclaw-workspace/workspaces/user-sim` and `target-a`;
- runs dialogue with `MODE=online`;
- uses `OPENCLAW_TRANSPORT=websocket`;
- uses `OPENCLAW_USER_SIM_MODE=sample`;
- does not compile or sync inside `run_dialogue.sh`.

Useful overrides:

```bash
OPENCLAW_USER_SIM_MODE=agent ./scripts/run_online_server.sh
OPENCLAW_RUN_DIR=runs/my-online-run ./scripts/run_online_server.sh
OPENCLAW_PREPARE_RUN_DIR=runs/my-prepare ./scripts/run_online_server.sh
```

## `prepare_workload.sh`

Compiles a sample JSON into workload/contracts and syncs them into both OpenClaw agent workspaces.

```bash
./scripts/prepare_workload.sh \
  inputs/openclaw_research_workflow_sample.json \
  runs/prepare-demo
```

It calls:

```bash
python3 -m openclaw_warmup.cli prepare
```

Outputs:

- `runs/<prepare_id>/compiled/`: compiled workload snapshot;
- `runs/<prepare_id>/artifacts/prepare_result.json`;
- `openclaw-workspace/workspaces/user-sim/contracts/task_contracts.json`;
- `openclaw-workspace/workspaces/user-sim/contracts/task_packages.json`;
- `openclaw-workspace/workspaces/user-sim/workload/`;
- `openclaw-workspace/workspaces/target-a/workload/`.

Overwrite policy:

- same-name workload files are overwritten;
- old unrelated files are not deleted.

Use this whenever `inputs/openclaw_research_workflow_sample.json` changes.

## `run_dialogue.sh`

Runs warmup dialogue orchestration.

```bash
MODE=offline ./scripts/run_dialogue.sh \
  inputs/openclaw_research_workflow_sample.json \
  runs/offline-debug
```

Online WebSocket mode:

```bash
MODE=online \
OPENCLAW_TRANSPORT=websocket \
OPENCLAW_TIMEOUT_SEC=120 \
./scripts/run_dialogue.sh \
  inputs/openclaw_research_workflow_sample.json \
  runs/server-ws
```

Default behavior:

- reads prepared workload from `openclaw-workspace/workspaces/user-sim/contracts/task_packages.json`;
- writes transcript and run artifacts to `runs/<run_id>/`;
- creates a fresh OpenClaw session key for target-a on every online run, then records the real UUID session id returned by OpenClaw;
- does not compile sample during dialogue unless `OPENCLAW_COMPILE_BEFORE_RUN=1`;
- does not sync workload during dialogue unless `OPENCLAW_SYNC_WORKLOAD_BEFORE_RUN=1`.

To intentionally reuse OpenClaw's existing default sessions:

```bash
OPENCLAW_REUSE_SESSIONS=1 ./scripts/run_dialogue.sh \
  inputs/openclaw_research_workflow_sample.json \
  runs/reuse-session-debug
```

Important outputs:

- `runs/<run_id>/transcript.jsonl`;
- `runs/<run_id>/artifacts/client_health.json`;
- `runs/<run_id>/artifacts/run_result.json`;
- `runs/<run_id>/artifacts/session_mapping.json`;
- `runs/<run_id>/artifacts/workload_source.json`;
- `runs/<run_id>/artifacts/task_checks/<task_id>.json`, only for tasks with `check.py`.

## `eval_run.sh`

Evaluates one dialogue run.

```bash
./scripts/eval_run.sh \
  inputs/openclaw_research_workflow_sample.json \
  runs/server-ws
```

It calls:

```bash
python3 -m openclaw_warmup.cli eval
```

Eval checks:

- transcript exists;
- session mapping exists;
- task contracts and task packages exist;
- target workload does not leak heldout tasks;
- all warmup tasks completed;
- per-task checker results exist and passed for tasks with hard outputs.

In the decoupled flow, eval can read reference workload from workspace if `runs/<run_id>/compiled/` is absent.

Outputs:

- `runs/<run_id>/reports/evaluation_report.json`;
- `runs/<run_id>/reports/evaluation_report.md`.

## `cleanup_dialogue_artifacts.sh`

Resets/deletes dialogue-generated artifacts in the target workspace.

Dry run first:

```bash
OPENCLAW_CLEANUP_DRY_RUN=1 ./scripts/cleanup_dialogue_artifacts.sh \
  inputs/openclaw_research_workflow_sample.json
```

Apply cleanup:

```bash
./scripts/cleanup_dialogue_artifacts.sh \
  inputs/openclaw_research_workflow_sample.json
```

What it may modify under `openclaw-workspace/workspaces/target-a`:

- resets initial files listed in `environment.workspace_files`, such as `MEMORY.md`;
- deletes generated learning artifacts declared by `learning_artifacts`, such as `notes/`, `skills/`, `policies/`, or `state/` files;
- clears `workload/tasks/<task_id>/outputs/`.

What it does not delete:

- `openclaw_warmup_project/runs/`;
- transcripts;
- run reports;
- prepared workload/contracts.

## `bootstrap_agents_workspace.sh`

Copies baseline templates into `openclaw-workspace/workspaces/user-sim` and `target-a`.

```bash
./scripts/bootstrap_agents_workspace.sh
```

Default behavior is non-destructive:

- copies template files;
- overwrites same-name files from templates;
- does not delete unrelated workspace files.

Destructive reset mode:

```bash
RESET_WORKSPACE=1 ./scripts/bootstrap_agents_workspace.sh
```

Use reset mode only when you intentionally want template sync to delete files that are not in the templates.
