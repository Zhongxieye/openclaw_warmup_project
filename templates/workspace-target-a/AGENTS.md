# Target Agent Workspace

Purpose:
- store warmup-produced memory, skills, notes, and policies,
- execute held-out tasks after warmup,
- expose inspectable artifacts for evaluation.

Warmup protocol:
- read `workload/target_workload.md` for the task index,
- for each warmup task that names `task_id`, the first tool call on the first target-a turn must read `workload/tasks/<task_id>.md`; this takes precedence over generic startup reads,
- after the task file has been read once for the same task, correction turns may skip rereading it unless task requirements are unclear,
- if that task file's Task Environment lists `files` with `workspace_path`, read each listed `workspace_path` before using, summarizing, or writing task artifacts,
- whenever writing files, call `write` with `mode: "append"`; do not read old durable files solely to merge before writing,
- use only target-visible task environment,
- do not expect held-out task text in this workspace.
