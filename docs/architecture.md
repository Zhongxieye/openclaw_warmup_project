# Architecture

Pipeline:
1. `prepare` loads sample JSON, compiles per-task workload packages, and syncs them into the OpenClaw workspace root referenced by `OPENCLAW_HOME` / `OPENCLAW_WORKSPACE_ROOT`.
2. compiler separates user-sim private oracle context from target-visible task context.
3. compiler generates task-local checkers when a task declares hard outputs.
4. dialogue runtime uses the already-synced workspace workload and does not compile by default.
5. runtime orchestrates warmup turns and runs each task checker immediately after that task when present.
6. evaluation checks task packages, recorded per-task checker results, and reports.
7. cleanup can explicitly reset/delete dialogue-generated learning artifacts and task outputs.

Design principles:
- artifact-first outputs,
- no held-out task leakage to target workload,
- task-local environment bundles,
- compile/sync is decoupled from dialogue execution,
- offline reproducibility,
- easy transition to online OpenClaw transport.

Task environment layout:
- `workload/tasks/<task_id>.md` is the instruction entry point.
- Task-local files live under `workload/tasks/<task_id>/environment/files/`.
- Task-local links, tools, services, endpoints, and package hints are summarized in `workload/tasks/<task_id>/environment/manifest.json`.
- A sample task can define `environment.files` using inline `content`, structured `content_json`, or `source_path` for binary fixtures such as PDFs.

Task output layout:
- Hard output files live under `workload/tasks/<task_id>/outputs/`.
- Tasks without hard outputs do not need a checker.
- Tasks with `expected_outputs` get a generated `workload/tasks/<task_id>/check.py` unless they provide a custom checker.
- Durable learning files such as `MEMORY.md`, `skills/`, `policies/`, `state/`, and `notes/` are not treated as hard task outputs by default.

See `docs/sample_format.md` for the sample JSON authoring rules.
