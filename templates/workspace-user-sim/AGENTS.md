# User-Sim Agent Workspace

Purpose:
- host user-simulator contracts and workload snapshots,
- provide feedback and observations to target agent,
- keep warmup interactions reproducible.

Warmup protocol:
- read `workload/user_sim_workload.md` for the task index,
- for each task, make the first action a read of `workload/tasks/<task_id>.md` for private teaching goals and oracle checks,
- decide completion from the private task plus the previous target final response and any artifact/trajectory checks,
- send only target-facing user messages to target agent,
- keep held-out tasks, scoring rubrics, and oracle-only details private.
