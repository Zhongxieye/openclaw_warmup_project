#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OPENCLAW_HOME_ROOT="${OPENCLAW_HOME:-${PROJECT_ROOT%/*}/openclaw-workspace}"
WORKSPACE_ROOT="${WORKSPACE_ROOT:-${OPENCLAW_HOME_ROOT}/workspaces}"
RESET_WORKSPACE="${RESET_WORKSPACE:-0}"

mkdir -p "${WORKSPACE_ROOT}/user-sim" "${WORKSPACE_ROOT}/target-a"

RSYNC_ARGS=(-a)
if [[ "${RESET_WORKSPACE}" == "1" || "${RESET_WORKSPACE}" == "true" ]]; then
  RSYNC_ARGS+=(--delete)
fi

rsync "${RSYNC_ARGS[@]}" "${PROJECT_ROOT}/templates/workspace-user-sim/" "${WORKSPACE_ROOT}/user-sim/"
rsync "${RSYNC_ARGS[@]}" "${PROJECT_ROOT}/templates/workspace-target-a/" "${WORKSPACE_ROOT}/target-a/"

echo "bootstrapped templates into ${WORKSPACE_ROOT}"
if [[ "${RESET_WORKSPACE}" == "1" || "${RESET_WORKSPACE}" == "true" ]]; then
  echo "reset mode enabled: template sync used --delete"
fi
