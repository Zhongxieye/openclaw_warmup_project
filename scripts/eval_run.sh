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
OPENCLAW_HOME_ROOT="${OPENCLAW_HOME:-${PROJECT_ROOT%/*}/openclaw-workspace}"
TARGET_WORKSPACE="${OPENCLAW_TARGET_WORKSPACE:-${OPENCLAW_HOME_ROOT}/workspaces/target-a}"

ARGS=(
  --sample "${SAMPLE}"
  --run-dir "${RUN_DIR}"
)

if [[ -d "${TARGET_WORKSPACE}" ]]; then
  ARGS+=(--target-workspace "${TARGET_WORKSPACE}")
fi

PYTHONPATH="${PROJECT_ROOT}/src:${PYTHONPATH:-}" \
python3 -m openclaw_warmup.cli eval "${ARGS[@]}"
