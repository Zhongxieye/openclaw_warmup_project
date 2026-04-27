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
SAMPLE="${1:-${PROJECT_ROOT}/inputs/openclaw_research_workflow_sample.json}"
RUN_DIR="${2:-${PROJECT_ROOT}/runs/dev}"
MODE="${MODE:-online}"
BASE_URL="${OPENCLAW_BASE_URL:-http://127.0.0.1:18789}"
SEND_PATH="${OPENCLAW_SEND_PATH:-/v1/chat/completions}"
HEALTH_PATH="${OPENCLAW_HEALTH_PATH:-/healthz}"
TIMEOUT_SEC="${OPENCLAW_TIMEOUT_SEC:-60}"
TRANSPORT="${OPENCLAW_TRANSPORT:-http}"
OPENCLAW_BIN="${OPENCLAW_BIN:-openclaw}"
USER_SIM_MODE="${OPENCLAW_USER_SIM_MODE:-sample}"
OPENCLAW_HOME_ROOT="${OPENCLAW_HOME:-${PROJECT_ROOT%/*}/openclaw-workspace}"
OPENCLAW_CONFIG_PATH="${OPENCLAW_CONFIG_PATH:-${OPENCLAW_HOME_ROOT}/openclaw.json}"
WORKSPACE_ROOT="${OPENCLAW_WORKSPACE_ROOT:-${OPENCLAW_HOME_ROOT}/workspaces}"
COMPILE_BEFORE_RUN="${OPENCLAW_COMPILE_BEFORE_RUN:-0}"
SYNC_WORKLOAD="${OPENCLAW_SYNC_WORKLOAD_BEFORE_RUN:-0}"
export OPENCLAW_CONFIG_PATH

# Auto-load gateway token from openclaw.json if caller did not export one.
# Use python3 instead of jq: the dialogue runner already requires python3, and
# many server images do not install jq.
if [[ -z "${OPENCLAW_GATEWAY_TOKEN:-}" ]] && [[ -f "${OPENCLAW_CONFIG_PATH}" ]]; then
  TOKEN_FROM_CONFIG="$(
    python3 - "${OPENCLAW_CONFIG_PATH}" <<'PY'
import json
import sys

try:
    with open(sys.argv[1], encoding="utf-8") as f:
        config = json.load(f)
    token = config.get("gateway", {}).get("auth", {}).get("token")
    if isinstance(token, str):
        print(token)
except Exception:
    pass
PY
  )"
  if [[ -n "${TOKEN_FROM_CONFIG}" ]] && [[ "${TOKEN_FROM_CONFIG}" != "null" ]]; then
    OPENCLAW_GATEWAY_TOKEN="${TOKEN_FROM_CONFIG}"
    export OPENCLAW_GATEWAY_TOKEN
  fi
fi

ARGS=(
  --sample "${SAMPLE}"
  --run-dir "${RUN_DIR}"
  --mode "${MODE}"
  --base-url "${BASE_URL}"
  --send-path "${SEND_PATH}"
  --health-path "${HEALTH_PATH}"
  --timeout "${TIMEOUT_SEC}"
  --transport "${TRANSPORT}"
  --openclaw-bin "${OPENCLAW_BIN}"
  --user-sim-mode "${USER_SIM_MODE}"
  --workspace-root "${WORKSPACE_ROOT}"
)

case "${COMPILE_BEFORE_RUN,,}" in
  1|true|yes) ;;
  *) ARGS+=(--skip-compile) ;;
esac

case "${SYNC_WORKLOAD,,}" in
  1|true|yes) ARGS+=(--sync-workload) ;;
esac

if [[ -n "${OPENCLAW_GATEWAY_TOKEN:-}" ]]; then
  ARGS+=(--gateway-token "${OPENCLAW_GATEWAY_TOKEN}")
fi

PYTHONPATH="${PROJECT_ROOT}/src:${PYTHONPATH:-}" \
python3 -m openclaw_warmup.cli run "${ARGS[@]}"
