# OpenClaw Warmup Project

This project provides a practical warmup pipeline for OpenClaw-like agents.

Goal:
- compile structured warmup samples into workloads/contracts,
- run dialogue warmup in offline or online mode,
- extract/update knowledge artifacts,
- evaluate results with reproducible checks and reports.

## Project layout

See `PROJECT_DIRECTORY_LAYOUT.md`.

## Quickstart

```bash
cd /mnt/petrelfs/zhangxinyu/openclaw-runtime/openclaw_warmup_project
python3 -m pip install -e .[dev]

# prepare workload/contracts from sample and sync to OpenClaw workspaces
ocwarmup prepare \
  --sample inputs/openclaw_research_workflow_sample.json \
  --run-dir runs/demo \
  --workspace-root ../openclaw-workspace/workspaces

# run offline dialogue orchestration using the already-synced workload
ocwarmup run \
  --run-dir runs/demo \
  --mode offline \
  --workspace-root ../openclaw-workspace/workspaces \
  --skip-compile

# evaluate generated artifacts + transcript heuristics
ocwarmup eval \
  --sample inputs/openclaw_research_workflow_sample.json \
  --run-dir runs/demo \
  --target-workspace ../openclaw-workspace/workspaces/target-a

# optional: reset/delete dialogue-generated learning artifacts and task outputs
ocwarmup cleanup-artifacts \
  --sample inputs/openclaw_research_workflow_sample.json \
  --target-workspace ../openclaw-workspace/workspaces/target-a \
  --dry-run
```

## Notes

- Offline mode does not call a live OpenClaw gateway.
- Online mode is scaffolded through `runtime/openclaw_client.py`.
- Workspace bootstrap templates are under `templates/`.

## Run Online On Server

If `sglang` + `openclaw gateway` are running on the same server, run warmup directly there:

```bash
cd /mnt/petrelfs/zhangxinyu/openclaw-runtime/openclaw_warmup_project

# optional: export when gateway requires token auth
export OPENCLAW_BASE_URL="http://127.0.0.1:18789"
export OPENCLAW_HEALTH_PATH="/healthz"
export OPENCLAW_GATEWAY_TOKEN="YOUR_GATEWAY_TOKEN"

# OpenClaw 2026.4.x gateway is WebSocket-first. This transport calls
# `openclaw agent` so OpenClaw owns the WebSocket protocol details.
export OPENCLAW_TRANSPORT="websocket"
export OPENCLAW_BIN="openclaw"
export OPENCLAW_HOME="/mnt/petrelfs/zhangxinyu/openclaw-runtime/openclaw-workspace"
export OPENCLAW_CONFIG_PATH="/mnt/petrelfs/zhangxinyu/openclaw-runtime/openclaw-workspace/openclaw.json"
export OPENCLAW_WORKSPACE_ROOT="/mnt/petrelfs/zhangxinyu/openclaw-runtime/openclaw-workspace/workspaces"
# Use sample for deterministic warmup prompts, or agent to have user-sim
# generate the target-facing prompt through OpenClaw.
export OPENCLAW_USER_SIM_MODE="sample"

# One command: prepare workload, run online dialogue, eval, and print workload source.
./scripts/run_online_server.sh

# Optional explicit sample/run-dir:
./scripts/run_online_server.sh \
  inputs/openclaw_research_workflow_sample.json \
  runs/server-online

# no rg? use grep:
grep -n '"ok": false' runs/server-online/transcript.jsonl

# Optional cleanup. Run dry-run first; omit OPENCLAW_CLEANUP_DRY_RUN to apply.
OPENCLAW_CLEANUP_DRY_RUN=1 ./scripts/cleanup_dialogue_artifacts.sh \
  inputs/openclaw_research_workflow_sample.json
```

Environment variables are also honored by `ocwarmup run`:
- `OPENCLAW_BASE_URL`
- `OPENCLAW_GATEWAY_TOKEN`
- `OPENCLAW_TRANSPORT` (`http` or `websocket`)
- `OPENCLAW_SEND_PATH`
- `OPENCLAW_HEALTH_PATH`
- `OPENCLAW_TIMEOUT_SEC`
- `OPENCLAW_BIN`
- `OPENCLAW_HOME`
- `OPENCLAW_CONFIG_PATH`
- `OPENCLAW_USER_SIM_MODE` (`sample` or `agent`)
- `OPENCLAW_TARGET_WORKSPACE`
- `OPENCLAW_RUN_DIR`
- `OPENCLAW_PREPARE_RUN_DIR`
- `OPENCLAW_REUSE_SESSIONS` (default unset; online runs create fresh OpenClaw sessions)
- `OPENCLAW_COMPILE_BEFORE_RUN` (default `0` for scripts/run_dialogue.sh)
- `OPENCLAW_SYNC_WORKLOAD_BEFORE_RUN` (default `0` for scripts/run_dialogue.sh)

Online mode defaults to HTTP for backward compatibility. Use
`OPENCLAW_TRANSPORT=websocket` with OpenClaw WebSocket Gateway builds.

`bootstrap_agents_workspace.sh` is non-destructive by default. Set
`RESET_WORKSPACE=1` only when you intentionally want template sync to delete
existing workspace artifacts.
