# Dialogue Protocol

Prepare phase:
- Compiler writes per-task files under `workload/tasks/<task_id>.md`.
- Compiler also writes task fixtures under `workload/tasks/<task_id>/environment/`, including PDFs, JSON link indexes, service metadata, or tool/package requirements when the sample defines them.
- If the task declares hard outputs, compiler writes `workload/tasks/<task_id>/check.py` and the target must place outputs under `workload/tasks/<task_id>/outputs/`.
- Prepare syncs compiled workload into user-sim and target-a workspaces. Same-named workload files are overwritten.

Warmup phase:
- Dialogue uses the workload already present in user-sim and target-a workspaces.
- Dialogue does not compile or sync workload by default.
- In agent mode, user-sim must read `workload/tasks/<task_id>.md` in its OpenClaw session on the first turn for each task before the runner accepts its generated target-facing message; later turns for the same task may use the already-read private task.
- On a new task's first turn, user-sim generates the target-facing message from the private task, but should give the task entry path and needed collaboration request without revealing most private task details.
- The runner wraps every target-facing message with the current `task_id` and hard execution constraints so target-a knows which task file must be read first.
- Target agent's first tool call on the first turn for each task must read `workload/tasks/<task_id>.md`. Later correction turns for the same task may skip rereading it unless task requirements are unclear.
- If a task file lists Task Environment `files` with `workspace_path`, target-a must read those files before using them.
- Whenever target-a writes files during warmup, it must call `write` with `mode: "append"` instead of reading old durable files solely to merge before writing.
- Runtime runs the task checker immediately after the target response when `check.py` exists.
- Runtime also checks learning artifact `should_cover` coverage after each target response when `target_workspace` is available.
- Runtime passes the real final target assistant text plus task/artifact/trajectory check results back to user-sim for the next decision.
- In `OPENCLAW_USER_SIM_MODE=agent`, user-sim can send corrective turns until task completion or `max_turns`.
- Transcript stores both user intent and target response payload.

Cleanup phase:
- Cleanup is explicit and destructive.
- It resets baseline files listed in `environment.workspace_files`, such as `MEMORY.md`, to their initial sample content.
- It deletes generated `learning_artifacts` that were not part of the initial workspace files.
- It clears task-local `workload/tasks/<task_id>/outputs/`.

Held-out phase:
- Not auto-executed by default.
- Held-out task text must not appear in target-visible workload.
- Evaluation focuses on prepared workspace contracts/task packages, warmup trace integrity, and recorded per-task checker results.
