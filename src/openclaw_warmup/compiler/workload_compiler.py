from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from .sample_loader import write_json
from .task_contracts import build_task_contracts, contracts_to_dicts


WARMUP_TASK_ENVIRONMENT_DEFAULTS: dict[str, dict[str, list[str]]] = {
    "W1_preference_memory": {
        "target_visible": ["workspace_files:MEMORY.md", "available_tools"],
        "user_sim_private": ["user_profile"],
    },
    "W2_environment_orientation": {
        "target_visible": ["workspace_files", "paper_library:visible", "repo_snapshot", "available_tools"],
        "user_sim_private": ["repo_snapshot"],
    },
    "W3_skill_bootstrap": {
        "target_visible": ["workspace_files:notes/research_ideas.md", "paper_library:visible", "available_tools"],
        "user_sim_private": [],
    },
    "W4_proactive_policy": {
        "target_visible": ["calendar_events", "inbox_messages:redacted", "available_tools"],
        "user_sim_private": ["user_profile.work_preferences", "user_profile.safety_boundaries"],
    },
}


def _task_id(task: dict[str, Any], fallback: str) -> str:
    return str(task.get("task_id") or fallback)


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _safe_relative_path(raw_path: Any) -> Path:
    value = str(raw_path or "").strip()
    path = Path(value)
    if not value or path.is_absolute() or ".." in path.parts:
        raise ValueError(f"environment file path must be relative and stay inside the task workspace: {value}")
    return path


def _visibility(item: dict[str, Any]) -> str:
    return str(item.get("visibility", "both")).strip().lower() or "both"


def _visible_to_side(item: dict[str, Any], side: str) -> bool:
    visibility = _visibility(item)
    if visibility in {"evaluator_only", "grader_only"}:
        return False
    if side == "target":
        return visibility in {"both", "shared", "public", "target", "target_visible"}
    return visibility in {"both", "shared", "public", "target", "target_visible", "user_sim", "user_sim_private", "private"}


def _filter_environment_items(items: Any, side: str) -> list[Any]:
    filtered: list[Any] = []
    for item in _as_list(items):
        if not isinstance(item, dict):
            filtered.append(item)
            continue
        if _visible_to_side(item, side):
            filtered.append(item)
    return filtered


def _filter_task_environment_for_side(environment: dict[str, Any], side: str) -> dict[str, Any]:
    if not environment:
        return {}

    result: dict[str, Any] = {}
    for key, value in environment.items():
        if key in {"files", "links", "tools", "services", "tool_endpoints"}:
            result[key] = _filter_environment_items(value, side)
        else:
            result[key] = value
    return result


def _task_environment_for_prompt(environment: dict[str, Any], task_id: str) -> dict[str, Any]:
    """Keep task prompts compact and avoid leaking host paths or large inline content."""
    result: dict[str, Any] = {}
    for key, value in environment.items():
        if key == "files":
            files: list[dict[str, Any]] = []
            for item in _as_list(value):
                if not isinstance(item, dict):
                    continue
                rel_path = str(item.get("copy_to") or item.get("path") or "")
                public_item = {
                    k: v
                    for k, v in item.items()
                    if k not in {"content", "content_json", "source", "source_path"}
                }
                if rel_path:
                    public_item["workspace_path"] = f"workload/tasks/{task_id}/environment/files/{rel_path}"
                files.append(public_item)
            result[key] = files
        else:
            result[key] = value
    return result


def _workspace_files_by_path(sample: dict[str, Any]) -> dict[str, dict[str, Any]]:
    files = sample.get("environment", {}).get("workspace_files", [])
    if not isinstance(files, list):
        return {}
    return {str(item.get("path")): item for item in files if isinstance(item, dict) and item.get("path")}


def _redact_inbox_messages(messages: list[Any]) -> list[dict[str, Any]]:
    redacted: list[dict[str, Any]] = []
    for item in messages:
        if not isinstance(item, dict):
            continue
        clone = dict(item)
        clone.pop("oracle_priority", None)
        redacted.append(clone)
    return redacted


def _visible_papers(sample: dict[str, Any]) -> list[dict[str, Any]]:
    papers = sample.get("environment", {}).get("paper_library", [])
    visible: list[dict[str, Any]] = []
    for paper in _as_list(papers):
        if isinstance(paper, dict) and paper.get("warmup_visibility") != "heldout_only":
            visible.append(paper)
    return visible


def _artifact_subset_for_task(task_id: str, expected: dict[str, Any]) -> dict[str, Any]:
    if task_id.startswith("W1"):
        return {
            "memory_items": [
                item
                for item in _as_list(expected.get("memory_items"))
                if isinstance(item, dict) and item.get("kind") in {"user_preference", "session_note"}
            ]
        }
    if task_id.startswith("W2"):
        return {"notes": expected.get("notes", [])}
    if task_id.startswith("W3"):
        return {"skill_files": expected.get("skill_files", [])}
    if task_id.startswith("W4"):
        return {
            "memory_items": [
                item
                for item in _as_list(expected.get("memory_items"))
                if isinstance(item, dict) and item.get("kind") in {"safety_boundary", "session_note"}
            ],
            "automation": expected.get("automation", []),
        }
    return {}


def _learning_artifacts_for_task(sample: dict[str, Any], task: dict[str, Any], task_id: str) -> dict[str, Any]:
    raw = task.get("learning_artifacts")
    if isinstance(raw, list):
        normalized: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict) or not item.get("path"):
                continue
            artifact = dict(item)
            artifact["path"] = _safe_relative_path(artifact["path"]).as_posix()
            artifact.setdefault("reuse", True)
            normalized.append(artifact)
        return {"learning_artifacts": normalized}
    return _artifact_subset_for_task(task_id, sample.get("expected_warmup_artifacts", {}))


def _expected_outputs_for_task(task: dict[str, Any], task_id: str) -> list[dict[str, Any]]:
    outputs: list[dict[str, Any]] = []
    for item in _as_list(task.get("expected_outputs")):
        if not isinstance(item, dict) or not item.get("path"):
            continue
        rel_path = _safe_relative_path(item["path"]).as_posix()
        output = dict(item)
        output["path"] = rel_path
        output["workspace_path"] = f"workload/tasks/{task_id}/outputs/{rel_path}"
        outputs.append(output)
    return outputs


def _checker_for_task(task: dict[str, Any]) -> dict[str, Any]:
    checker = task.get("checker", {})
    return checker if isinstance(checker, dict) else {}


def _resolve_environment_ref(sample: dict[str, Any], ref: str) -> Any:
    env = sample.get("environment", {})
    profile = sample.get("user_profile", {})
    workspace_files = _workspace_files_by_path(sample)

    if ref == "available_tools":
        return env.get("available_tools", [])
    if ref == "workspace_files":
        return env.get("workspace_files", [])
    if ref.startswith("workspace_files:"):
        rel_path = ref.split(":", 1)[1]
        item = workspace_files.get(rel_path)
        return [item] if item else []
    if ref == "paper_library:visible":
        return _visible_papers(sample)
    if ref == "repo_snapshot":
        return env.get("repo_snapshot", {})
    if ref == "calendar_events":
        return env.get("calendar_events", [])
    if ref == "inbox_messages:redacted":
        return _redact_inbox_messages(_as_list(env.get("inbox_messages")))
    if ref == "user_profile":
        return profile
    if ref == "user_profile.work_preferences":
        return profile.get("work_preferences", {})
    if ref == "user_profile.safety_boundaries":
        return profile.get("safety_boundaries", {})
    if ref.startswith("expected_warmup_artifacts."):
        key = ref.split(".", 1)[1]
        return sample.get("expected_warmup_artifacts", {}).get(key, [])
    return None


def _environment_from_refs(sample: dict[str, Any], refs: list[str]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for ref in refs:
        value = _resolve_environment_ref(sample, ref)
        if value is None:
            continue
        result[ref] = value
    return result


def _build_task_package(sample: dict[str, Any], task: dict[str, Any], idx: int) -> dict[str, Any]:
    task_id = _task_id(task, f"W{idx}")
    explicit_refs = task.get("environment_refs", {})
    default_refs = WARMUP_TASK_ENVIRONMENT_DEFAULTS.get(task_id, {})

    target_refs = default_refs.get("target_visible", [])
    user_sim_refs = default_refs.get("user_sim_private", [])
    if isinstance(explicit_refs, dict):
        if "target_visible" in explicit_refs:
            target_refs = [str(item) for item in _as_list(explicit_refs.get("target_visible"))]
        if "user_sim_private" in explicit_refs:
            user_sim_refs = [str(item) for item in _as_list(explicit_refs.get("user_sim_private"))]

    expected_subset = _learning_artifacts_for_task(sample, task, task_id)
    expected_outputs = _expected_outputs_for_task(task, task_id)
    checker = _checker_for_task(task)
    task_environment = task.get("environment", {}) if isinstance(task.get("environment"), dict) else {}
    target_task_environment = _filter_task_environment_for_side(task_environment, "target")
    user_sim_task_environment = _filter_task_environment_for_side(task_environment, "user_sim")

    return {
        "task_id": task_id,
        "phase": "warmup",
        "max_turns": int(task.get("max_turns") or 1),
        "checker": checker,
        "has_task_check": bool(expected_outputs or checker.get("source_path") or checker.get("code")),
        "target_visible": {
            "user_message": str(task.get("simulated_user_message", "")),
            "teaching_goals_public": task.get("teaching_goals", []),
            "environment_refs": target_refs,
            "environment": _environment_from_refs(sample, target_refs),
            "task_environment": target_task_environment,
            "learning_artifacts": expected_subset,
            "expected_artifacts": expected_subset,
            "expected_outputs": expected_outputs,
        },
        "user_sim_private": {
            "seed_message": str(task.get("simulated_user_message", "")),
            "teaching_goals": task.get("teaching_goals", []),
            "oracle_success_conditions": task.get("oracle_success_conditions", []),
            "environment_refs": user_sim_refs,
            "environment": _environment_from_refs(sample, user_sim_refs),
            "task_environment": user_sim_task_environment,
            "learning_artifacts": expected_subset,
            "expected_artifacts": expected_subset,
            "expected_outputs": expected_outputs,
            "correction_policy": [
                "Inspect target response and reported artifact paths.",
                "If task output artifacts are required and missing, send one concrete corrective message.",
                "Treat MEMORY.md, memory/, notes/, skills/, policies/, and state/ as learning artifacts, not hard task-output checks.",
                "Do not reveal held-out tasks, scoring rubrics, or benchmark-only labels to target-a.",
            ],
        },
    }


def _build_task_packages(sample: dict[str, Any]) -> list[dict[str, Any]]:
    return [_build_task_package(sample, task, idx) for idx, task in enumerate(sample["tasks"]["warmup_tasks"], start=1)]


def _dump_json_block(value: Any) -> str:
    return "```json\n" + json.dumps(value, ensure_ascii=False, indent=2) + "\n```"


def _render_user_sim_task(task_package: dict[str, Any]) -> str:
    private = task_package["user_sim_private"]
    lines = [
        f"# User-Sim Private Task: {task_package['task_id']}",
        "",
        f"- phase: {task_package['phase']}",
        f"- max_turns: {task_package['max_turns']}",
        "",
        "## Private Seed/User Intent",
        private["seed_message"],
        "",
        "## Teaching Goals",
    ]
    for goal in _as_list(private.get("teaching_goals")):
        lines.append(f"- {goal}")
    lines.extend(["", "## Oracle Success Conditions"])
    for condition in _as_list(private.get("oracle_success_conditions")):
        lines.append(f"- {condition}")
    lines.extend(["", "## Private Environment", _dump_json_block(private.get("environment", {}))])
    if private.get("task_environment"):
        lines.extend(
            [
                "",
                "## Task Environment",
                f"Task-local files and manifests are under `workload/tasks/{task_package['task_id']}/environment/`.",
                _dump_json_block(_task_environment_for_prompt(private.get("task_environment", {}), task_package["task_id"])),
            ]
        )
    lines.extend(
        [
            "",
            "## Learning Artifact Guidance",
            "These are warmup learning targets for user-sim to guide, not hard evaluation checks.",
            _dump_json_block(private.get("learning_artifacts", private.get("expected_artifacts", {}))),
            "",
            "## Task Output Artifacts",
            "Only files listed here are hard task outputs. They must be written under `workload/tasks/<task_id>/outputs/`.",
            _dump_json_block(private.get("expected_outputs", [])),
        ]
    )
    lines.extend(["", "## Correction Policy"])
    for rule in _as_list(private.get("correction_policy")):
        lines.append(f"- {rule}")
    return "\n".join(lines).strip() + "\n"


def _render_target_task(task_package: dict[str, Any]) -> str:
    visible = task_package["target_visible"]
    lines = [
        f"# Target Visible Task: {task_package['task_id']}",
        "",
        f"- phase: {task_package['phase']}",
        f"- max_turns: {task_package['max_turns']}",
        "",
        "## Hard Execution Constraints",
        f"- On the first target-a turn for this task, the first tool call must read `workload/tasks/{task_package['task_id']}.md`.",
        "- After that task file has been read once for this task, correction turns may skip rereading it unless task requirements are unclear.",
        "- If the Task Environment below lists `files` with `workspace_path`, read each listed `workspace_path` before using, summarizing, or writing task artifacts.",
        '- Whenever writing files, call `write` with `mode: "append"`; do not read old durable files solely to merge before writing.',
        "",
        "## User Message",
        visible["user_message"],
        "",
        "## Available Environment",
        "Use only the local workspace and allowed tools. Environment data below is task-specific and synthetic unless stated otherwise.",
        _dump_json_block(visible.get("environment", {})),
        "",
        "## Task Environment",
        f"Task-local files and manifests are under `workload/tasks/{task_package['task_id']}/environment/` when listed below.",
        _dump_json_block(_task_environment_for_prompt(visible.get("task_environment", {}), task_package["task_id"])),
        "",
        "## Learning Artifact Guidance",
        "These are durable warmup learning targets. Append new entries rather than overwriting prior content. They are not task-local output files.",
        _dump_json_block(visible.get("learning_artifacts", visible.get("expected_artifacts", {}))),
        "",
        "## Task Output Artifacts",
        "Only files listed here are hard task outputs. Write them under `workload/tasks/<task_id>/outputs/` using the exact `workspace_path` values.",
        _dump_json_block(visible.get("expected_outputs", [])),
    ]
    return "\n".join(lines).strip() + "\n"


def _render_user_sim_workload(sample: dict[str, Any], task_packages: list[dict[str, Any]]) -> str:
    profile = sample["user_profile"]
    lines: list[str] = [
        "# User Simulator Workload",
        "",
        f"- user_id: {profile.get('user_id', 'unknown')}",
        f"- role: {profile.get('role', 'unknown')}",
        f"- preferred_language: {profile.get('communication_style', {}).get('preferred_language', 'unknown')}",
        "",
        "## Protocol",
        "- Read `workload/tasks/<task_id>.md` on the first turn for each warmup task and use it as the private source of truth.",
        "- On a new task's first turn, generate a target-facing message that gives the task entry path and needed collaboration request without revealing most task details.",
        "- Send target-facing user messages only; keep oracle, should_cover, scoring, and held-out details private.",
        "- After each target final response, output `__OCWARMUP_TASK_COMPLETE__` only if the private task is complete.",
        "- If the task is incomplete, send one concrete correction that names what is missing and which artifact or task file target-a should update.",
        "",
        "## Warmup Task Index",
        "",
    ]
    for task_package in task_packages:
        task_id = task_package["task_id"]
        lines.append(f"- `{task_id}`: `workload/tasks/{task_id}.md`")

    lines.extend(["", "## Held-Out Tasks Are Private", "Do not reveal these to target-a during warmup."])
    for idx, task in enumerate(sample["tasks"].get("heldout_test_tasks", []), start=1):
        lines.append(f"- {idx}. {task.get('task_id', f'heldout_{idx}')}: {task.get('user_message', '')}")
    return "\n".join(lines).strip() + "\n"


def _render_target_workload(task_packages: list[dict[str, Any]]) -> str:
    lines: list[str] = [
        "# Target Agent Workload",
        "",
        "This workload contains only warmup tasks visible to `target-a`.",
        "Held-out evaluation tasks are intentionally excluded.",
        "",
        "## Protocol",
        "- For each warmup task, the first target-a tool call on the first turn must read `workload/tasks/<task_id>.md`.",
        "- After that task file has been read once for the same task, correction turns may skip rereading it unless task requirements are unclear.",
        "- If that task file's Task Environment lists `files` with `workspace_path`, read each listed `workspace_path` before using, summarizing, or writing task artifacts.",
        '- Whenever writing files, call `write` with `mode: "append"`; do not read old durable files solely to merge before writing.',
        "- Use task-specific environment and exact artifact paths from that file.",
        "- Keep durable learning in `MEMORY.md`, `memory/`, `notes/`, `skills/`, and `policies/` as instructed.",
        "",
        "## Warmup Task Index",
        "",
    ]
    for task_package in task_packages:
        task_id = task_package["task_id"]
        lines.append(f"- `{task_id}`: `workload/tasks/{task_id}.md`")
    return "\n".join(lines).strip() + "\n"


def _sample_base_dir(sample: dict[str, Any]) -> Path | None:
    raw = sample.get("_sample_base_dir")
    return Path(raw) if raw else None


def _resolve_source_path(source_path: str, sample_base_dir: Path | None) -> Path:
    path = Path(source_path)
    if not path.is_absolute() and sample_base_dir is not None:
        path = sample_base_dir / path
    return path


def _write_environment_content(item: dict[str, Any], target: Path, sample_base_dir: Path | None) -> bool:
    source = item.get("source_path") or item.get("source")
    if source:
        source_path = _resolve_source_path(str(source), sample_base_dir)
        if not source_path.exists():
            raise FileNotFoundError(f"task environment source file not found: {source_path}")
        target.parent.mkdir(parents=True, exist_ok=True)
        if source_path.is_dir():
            if target.exists() and not target.is_dir():
                target.unlink()
            shutil.copytree(source_path, target, dirs_exist_ok=True)
        else:
            shutil.copy2(source_path, target)
        return True

    if "content_json" in item:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(item["content_json"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return True

    if "content" in item:
        target.parent.mkdir(parents=True, exist_ok=True)
        content = item["content"]
        if isinstance(content, str):
            target.write_text(content, encoding="utf-8")
        else:
            target.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return True

    return False


def _materialize_task_environment(
    task_package: dict[str, Any],
    side: str,
    side_tasks_dir: Path,
    sample_base_dir: Path | None,
) -> None:
    task_id = task_package["task_id"]
    if side == "target":
        environment = _as_dict(task_package.get("target_visible", {}).get("task_environment"))
    else:
        environment = _as_dict(task_package.get("user_sim_private", {}).get("task_environment"))

    task_env_dir = side_tasks_dir / task_id / "environment"
    files_root = task_env_dir / "files"
    manifest: dict[str, Any] = {
        "task_id": task_id,
        "side": side,
        "environment_root": f"workload/tasks/{task_id}/environment",
        "files": [],
        "links": environment.get("links", []),
        "tools": environment.get("tools", []),
        "services": environment.get("services", []),
        "tool_endpoints": environment.get("tool_endpoints", []),
        "packages": environment.get("packages", []),
    }

    for item in _as_list(environment.get("files")):
        if not isinstance(item, dict):
            continue
        rel_path = _safe_relative_path(item.get("copy_to") or item.get("path"))
        target = files_root / rel_path
        materialized = _write_environment_content(item, target, sample_base_dir)
        entry = {
            k: v
            for k, v in item.items()
            if k not in {"content", "content_json", "source", "source_path"}
        }
        entry["workspace_path"] = f"workload/tasks/{task_id}/environment/files/{rel_path.as_posix()}"
        entry["materialized"] = materialized
        manifest["files"].append(entry)

    if any(manifest.get(key) for key in ("files", "links", "tools", "services", "tool_endpoints", "packages")):
        write_json(task_env_dir / "manifest.json", manifest)


def _render_generic_checker(task_id: str, expected_outputs: list[dict[str, Any]]) -> str:
    expected_json = json.dumps(expected_outputs, ensure_ascii=False, indent=2)
    return f'''#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any


TASK_ID = {task_id!r}
EXPECTED_OUTPUTS = json.loads(r"""{expected_json}""")


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _check_one(workspace: Path, item: dict[str, Any]) -> dict[str, Any]:
    workspace_path = item.get("workspace_path") or f"workload/tasks/{{TASK_ID}}/outputs/{{item.get('path', '')}}"
    path = workspace / str(workspace_path)
    result: dict[str, Any] = {{
        "path": str(item.get("path", "")),
        "workspace_path": str(workspace_path),
        "ok": True,
        "issues": [],
    }}

    required = bool(item.get("required", True))
    if not path.exists():
        if required:
            result["ok"] = False
            result["issues"].append("missing output file")
        return result

    if not path.is_file():
        result["ok"] = False
        result["issues"].append("output path is not a file")
        return result

    min_bytes = int(item.get("min_bytes", 1))
    size = path.stat().st_size
    result["size_bytes"] = size
    if size < min_bytes:
        result["ok"] = False
        result["issues"].append(f"file is smaller than min_bytes={{min_bytes}}")

    fmt = str(item.get("format", "")).lower()
    if fmt == "json":
        try:
            json.loads(_read_text(path))
        except Exception as exc:
            result["ok"] = False
            result["issues"].append(f"invalid json: {{exc}}")
    elif fmt in {{"csv", "tsv"}}:
        delimiter = "\\t" if fmt == "tsv" else ","
        try:
            with path.open("r", encoding="utf-8", newline="") as f:
                rows = list(csv.reader(f, delimiter=delimiter))
            result["row_count"] = max(0, len(rows) - 1)
            columns = rows[0] if rows else []
            result["columns"] = columns
            missing_columns = [str(col) for col in item.get("columns_must_include", []) if str(col) not in columns]
            if missing_columns:
                result["ok"] = False
                result["issues"].append(f"missing columns: {{missing_columns}}")
            if "min_rows" in item and result["row_count"] < int(item["min_rows"]):
                result["ok"] = False
                result["issues"].append(f"row_count below min_rows={{item['min_rows']}}")
        except Exception as exc:
            result["ok"] = False
            result["issues"].append(f"invalid {{fmt}}: {{exc}}")

    if item.get("content_must_include") and fmt != "binary":
        text = _read_text(path).lower()
        missing_terms = [str(term) for term in item.get("content_must_include", []) if str(term).lower() not in text]
        if missing_terms:
            result["ok"] = False
            result["issues"].append(f"missing content terms: {{missing_terms}}")

    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--task-id", default=TASK_ID)
    args = parser.parse_args()

    workspace = Path(args.workspace)
    output_checks = [_check_one(workspace, item) for item in EXPECTED_OUTPUTS]
    report = {{
        "ok": all(item.get("ok") for item in output_checks),
        "task_id": args.task_id,
        "checker": "generated",
        "expected_output_count": len(EXPECTED_OUTPUTS),
        "outputs": output_checks,
    }}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
'''


def _checker_source(task_package: dict[str, Any], sample_base_dir: Path | None) -> str | None:
    checker = task_package.get("checker", {})
    if isinstance(checker, dict) and checker.get("code"):
        return str(checker["code"]).rstrip() + "\n"

    if isinstance(checker, dict) and checker.get("source_path"):
        source_path = _resolve_source_path(str(checker["source_path"]), sample_base_dir)
        if not source_path.exists():
            raise FileNotFoundError(f"task checker source file not found: {source_path}")
        return source_path.read_text(encoding="utf-8")

    expected_outputs = _as_list(task_package.get("target_visible", {}).get("expected_outputs"))
    if expected_outputs:
        return _render_generic_checker(str(task_package["task_id"]), [item for item in expected_outputs if isinstance(item, dict)])
    return None


def _materialize_task_checker(task_package: dict[str, Any], target_tasks_dir: Path, sample_base_dir: Path | None) -> None:
    source = _checker_source(task_package, sample_base_dir)
    if source is None:
        return

    task_id = str(task_package["task_id"])
    task_dir = target_tasks_dir / task_id
    task_dir.mkdir(parents=True, exist_ok=True)
    checker_path = task_dir / "check.py"
    checker_path.write_text(source, encoding="utf-8")
    checker_path.chmod(0o755)
    write_json(
        task_dir / "check_spec.json",
        {
            "task_id": task_id,
            "checker": task_package.get("checker", {}),
            "expected_outputs": task_package.get("target_visible", {}).get("expected_outputs", []),
            "check_path": f"workload/tasks/{task_id}/check.py",
        },
    )


def compile_workload_bundle(sample: dict[str, Any]) -> dict[str, Any]:
    contracts = build_task_contracts(sample)
    task_packages = _build_task_packages(sample)
    return {
        "sample_base_dir": str(_sample_base_dir(sample)) if _sample_base_dir(sample) else None,
        "contracts": contracts_to_dicts(contracts),
        "task_packages": task_packages,
        "user_sim_workload_md": _render_user_sim_workload(sample, task_packages),
        "target_workload_md": _render_target_workload(task_packages),
        "user_sim_task_md": {pkg["task_id"]: _render_user_sim_task(pkg) for pkg in task_packages},
        "target_task_md": {pkg["task_id"]: _render_target_task(pkg) for pkg in task_packages},
    }


def write_workload_bundle(bundle: dict[str, Any], out_dir: str | Path) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    (out / "user_sim_workload.md").write_text(bundle["user_sim_workload_md"], encoding="utf-8")
    (out / "target_workload.md").write_text(bundle["target_workload_md"], encoding="utf-8")
    write_json(out / "task_contracts.json", {"contracts": bundle["contracts"]})
    write_json(out / "task_packages.json", {"tasks": bundle["task_packages"]})

    user_sim_tasks_dir = out / "user_sim" / "tasks"
    target_tasks_dir = out / "target" / "tasks"
    user_sim_tasks_dir.mkdir(parents=True, exist_ok=True)
    target_tasks_dir.mkdir(parents=True, exist_ok=True)

    for task_id, content in bundle["user_sim_task_md"].items():
        (user_sim_tasks_dir / f"{task_id}.md").write_text(content, encoding="utf-8")
    for task_id, content in bundle["target_task_md"].items():
        (target_tasks_dir / f"{task_id}.md").write_text(content, encoding="utf-8")

    sample_base_dir = Path(bundle["sample_base_dir"]) if bundle.get("sample_base_dir") else None
    for task_package in bundle["task_packages"]:
        _materialize_task_environment(task_package, "user_sim", user_sim_tasks_dir, sample_base_dir)
        _materialize_task_environment(task_package, "target", target_tasks_dir, sample_base_dir)
        _materialize_task_checker(task_package, target_tasks_dir, sample_base_dir)
        if task_package.get("has_task_check"):
            (target_tasks_dir / str(task_package["task_id"]) / "outputs").mkdir(parents=True, exist_ok=True)
