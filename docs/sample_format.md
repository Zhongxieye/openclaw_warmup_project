# Warmup Sample Format

This project treats a sample JSON as the source of truth for warmup dialogue generation.

## Required Top-Level Fields

- `metadata`: sample id, scenario id, split, timezone, and authoring notes.
- `target_scenario`: what the target agent should learn to support.
- `user_profile`: stable user identity, preferences, work habits, and safety boundaries.
- `environment`: shared synthetic environment, including workspace files, paper libraries, inbox/calendar data, repo snapshots, and globally available tools.
- `tasks.warmup_tasks`: task-by-task dialogue curriculum used before held-out evaluation.
- `tasks.heldout_test_tasks`: private held-out tasks; these must not be compiled into target-visible workload.
- `evaluation`: benchmark-level scoring intent and failure modes.

`expected_warmup_artifacts` is legacy. New samples should prefer per-task `learning_artifacts`.

## Warmup Task Fields

Each warmup task should include:

- `task_id`: stable task id.
- `max_turns`: maximum user-sim/target correction turns.
- `simulated_user_message`: private seed/user intent. In `OPENCLAW_USER_SIM_MODE=agent`, user-sim should not copy it verbatim on the first turn; it should send a target-facing message that points target-a to the task entry path without revealing most private task details. In sample mode, this remains the direct fallback user message.
- `environment_refs`: references into top-level environment that should be visible to target or private to user-sim.
- `environment`: task-local files, links, tools, services, endpoints, packages, or env vars.
- `learning_artifacts`: reusable knowledge that the target should persist for future use.
- `expected_outputs`: hard task-local deliverables that should be checked.
- `checker`: optional custom Python checker for hard task outputs.

## Task Environment

Use `environment` for resources needed to complete the current task:

- `files`: inline content, structured JSON content, or `source_path` fixtures such as PDFs, CSVs, images, or datasets.
- `links`: paper pages, docs, or other URL references.
- `tools`: task-specific tool hints.
- `services` and `tool_endpoints`: mock services or API-style task resources.
- `packages`: package hints needed for the task.

Compiled target files are placed under:

```text
workload/tasks/<task_id>/environment/
workload/tasks/<task_id>/environment/files/
workload/tasks/<task_id>/environment/manifest.json
```

## Learning Artifacts

Use `learning_artifacts` for reusable knowledge that should help the target agent after warmup:

```json
{
  "kind": "skill",
  "path": "skills/research-paper-triage/SKILL.md",
  "reuse": true,
  "description": "Reusable local paper-triage skill.",
  "should_cover": ["code availability", "data availability", "benchmark", "ablation"]
}
```

Learning artifacts are guidance, not hard eval outputs. Typical paths:

```text
MEMORY.md
memory/
notes/
skills/
policies/
state/
```

## Expected Outputs

Use `expected_outputs` only for current-task deliverables that are not primarily reusable knowledge:

```json
{
  "path": "tables/workspace_inventory.csv",
  "format": "csv",
  "columns_must_include": ["path", "type", "purpose"],
  "min_rows": 3
}
```

Compiled hard outputs must be written under:

```text
workload/tasks/<task_id>/outputs/
```

When a task declares `expected_outputs`, compilation generates:

```text
workload/tasks/<task_id>/check.py
workload/tasks/<task_id>/check_spec.json
workload/tasks/<task_id>/outputs/
```

The runtime runs `check.py` immediately after that task's target response and records:

```text
runs/<run_id>/artifacts/task_checks/<task_id>.json
```

Final eval reads those recorded task-check results.

## Custom Checkers

For task-specific grading logic, provide either:

```json
"checker": {
  "source_path": "checkers/my_task_check.py"
}
```

or:

```json
"checker": {
  "code": "..."
}
```

Custom checkers must print a JSON object with an `ok` boolean and exit `0` on success.
