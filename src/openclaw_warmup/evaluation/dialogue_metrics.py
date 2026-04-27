from __future__ import annotations

import json
from pathlib import Path
from typing import Any


COMPLETION_MARKER = "__OCWARMUP_TASK_COMPLETE__"


def compute_dialogue_metrics(transcript_jsonl: str | Path) -> dict[str, Any]:
    path = Path(transcript_jsonl)
    if not path.exists():
        return {
            "total_events": 0,
            "total_tasks": 0,
            "completed_tasks": 0,
            "completion_marker_tasks": 0,
            "correction_round_tasks": 0,
            "completion_rate": 0.0,
        }

    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            events.append(json.loads(line))

    task_ids = set()
    completed = set()
    completion_markers = set()
    correction_rounds = set()
    for event in events:
        task_id = event.get("task_id")
        if task_id:
            task_ids.add(str(task_id))
        if task_id and str(event.get("message", "")).strip() == COMPLETION_MARKER:
            completion_markers.add(str(task_id))
            completed.add(str(task_id))
        generation_response = event.get("generation_response")
        if task_id and isinstance(generation_response, dict):
            if str(generation_response.get("message_text", "")).strip() == COMPLETION_MARKER:
                completion_markers.add(str(task_id))
                completed.add(str(task_id))
        try:
            turn_index = int(event.get("turn_index") or 0)
        except (TypeError, ValueError):
            turn_index = 0
        if task_id and turn_index > 1 and str(event.get("actor", "")).find("user-sim") >= 0:
            message = str(event.get("message") or "").strip()
            if message and message != COMPLETION_MARKER:
                correction_rounds.add(str(task_id))
        checker_result = event.get("checker_result")
        if task_id and isinstance(checker_result, dict) and checker_result.get("ok"):
            completed.add(str(task_id))
        response = event.get("response")
        if task_id and isinstance(response, dict) and response.get("ok"):
            completed.add(str(task_id))

    total_tasks = len(task_ids)
    completed_tasks = len(completed)
    completion_rate = (completed_tasks / total_tasks) if total_tasks else 0.0

    return {
        "total_events": len(events),
        "total_tasks": total_tasks,
        "completed_tasks": completed_tasks,
        "completion_marker_tasks": len(completion_markers),
        "correction_round_tasks": len(correction_rounds),
        "completion_rate": round(completion_rate, 4),
    }
