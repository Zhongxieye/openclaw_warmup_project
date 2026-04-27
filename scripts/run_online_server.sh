#!/usr/bin/env bash
set -euo pipefail

SCRIPT_PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ -n "${OPENCLAW_WARMUP_PROJECT_ROOT:-}" ]]; then
  PROJECT_ROOT="${OPENCLAW_WARMUP_PROJECT_ROOT}"
elif [[ -f "${PWD}/pyproject.toml" ]] && [[ -d "${PWD}/src/openclaw_warmup" ]]; then
  PROJECT_ROOT="${PWD}"
else
  PROJECT_ROOT="${SCRIPT_PROJECT_ROOT}"
fi

cd "${PROJECT_ROOT}"

RUN_STAMP="$(date +%Y%m%d-%H%M%S)"
SAMPLE="${1:-inputs/openclaw_research_workflow_sample.json}"
RUN_DIR="${2:-${OPENCLAW_RUN_DIR:-runs/server-ws-${RUN_STAMP}}}"
PREPARE_RUN="${OPENCLAW_PREPARE_RUN_DIR:-runs/server-prepare-${RUN_STAMP}}"
OPENCLAW_HOME_ROOT="${OPENCLAW_HOME:-${PROJECT_ROOT%/*}/openclaw-workspace}"

export OPENCLAW_WARMUP_PROJECT_ROOT="${PROJECT_ROOT}"
export OPENCLAW_WORKSPACE_ROOT="${OPENCLAW_WORKSPACE_ROOT:-${OPENCLAW_HOME_ROOT}/workspaces}"
export OPENCLAW_TARGET_WORKSPACE="${OPENCLAW_TARGET_WORKSPACE:-${OPENCLAW_WORKSPACE_ROOT}/target-a}"
export OPENCLAW_CONFIG_PATH="${OPENCLAW_CONFIG_PATH:-${OPENCLAW_HOME_ROOT}/openclaw.json}"

export OPENCLAW_TRANSPORT="${OPENCLAW_TRANSPORT:-websocket}"
export OPENCLAW_USER_SIM_MODE="${OPENCLAW_USER_SIM_MODE:-sample}"
export OPENCLAW_BIN="${OPENCLAW_BIN:-openclaw}"
export OPENCLAW_HEALTH_PATH="${OPENCLAW_HEALTH_PATH:-/healthz}"
export OPENCLAW_TIMEOUT_SEC="${OPENCLAW_TIMEOUT_SEC:-120}"

# Keep compile/sync as an explicit prepare step. Dialogue should only read the
# workload already synced into the OpenClaw workspace root.
export OPENCLAW_COMPILE_BEFORE_RUN="${OPENCLAW_COMPILE_BEFORE_RUN:-0}"
export OPENCLAW_SYNC_WORKLOAD_BEFORE_RUN="${OPENCLAW_SYNC_WORKLOAD_BEFORE_RUN:-0}"

echo "project root: ${PROJECT_ROOT}"
echo "openclaw home: ${OPENCLAW_HOME_ROOT}"
echo "workspace root: ${OPENCLAW_WORKSPACE_ROOT}"
echo "sample: ${SAMPLE}"
echo "prepare run: ${PREPARE_RUN}"
echo "dialogue run: ${RUN_DIR}"
echo "transport: ${OPENCLAW_TRANSPORT}"
echo "user-sim mode: ${OPENCLAW_USER_SIM_MODE}"

"${PROJECT_ROOT}/scripts/prepare_workload.sh" "${SAMPLE}" "${PREPARE_RUN}"

MODE=online "${PROJECT_ROOT}/scripts/run_dialogue.sh" "${SAMPLE}" "${RUN_DIR}"

"${PROJECT_ROOT}/scripts/eval_run.sh" "${SAMPLE}" "${RUN_DIR}"

echo "workload source:"
cat "${RUN_DIR}/artifacts/workload_source.json"
echo
