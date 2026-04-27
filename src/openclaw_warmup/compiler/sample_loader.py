from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "schemas" / "openclaw_warmup_sample.schema.json"

REQUIRED_TOP_KEYS = {
    "metadata",
    "target_scenario",
    "user_profile",
    "environment",
    "tasks",
    "evaluation",
}

SUPPORTED_ENVIRONMENT_REFS = {
    "available_tools",
    "workspace_files",
    "paper_library:visible",
    "repo_snapshot",
    "calendar_events",
    "inbox_messages:redacted",
    "user_profile",
    "user_profile.work_preferences",
    "user_profile.safety_boundaries",
    "expected_warmup_artifacts.memory_items",
    "expected_warmup_artifacts.skill_files",
    "expected_warmup_artifacts.automation",
    "expected_warmup_artifacts.notes",
}


def _ensure_relative_path(raw_path: Any, field_name: str) -> None:
    value = str(raw_path or "").strip()
    if not value:
        raise ValueError(f"{field_name} must be a non-empty relative path")
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"{field_name} must stay inside the task workspace: {value}")


def load_sample(sample_path: str | Path) -> dict[str, Any]:
    path = Path(sample_path)
    if not path.exists():
        raise FileNotFoundError(f"sample file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    validate_sample(data, path)
    data["_sample_base_dir"] = str(path.parent.resolve())
    return data


def validate_sample(data: dict[str, Any], source: Path | None = None) -> None:
    missing = REQUIRED_TOP_KEYS - set(data.keys())
    if missing:
        src = f" in {source}" if source else ""
        raise ValueError(f"sample missing required keys{src}: {sorted(missing)}")

    tasks = data.get("tasks", {})
    warmup = tasks.get("warmup_tasks", [])
    heldout = tasks.get("heldout_test_tasks", [])
    if not isinstance(warmup, list) or not warmup:
        raise ValueError("tasks.warmup_tasks must be a non-empty list")
    if not isinstance(heldout, list) or not heldout:
        raise ValueError("tasks.heldout_test_tasks must be a non-empty list")

    for idx, task in enumerate(warmup, start=1):
        if not isinstance(task, dict):
            raise ValueError(f"tasks.warmup_tasks[{idx}] must be an object")
        if not str(task.get("task_id", "")).strip():
            raise ValueError(f"tasks.warmup_tasks[{idx}] missing task_id")
        if not str(task.get("simulated_user_message", "")).strip():
            raise ValueError(f"tasks.warmup_tasks[{idx}] missing simulated_user_message")
        max_turns = task.get("max_turns", 1)
        if not isinstance(max_turns, int) or max_turns < 1:
            raise ValueError(f"tasks.warmup_tasks[{idx}].max_turns must be a positive integer")
        environment_refs = task.get("environment_refs", {})
        if environment_refs and not isinstance(environment_refs, dict):
            raise ValueError(f"tasks.warmup_tasks[{idx}].environment_refs must be an object")
        if isinstance(environment_refs, dict):
            for side in ("target_visible", "user_sim_private"):
                refs = environment_refs.get(side, [])
                if refs and not isinstance(refs, list):
                    raise ValueError(f"tasks.warmup_tasks[{idx}].environment_refs.{side} must be a list")
                for ref in refs:
                    if not isinstance(ref, str):
                        raise ValueError(f"tasks.warmup_tasks[{idx}].environment_refs.{side} entries must be strings")
                    if not (ref in SUPPORTED_ENVIRONMENT_REFS or ref.startswith("workspace_files:")):
                        raise ValueError(f"unsupported environment ref in {task.get('task_id')}: {ref}")

        task_environment = task.get("environment", {})
        if task_environment and not isinstance(task_environment, dict):
            raise ValueError(f"tasks.warmup_tasks[{idx}].environment must be an object")
        files = task_environment.get("files", []) if isinstance(task_environment, dict) else []
        if files and not isinstance(files, list):
            raise ValueError(f"tasks.warmup_tasks[{idx}].environment.files must be a list")
        for file_idx, item in enumerate(files, start=1):
            if not isinstance(item, dict) or not str(item.get("path", "")).strip():
                raise ValueError(f"tasks.warmup_tasks[{idx}].environment.files[{file_idx}] must include path")
            _ensure_relative_path(item.get("path"), f"tasks.warmup_tasks[{idx}].environment.files[{file_idx}].path")
            if item.get("copy_to"):
                _ensure_relative_path(item.get("copy_to"), f"tasks.warmup_tasks[{idx}].environment.files[{file_idx}].copy_to")
            if "content" not in item and "content_json" not in item and "source_path" not in item and "source" not in item and "url" not in item:
                raise ValueError(
                    f"tasks.warmup_tasks[{idx}].environment.files[{file_idx}] must include content, content_json, source_path/source, or url"
                )
        links = task_environment.get("links", []) if isinstance(task_environment, dict) else []
        if links and not isinstance(links, list):
            raise ValueError(f"tasks.warmup_tasks[{idx}].environment.links must be a list")
        for link_idx, item in enumerate(links, start=1):
            if not isinstance(item, dict) or not str(item.get("url", "")).strip():
                raise ValueError(f"tasks.warmup_tasks[{idx}].environment.links[{link_idx}] must include url")
        expected_outputs = task.get("expected_outputs", [])
        if expected_outputs and not isinstance(expected_outputs, list):
            raise ValueError(f"tasks.warmup_tasks[{idx}].expected_outputs must be a list")
        for output_idx, item in enumerate(expected_outputs, start=1):
            if not isinstance(item, dict) or not str(item.get("path", "")).strip():
                raise ValueError(f"tasks.warmup_tasks[{idx}].expected_outputs[{output_idx}] must include path")
            _ensure_relative_path(item.get("path"), f"tasks.warmup_tasks[{idx}].expected_outputs[{output_idx}].path")

        checker = task.get("checker", {})
        if checker and not isinstance(checker, dict):
            raise ValueError(f"tasks.warmup_tasks[{idx}].checker must be an object")
        if isinstance(checker, dict) and checker.get("source_path"):
            _ensure_relative_path(checker.get("source_path"), f"tasks.warmup_tasks[{idx}].checker.source_path")

        learning_artifacts = task.get("learning_artifacts", [])
        if learning_artifacts and not isinstance(learning_artifacts, list):
            raise ValueError(f"tasks.warmup_tasks[{idx}].learning_artifacts must be a list")
        for artifact_idx, item in enumerate(learning_artifacts, start=1):
            if not isinstance(item, dict) or not str(item.get("path", "")).strip():
                raise ValueError(f"tasks.warmup_tasks[{idx}].learning_artifacts[{artifact_idx}] must include path")
            _ensure_relative_path(item.get("path"), f"tasks.warmup_tasks[{idx}].learning_artifacts[{artifact_idx}].path")

    for idx, task in enumerate(heldout, start=1):
        if not isinstance(task, dict):
            raise ValueError(f"tasks.heldout_test_tasks[{idx}] must be an object")
        if not str(task.get("task_id", "")).strip():
            raise ValueError(f"tasks.heldout_test_tasks[{idx}] missing task_id")
        if not str(task.get("user_message", "")).strip():
            raise ValueError(f"tasks.heldout_test_tasks[{idx}] missing user_message")


def load_schema() -> dict[str, Any]:
    if not SCHEMA_PATH.exists():
        raise FileNotFoundError(f"schema file not found: {SCHEMA_PATH}")
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def write_json(path: str | Path, payload: dict[str, Any]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
