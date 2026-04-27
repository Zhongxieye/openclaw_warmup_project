# Evaluation Spec

Current automated checks:
- transcript existence,
- prepared contract existence from `runs/<run>/compiled/` or `$OPENCLAW_WORKSPACE_ROOT/user-sim/contracts/`,
- prepared task package existence from `runs/<run>/compiled/` or `$OPENCLAW_WORKSPACE_ROOT/user-sim/contracts/`,
- contract count sanity,
- warmup task package count sanity,
- target workload does not leak held-out task ids,
- warmup completion metrics from transcript,
- OpenClaw session trajectory checks for user-sim and target-a,
- per-task checker results for tasks that generated `workload/tasks/<task_id>/check.py`,
- learning artifact `should_cover` coverage for durable artifacts.

Per-task hard outputs:
- Only files declared in a warmup task's `expected_outputs` are hard evaluation outputs.
- Hard outputs must be written under `workload/tasks/<task_id>/outputs/`.
- During prepare/compilation, tasks with `expected_outputs` or a custom `checker` generate `workload/tasks/<task_id>/check.py` and sync it to the target workspace.
- During runtime, the checker runs immediately after the target response for that task and writes `artifacts/task_checks/<task_id>.json`.
- Final `eval` reads these recorded checker results; it does not run all task checkers again after the full dialogue.

Learning artifacts:
- `MEMORY.md`, `memory/`, `skills/`, `policies/`, `state/`, and `notes/` are warmup learning artifacts.
- They are checked against each task's `learning_artifacts[].should_cover` terms when those specs exist.
- If artifact coverage is missing and no user-sim correction round occurred, evaluation reports that as a trajectory issue.
- A future benchmark can still add explicit task-local outputs or custom checkers when a specific file transformation must be graded.

Session trajectory:
- user-sim must read its private `workload/tasks/<task_id>.md` on the first turn for each warmup task.
- target-a must read the target-visible `workload/tasks/<task_id>.md` on the first turn for each warmup task.
- target-a writes must use `write` with `mode: "append"`.
- user-sim completion is detected by the exact `__OCWARMUP_TASK_COMPLETE__` marker.
- correction rounds are tracked from user-sim turns after the first target attempt.
