from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
import json
import re
import subprocess
import sys
from uuid import uuid4

from .openclaw_client import OpenClawClient
from .session_manager import RunPaths, append_jsonl, utc_now_iso


@dataclass
class OrchestratorConfig:
    user_sim_agent_id: str = "user-sim"
    target_agent_id: str = "target-a"
    user_sim_session_key: str = "agent:user-sim:main"
    target_session_key: str = "agent:target-a:main"
    user_sim_openclaw_session_id: str | None = None
    target_openclaw_session_id: str | None = None
    new_openclaw_sessions: bool = True
    user_sim_mode: str = "sample"
    target_workspace: str | None = None
    checker_timeout_sec: float = 30.0


UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
COMPLETION_MARKER = "__OCWARMUP_TASK_COMPLETE__"


def _normalize_openclaw_session_id(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    if not normalized:
        return None
    return normalized if UUID_RE.match(normalized) else None


def _safe_session_key_part(value: str) -> str:
    safe = re.sub(r"[^a-zA-Z0-9_-]+", "-", value.strip().lower()).strip("-")
    return safe or "run"


def _new_run_session_key(agent_id: str, run_paths: RunPaths) -> str:
    run_name = _safe_session_key_part(run_paths.run_dir.name)
    suffix = uuid4().hex[:8]
    return f"agent:{agent_id}:warmup:{run_name}:{suffix}"


def _new_session_key_if_needed(existing: str, agent_id: str, run_paths: RunPaths, *, enabled: bool) -> str:
    if not enabled:
        return existing
    return _new_run_session_key(agent_id, run_paths)


def _write_session_mapping(run_paths: RunPaths, mapping: dict[str, Any]) -> None:
    run_paths.artifacts_dir.mkdir(parents=True, exist_ok=True)
    (run_paths.artifacts_dir / "session_mapping.json").write_text(
        json.dumps(mapping, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _extract_generated_message(response: dict[str, Any], fallback: str) -> str:
    text = str(response.get("message_text") or "").strip()
    if text:
        return text
    return fallback


def _target_final_text(response: dict[str, Any]) -> str:
    for key in ("message_text", "response_text", "text"):
        value = response.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    nested = response.get("response")
    if isinstance(nested, dict):
        value = nested.get("message_text") or nested.get("text") or nested.get("reply")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _target_result_for_user_sim(
    response: dict[str, Any],
    task_check: dict[str, Any] | None = None,
    artifact_check: dict[str, Any] | None = None,
    trajectory_check: dict[str, Any] | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "ok": bool(response.get("ok")),
        "final_assistant_text": _target_final_text(response),
    }
    if response.get("stage"):
        result["transport_stage"] = response.get("stage")
    if response.get("run_id"):
        result["run_id"] = response.get("run_id")
    if task_check is not None:
        result["task_check"] = task_check
    if artifact_check is not None:
        result["artifact_check"] = artifact_check
    if trajectory_check is not None:
        result["trajectory_check"] = trajectory_check
    return result


def _target_result_allows_completion(result: dict[str, Any] | None) -> bool:
    if not result or not result.get("ok"):
        return False
    for key in ("task_check", "artifact_check", "trajectory_check"):
        check = result.get(key)
        if isinstance(check, dict) and not bool(check.get("ok")):
            return False
    return True


def _task_max_turns(task: dict[str, Any]) -> int:
    try:
        return max(1, int(task.get("max_turns") or 1))
    except (TypeError, ValueError):
        return 1


def _render_sample_user_message(task: dict[str, Any]) -> str:
    return str(task.get("simulated_user_message", "")).strip()


def _render_target_turn_message(
    task_id: str,
    user_message: str,
    *,
    task_md_already_read: bool = False,
    unread_environment_paths: list[str] | None = None,
) -> str:
    if task_md_already_read:
        task_md_rule = (
            f"1. 本 task 已经读过 `workload/tasks/{task_id}.md`；本轮可直接处理纠错所需文件。"
            "如果任务要求不确定，请重新读取 task md。"
        )
    else:
        task_md_rule = f"1. 你的第一工具调用必须读取 `workload/tasks/{task_id}.md`。"
    env_paths = unread_environment_paths or []
    if env_paths:
        env_rule = "2. 以下 Task Environment 文件尚未读取，使用或写 artifact 前必须先读：" + ", ".join(
            f"`{path}`" for path in env_paths
        )
    else:
        env_rule = "2. 如果 task md 的 Task Environment.files 列出尚未读取的 `workspace_path`，必须先读取对应文件。"
    return "\n".join(
        [
            user_message.strip(),
            "",
            f"本轮 warmup task_id: {task_id}",
            "执行硬约束：",
            task_md_rule,
            env_rule,
            '3. 写任何文件时必须调用 `write` 并传 `mode: "append"`；不要为了 merge 而先读旧长期文件。',
            "4. 必须使用 task md 里的精确 artifact 路径；完成后明确说明更新了哪些 workspace-local 文件。",
        ]
    ).strip()


def _render_user_sim_prompt(
    task: dict[str, Any],
    sample: dict[str, Any],
    *,
    turn_index: int,
    max_turns: int,
    last_target_response: dict[str, Any] | None = None,
    private_task_already_read: bool = False,
) -> str:
    profile = sample.get("user_profile", {})
    task_id = str(task.get("task_id", "unknown"))
    last_response_text = ""
    if last_target_response:
        last_response_text = json.dumps(last_target_response, ensure_ascii=False, indent=2)

    read_rule = (
        f"这个 task 已经成功读取过 private_task_file `workload/tasks/{task_id}.md`；本轮可直接使用已读内容和上一轮结果判断。"
        if private_task_already_read
        else "你的第一步必须调用 read 读取 private_task_file；没有成功读取前不要输出发给 target-a 的消息。"
    )
    first_turn_rule = (
        "第一轮没有上一轮 target 回复时，由你生成发给 target-a 的自然用户消息；消息应提供 task 入口路径和必要协作请求，"
        "不要照抄 private_task_file 里的任何首轮示例或用户原文，也不要复述其中的大部分任务细节、oracle、should_cover、评分标准或 held-out tasks。"
    )
    return "\n".join(
        [
            "你是 OpenClaw warmup 实验里的 user-sim agent。",
            read_rule,
            "必须使用 private_task_file，再结合上一轮 target 最终回复和 artifact/trajectory 检查结果，决定下一条发给 target-a 的消息。",
            "只输出要发给 target-a 的用户消息正文；不要解释你的推理，不要暴露 oracle、评分标准或 held-out tasks。",
            "如果 private_task_file 的目标已经完成，且上一轮 target 最终回复、artifact_check、trajectory_check 或 task_check 显示无需纠错，只输出精确字符串：__OCWARMUP_TASK_COMPLETE__",
            "如果还没完成，只输出一条具体纠错/补充消息，明确指出缺什么、应读哪些 task/workspace 文件、应更新哪些 artifact。",
            first_turn_rule,
            "",
            f"user_id: {profile.get('user_id', 'unknown')}",
            f"role: {profile.get('role', 'unknown')}",
            f"task_id: {task_id}",
            f"turn: {turn_index}/{max_turns}",
            f"private_task_file: workload/tasks/{task_id}.md",
            "",
            "上一轮 target 最终结果（第一轮为空）：",
            last_response_text,
        ]
    ).strip()


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _term_covered(text: str, term: str) -> bool:
    normalized_text = text.lower()
    normalized_term = term.lower().strip()
    if not normalized_term:
        return True
    if normalized_term in normalized_text:
        return True
    if "/" in normalized_term:
        parts = [part.strip() for part in normalized_term.split("/") if part.strip()]
        return bool(parts) and all(part in normalized_text for part in parts)
    return False


def _run_learning_artifact_check(
    *,
    task: dict[str, Any],
    run_paths: RunPaths,
    target_workspace: str | None,
    turn_index: int,
) -> dict[str, Any] | None:
    artifacts = [item for item in task.get("learning_artifacts", []) if isinstance(item, dict)]
    if not artifacts:
        return None
    task_id = str(task.get("task_id", "unknown"))
    if not target_workspace:
        result = {
            "ok": False,
            "task_id": task_id,
            "turn_index": turn_index,
            "error": "target_workspace is required to check learning artifact coverage",
        }
        _write_json(run_paths.artifacts_dir / "learning_artifact_checks" / f"{task_id}.turn{turn_index}.json", result)
        return result

    workspace = Path(target_workspace)
    result: dict[str, Any] = {
        "ok": True,
        "task_id": task_id,
        "turn_index": turn_index,
        "artifacts": [],
    }
    for artifact in artifacts:
        rel_path = str(artifact.get("path") or "").strip()
        if not rel_path:
            continue
        path = workspace / rel_path
        item: dict[str, Any] = {
            "path": rel_path,
            "exists": path.exists() and path.is_file(),
            "missing_should_cover": [],
            "ok": False,
        }
        if item["exists"]:
            text = path.read_text(encoding="utf-8", errors="replace")
            missing = [str(term) for term in artifact.get("should_cover", []) if not _term_covered(text, str(term))]
            item["missing_should_cover"] = missing
            item["ok"] = not missing
        result["artifacts"].append(item)
        if not item["ok"]:
            result["ok"] = False

    _write_json(run_paths.artifacts_dir / "learning_artifact_checks" / f"{task_id}.turn{turn_index}.json", result)
    return result


def _openclaw_root_from_target_workspace(target_workspace: str | None) -> Path | None:
    if not target_workspace:
        return None
    target = Path(target_workspace)
    if target.parent.name == "workspaces":
        return target.parent.parent
    return target.parent


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_jsonl(path: Path | None) -> list[dict[str, Any]]:
    if path is None or not path.exists():
        return []
    events: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            events.append(value)
    return events


def _agent_session_file(
    *,
    openclaw_root: Path | None,
    agent_id: str,
    session_key: str | None,
    session_id: str | None,
) -> Path | None:
    if openclaw_root is None:
        return None
    sessions_dir = openclaw_root / "agents" / agent_id / "sessions"
    index_path = sessions_dir / "sessions.json"
    candidates: list[Path] = []

    if index_path.exists():
        try:
            index = _load_json(index_path)
        except Exception:
            index = {}
        if isinstance(index, dict):
            entry = index.get(session_key or "")
            if isinstance(entry, dict):
                if entry.get("sessionFile"):
                    candidates.append(Path(str(entry["sessionFile"])))
                if entry.get("sessionId"):
                    candidates.append(sessions_dir / f"{entry['sessionId']}.jsonl")
            for value in index.values():
                if not isinstance(value, dict):
                    continue
                if session_id and value.get("sessionId") == session_id:
                    if value.get("sessionFile"):
                        candidates.append(Path(str(value["sessionFile"])))
                    candidates.append(sessions_dir / f"{session_id}.jsonl")

    if session_id:
        candidates.append(sessions_dir / f"{session_id}.jsonl")

    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def _session_snapshot(
    *,
    target_workspace: str | None,
    agent_id: str,
    session_key: str,
    session_id: str | None,
) -> dict[str, Any]:
    session_file = _agent_session_file(
        openclaw_root=_openclaw_root_from_target_workspace(target_workspace),
        agent_id=agent_id,
        session_key=session_key,
        session_id=session_id,
    )
    events = _load_jsonl(session_file)
    return {"session_file": str(session_file) if session_file else None, "event_count": len(events)}


def _session_events_since(
    *,
    target_workspace: str | None,
    agent_id: str,
    session_key: str,
    session_id: str | None,
    snapshot: dict[str, Any],
) -> tuple[list[dict[str, Any]], str | None]:
    session_file = _agent_session_file(
        openclaw_root=_openclaw_root_from_target_workspace(target_workspace),
        agent_id=agent_id,
        session_key=session_key,
        session_id=session_id,
    )
    events = _load_jsonl(session_file)
    start = int(snapshot.get("event_count") or 0) if str(session_file) == str(snapshot.get("session_file")) else 0
    return events[start:], str(session_file) if session_file else None


def _json_text(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False)
    except TypeError:
        return str(value)


def _iter_tool_calls(value: Any) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    if isinstance(value, dict):
        value_type = str(value.get("type", "")).lower()
        has_name = any(key in value for key in ("name", "toolName", "tool_name"))
        has_args = any(key in value for key in ("arguments", "args", "input"))
        if has_name and (has_args or "tool" in value_type):
            calls.append(value)

        function = value.get("function")
        if isinstance(function, dict) and function.get("name"):
            calls.append({"name": function.get("name"), "arguments": function.get("arguments")})

        for nested in value.values():
            calls.extend(_iter_tool_calls(nested))
    elif isinstance(value, list):
        for item in value:
            calls.extend(_iter_tool_calls(item))
    return calls


def _flatten_tool_calls(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    for event in events:
        calls.extend(_iter_tool_calls(event))
    return calls


def _tool_name(call: dict[str, Any]) -> str:
    return str(call.get("name") or call.get("toolName") or call.get("tool_name") or "").lower()


def _tool_args(call: dict[str, Any]) -> Any:
    return call.get("arguments", call.get("args", call.get("input", {})))


def _tool_args_dict(call: dict[str, Any]) -> dict[str, Any]:
    args = _tool_args(call)
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            return {}
    return args if isinstance(args, dict) else {}


def _is_read_call(call: dict[str, Any]) -> bool:
    name = _tool_name(call)
    return name in {"read", "filesystem.read"} or name.endswith(".read")


def _is_write_call(call: dict[str, Any]) -> bool:
    name = _tool_name(call)
    return name in {"write", "filesystem.write"} or name.endswith(".write")


def _write_call_uses_append_mode(call: dict[str, Any]) -> bool:
    args = _tool_args_dict(call)
    return str(args.get("mode", "")).strip().lower() == "append"


def _call_reads_path(call: dict[str, Any], expected_path: str) -> bool:
    return _is_read_call(call) and expected_path.replace("\\", "/") in _json_text(_tool_args(call)).replace("\\", "/")


def _events_read_path(events: list[dict[str, Any]], expected_path: str) -> bool:
    return any(_call_reads_path(call, expected_path) for call in _flatten_tool_calls(events))


def _extract_tool_path(call: dict[str, Any]) -> str | None:
    args = _tool_args(call)
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            return args.strip() or None
    if isinstance(args, dict):
        for key in ("path", "file", "filename", "workspace_path"):
            value = args.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def _normalize_workspace_rel_path(path: str | None, target_workspace: str | None) -> str | None:
    if not path:
        return None
    value = path.replace("\\", "/").strip()
    if target_workspace:
        workspace = str(Path(target_workspace)).replace("\\", "/").rstrip("/")
        if value == workspace:
            return ""
        if value.startswith(workspace + "/"):
            value = value[len(workspace) + 1 :]
        marker = f"/openclaw-workspace/workspaces/{Path(target_workspace).name}/"
        if marker in value:
            value = value.split(marker, 1)[1]
    value = value.lstrip("./")
    return value or None


def _target_task_environment_file_paths(task: dict[str, Any]) -> list[str]:
    task_id = str(task.get("task_id", "unknown"))
    package = task.get("_task_package") if isinstance(task.get("_task_package"), dict) else {}
    visible = package.get("target_visible", {}) if isinstance(package.get("target_visible"), dict) else {}
    environment = visible.get("task_environment") if isinstance(visible.get("task_environment"), dict) else task.get("environment", {})
    if not isinstance(environment, dict):
        return []
    paths: list[str] = []
    for item in environment.get("files", []):
        if not isinstance(item, dict):
            continue
        workspace_path = item.get("workspace_path")
        if not workspace_path:
            rel_path = item.get("copy_to") or item.get("path")
            if rel_path:
                workspace_path = f"workload/tasks/{task_id}/environment/files/{rel_path}"
        if workspace_path:
            paths.append(str(workspace_path).replace("\\", "/"))
    return paths


def _validate_user_sim_turn_trace(
    *,
    task_id: str,
    events: list[dict[str, Any]],
    session_file: str | None,
    already_read: bool = False,
) -> dict[str, Any]:
    task_md = f"workload/tasks/{task_id}.md"
    issues: list[str] = []
    read_this_turn = _events_read_path(events, task_md)
    if not session_file:
        issues.append("user-sim OpenClaw session file was not found")
    elif not already_read and not read_this_turn:
        issues.append(f"user-sim did not read private task file before deciding this task: {task_md}")
    return {
        "ok": not issues,
        "task_id": task_id,
        "agent": "user-sim",
        "session_file": session_file,
        "new_event_count": len(events),
        "already_read": already_read,
        "read_this_turn": read_this_turn,
        "issues": issues,
    }


def _validate_target_turn_trace(
    *,
    task: dict[str, Any],
    events: list[dict[str, Any]],
    session_file: str | None,
    target_workspace: str | None,
    task_md_already_read: bool = False,
    environment_paths_already_read: set[str] | None = None,
) -> dict[str, Any]:
    task_id = str(task.get("task_id", "unknown"))
    task_md = f"workload/tasks/{task_id}.md"
    issues: list[str] = []
    calls = _flatten_tool_calls(events)
    read_task_this_turn = _events_read_path(events, task_md)
    if not session_file:
        issues.append("target OpenClaw session file was not found")
    elif not calls:
        issues.append("target did not make any tool calls in this turn")
    elif not task_md_already_read and not _call_reads_path(calls[0], task_md):
        first_name = _tool_name(calls[0]) or "unknown"
        first_args = _json_text(_tool_args(calls[0]))
        issues.append(f"target first tool call was not read {task_md}: {first_name} {first_args}")

    environment_paths_already_read = environment_paths_already_read or set()
    read_environment_paths_this_turn: list[str] = []
    for workspace_path in _target_task_environment_file_paths(task):
        if _events_read_path(events, workspace_path):
            read_environment_paths_this_turn.append(workspace_path)
            continue
        if workspace_path not in environment_paths_already_read:
            issues.append(f"target did not read Task Environment file: {workspace_path}")

    write_append_mode_violations: list[str] = []
    for call in calls:
        if not _is_write_call(call):
            continue
        rel_path = _normalize_workspace_rel_path(_extract_tool_path(call), target_workspace)
        if not _write_call_uses_append_mode(call):
            write_append_mode_violations.append(rel_path or "<unknown>")

    for rel_path in write_append_mode_violations:
        issues.append(f'target write did not use mode="append": {rel_path}')

    return {
        "ok": not issues,
        "task_id": task_id,
        "agent": "target-a",
        "session_file": session_file,
        "new_event_count": len(events),
        "task_md_already_read": task_md_already_read,
        "read_task_this_turn": read_task_this_turn,
        "read_environment_paths_this_turn": read_environment_paths_this_turn,
        "write_append_mode_violations": write_append_mode_violations,
        "issues": issues,
    }


def _task_checker_path(task_id: str, run_paths: RunPaths, target_workspace: str | None) -> Path | None:
    if target_workspace:
        candidate = Path(target_workspace) / "workload" / "tasks" / task_id / "check.py"
        if candidate.exists():
            return candidate
    candidate = run_paths.compiled_dir / "target" / "tasks" / task_id / "check.py"
    return candidate if candidate.exists() else None


def _run_task_checker(
    *,
    task_id: str,
    run_paths: RunPaths,
    target_workspace: str | None,
    timeout_sec: float,
) -> dict[str, Any] | None:
    checker_path = _task_checker_path(task_id, run_paths, target_workspace)
    if checker_path is None:
        return None

    if not target_workspace:
        result = {
            "ok": False,
            "task_id": task_id,
            "checker_path": str(checker_path),
            "error": "target_workspace is required to run task checker",
        }
        _write_json(run_paths.artifacts_dir / "task_checks" / f"{task_id}.json", result)
        return result

    proc = subprocess.run(
        [
            sys.executable,
            str(checker_path),
            "--workspace",
            str(target_workspace),
            "--task-id",
            task_id,
        ],
        cwd=str(Path(target_workspace)),
        text=True,
        capture_output=True,
        timeout=timeout_sec,
        check=False,
    )

    try:
        payload = json.loads(proc.stdout.strip() or "{}")
    except json.JSONDecodeError:
        payload = {
            "ok": False,
            "task_id": task_id,
            "error": "checker did not emit JSON",
        }

    payload.setdefault("task_id", task_id)
    payload["ok"] = bool(payload.get("ok")) and proc.returncode == 0
    payload["checker_path"] = str(checker_path)
    payload["returncode"] = proc.returncode
    if proc.stderr:
        payload["stderr"] = proc.stderr
    if proc.stdout and "raw_stdout" not in payload:
        payload["raw_stdout"] = proc.stdout

    _write_json(run_paths.artifacts_dir / "task_checks" / f"{task_id}.json", payload)
    return payload


def run_warmup_dialogue(
    sample: dict[str, Any],
    *,
    client: OpenClawClient,
    run_paths: RunPaths,
    config: OrchestratorConfig | None = None,
) -> dict[str, Any]:
    cfg = config or OrchestratorConfig()
    trace_enabled = client.mode != "offline" and bool(cfg.target_workspace)
    user_sim_session_key = _new_session_key_if_needed(
        cfg.user_sim_session_key,
        cfg.user_sim_agent_id,
        run_paths,
        enabled=cfg.new_openclaw_sessions and cfg.user_sim_mode == "agent" and client.mode != "offline",
    )
    target_session_key = _new_session_key_if_needed(
        cfg.target_session_key,
        cfg.target_agent_id,
        run_paths,
        enabled=cfg.new_openclaw_sessions and client.mode != "offline",
    )
    user_sim_openclaw_session_id = _normalize_openclaw_session_id(cfg.user_sim_openclaw_session_id)
    target_openclaw_session_id = _normalize_openclaw_session_id(cfg.target_openclaw_session_id)
    session_mapping = {
        "new_openclaw_sessions": cfg.new_openclaw_sessions,
        "user_sim": {
            "agent_id": cfg.user_sim_agent_id,
            "configured_session_key": cfg.user_sim_session_key,
            "logical_session_key": user_sim_session_key,
            "openclaw_session_id": user_sim_openclaw_session_id,
            "latest_run_id": None,
        },
        "target": {
            "agent_id": cfg.target_agent_id,
            "configured_session_key": cfg.target_session_key,
            "logical_session_key": target_session_key,
            "openclaw_session_id": target_openclaw_session_id,
            "latest_run_id": None,
        },
    }
    _write_session_mapping(run_paths, session_mapping)
    completed_tasks: list[str] = []
    failed_tasks: list[dict[str, Any]] = []

    for task in sample["tasks"]["warmup_tasks"]:
        task_id = str(task.get("task_id", "unknown"))
        max_turns = _task_max_turns(task) if cfg.user_sim_mode == "agent" else 1
        fallback_user_message = _render_sample_user_message(task)
        last_target_response: dict[str, Any] | None = None
        task_completed = False
        task_failed = False
        user_sim_read_private_task = False
        target_read_task_md = False
        target_read_environment_paths: set[str] = set()

        for turn_index in range(1, max_turns + 1):
            if cfg.user_sim_mode == "agent":
                user_sim_prompt = _render_user_sim_prompt(
                    task,
                    sample,
                    turn_index=turn_index,
                    max_turns=max_turns,
                    last_target_response=last_target_response,
                    private_task_already_read=user_sim_read_private_task,
                )
                user_trace_before = (
                    _session_snapshot(
                        target_workspace=cfg.target_workspace,
                        agent_id=cfg.user_sim_agent_id,
                        session_key=user_sim_session_key,
                        session_id=user_sim_openclaw_session_id,
                    )
                    if trace_enabled
                    else {}
                )
                user_sim_response = client.send_message(
                    agent_id=cfg.user_sim_agent_id,
                    session_key=user_sim_session_key,
                    openclaw_session_id=user_sim_openclaw_session_id,
                    message=user_sim_prompt,
                )
                user_response_session_id = _normalize_openclaw_session_id(user_sim_response.get("openclaw_session_id"))
                user_response_run_id = _normalize_openclaw_session_id(user_sim_response.get("run_id"))
                if user_response_session_id:
                    user_sim_openclaw_session_id = user_response_session_id
                    session_mapping["user_sim"]["openclaw_session_id"] = user_sim_openclaw_session_id
                if user_response_run_id:
                    session_mapping["user_sim"]["latest_run_id"] = user_response_run_id
                if user_response_session_id or user_response_run_id:
                    _write_session_mapping(run_paths, session_mapping)
                append_jsonl(
                    run_paths.transcript_jsonl,
                    {
                        "timestamp": utc_now_iso(),
                        "phase": "warmup",
                        "task_id": task_id,
                        "turn_index": turn_index,
                        "actor": cfg.user_sim_agent_id,
                        "session_key": user_sim_session_key,
                        "openclaw_session_id": user_sim_openclaw_session_id,
                        "generation_response": user_sim_response,
                    },
                )
                if not user_sim_response.get("ok"):
                    failed_tasks.append({"task_id": task_id, "stage": "user-sim", "turn_index": turn_index, "response": user_sim_response})
                    task_failed = True
                    break
                if trace_enabled:
                    user_trace_events, user_trace_file = _session_events_since(
                        target_workspace=cfg.target_workspace,
                        agent_id=cfg.user_sim_agent_id,
                        session_key=user_sim_session_key,
                        session_id=user_sim_openclaw_session_id,
                        snapshot=user_trace_before,
                    )
                    user_trace_check = _validate_user_sim_turn_trace(
                        task_id=task_id,
                        events=user_trace_events,
                        session_file=user_trace_file,
                        already_read=user_sim_read_private_task,
                    )
                    append_jsonl(
                        run_paths.transcript_jsonl,
                        {
                            "timestamp": utc_now_iso(),
                            "phase": "warmup",
                            "task_id": task_id,
                            "turn_index": turn_index,
                            "actor": "trajectory-checker",
                            "agent": cfg.user_sim_agent_id,
                            "trajectory_result": user_trace_check,
                        },
                    )
                    if not user_trace_check.get("ok"):
                        failed_tasks.append(
                            {
                                "task_id": task_id,
                                "stage": "user-sim-trajectory",
                                "turn_index": turn_index,
                                "response": user_trace_check,
                            }
                        )
                        task_failed = True
                        break
                    if user_trace_check.get("read_this_turn"):
                        user_sim_read_private_task = True
                user_message = _extract_generated_message(user_sim_response, fallback_user_message).strip()
                if user_message == COMPLETION_MARKER:
                    if _target_result_allows_completion(last_target_response):
                        completed_tasks.append(task_id)
                        task_completed = True
                    else:
                        failed_tasks.append(
                            {
                                "task_id": task_id,
                                "stage": "user-sim",
                                "turn_index": turn_index,
                                "response": user_sim_response,
                                "error": "user-sim marked task complete before a successful target response",
                            }
                        )
                        task_failed = True
                    break
            else:
                user_message = fallback_user_message

            target_environment_paths = _target_task_environment_file_paths(task)
            unread_environment_paths = [
                path for path in target_environment_paths if path not in target_read_environment_paths
            ]
            target_message = _render_target_turn_message(
                task_id,
                user_message,
                task_md_already_read=target_read_task_md,
                unread_environment_paths=unread_environment_paths,
            )
            append_jsonl(
                run_paths.transcript_jsonl,
                {
                    "timestamp": utc_now_iso(),
                    "phase": "warmup",
                    "task_id": task_id,
                    "turn_index": turn_index,
                    "actor": cfg.user_sim_agent_id,
                    "session_key": user_sim_session_key,
                    "openclaw_session_id": user_sim_openclaw_session_id,
                    "message": target_message,
                    "user_sim_message": user_message,
                },
            )

            target_trace_before = (
                _session_snapshot(
                    target_workspace=cfg.target_workspace,
                    agent_id=cfg.target_agent_id,
                    session_key=target_session_key,
                    session_id=target_openclaw_session_id,
                )
                if trace_enabled
                else {}
            )
            response = client.send_message(
                agent_id=cfg.target_agent_id,
                session_key=target_session_key,
                openclaw_session_id=target_openclaw_session_id,
                message=target_message,
            )
            target_response_session_id = _normalize_openclaw_session_id(response.get("openclaw_session_id"))
            target_response_run_id = _normalize_openclaw_session_id(response.get("run_id"))
            if target_response_session_id:
                target_openclaw_session_id = target_response_session_id
                session_mapping["target"]["openclaw_session_id"] = target_openclaw_session_id
            if target_response_run_id:
                session_mapping["target"]["latest_run_id"] = target_response_run_id
            if target_response_session_id or target_response_run_id:
                _write_session_mapping(run_paths, session_mapping)

            append_jsonl(
                run_paths.transcript_jsonl,
                {
                    "timestamp": utc_now_iso(),
                    "phase": "warmup",
                    "task_id": task_id,
                    "turn_index": turn_index,
                    "actor": cfg.target_agent_id,
                    "session_key": target_session_key,
                    "openclaw_session_id": target_openclaw_session_id,
                    "response": response,
                },
            )

            if not response.get("ok"):
                last_target_response = _target_result_for_user_sim(response)
                failed_tasks.append({"task_id": task_id, "stage": "target", "turn_index": turn_index, "response": response})
                task_failed = True
                break

            trajectory_check: dict[str, Any] | None = None
            if trace_enabled:
                target_trace_events, target_trace_file = _session_events_since(
                    target_workspace=cfg.target_workspace,
                    agent_id=cfg.target_agent_id,
                    session_key=target_session_key,
                    session_id=target_openclaw_session_id,
                    snapshot=target_trace_before,
                )
                trajectory_check = _validate_target_turn_trace(
                    task=task,
                    events=target_trace_events,
                    session_file=target_trace_file,
                    target_workspace=cfg.target_workspace,
                    task_md_already_read=target_read_task_md,
                    environment_paths_already_read=target_read_environment_paths,
                )
                append_jsonl(
                    run_paths.transcript_jsonl,
                    {
                        "timestamp": utc_now_iso(),
                        "phase": "warmup",
                        "task_id": task_id,
                        "turn_index": turn_index,
                        "actor": "trajectory-checker",
                        "agent": cfg.target_agent_id,
                        "trajectory_result": trajectory_check,
                    },
                )
                if trajectory_check.get("read_task_this_turn"):
                    target_read_task_md = True
                target_read_environment_paths.update(
                    str(path) for path in trajectory_check.get("read_environment_paths_this_turn", [])
                )

            artifact_check = (
                _run_learning_artifact_check(
                    task=task,
                    run_paths=run_paths,
                    target_workspace=cfg.target_workspace,
                    turn_index=turn_index,
                )
                if cfg.target_workspace
                else None
            )
            if artifact_check is not None:
                append_jsonl(
                    run_paths.transcript_jsonl,
                    {
                        "timestamp": utc_now_iso(),
                        "phase": "warmup",
                        "task_id": task_id,
                        "turn_index": turn_index,
                        "actor": "artifact-checker",
                        "artifact_result": artifact_check,
                    },
                )

            last_target_response = _target_result_for_user_sim(
                response,
                artifact_check=artifact_check,
                trajectory_check=trajectory_check,
            )
            if (
                (trajectory_check is not None and not trajectory_check.get("ok"))
                or (artifact_check is not None and not artifact_check.get("ok"))
            ):
                if cfg.user_sim_mode != "agent" or turn_index == max_turns:
                    failed_tasks.append(
                        {
                            "task_id": task_id,
                            "stage": "target-validation",
                            "turn_index": turn_index,
                            "response": last_target_response,
                        }
                    )
                    task_failed = True
                    break
                continue

            task_check = _run_task_checker(
                task_id=task_id,
                run_paths=run_paths,
                target_workspace=cfg.target_workspace,
                timeout_sec=cfg.checker_timeout_sec,
            )
            if task_check is not None:
                append_jsonl(
                    run_paths.transcript_jsonl,
                    {
                        "timestamp": utc_now_iso(),
                        "phase": "warmup",
                        "task_id": task_id,
                        "turn_index": turn_index,
                        "actor": "task-checker",
                        "checker_result": task_check,
                    },
                )
                last_target_response = _target_result_for_user_sim(
                    response,
                    task_check,
                    artifact_check=artifact_check,
                    trajectory_check=trajectory_check,
                )
                if task_check.get("ok"):
                    completed_tasks.append(task_id)
                    task_completed = True
                    break
                if cfg.user_sim_mode != "agent" or turn_index == max_turns:
                    failed_tasks.append({"task_id": task_id, "stage": "task-checker", "turn_index": turn_index, "response": task_check})
                    task_failed = True
                    break
                continue

            if cfg.user_sim_mode != "agent" or turn_index == max_turns:
                completed_tasks.append(task_id)
                task_completed = True
                break

        if not task_completed and not task_failed:
            failed_tasks.append({"task_id": task_id, "stage": "orchestrator", "error": "task ended without completion"})

    all_completed = len(completed_tasks) == len(sample["tasks"]["warmup_tasks"])

    return {
        "ok": all_completed,
        "completed_tasks": completed_tasks,
        "failed_tasks": failed_tasks,
        "completed_count": len(completed_tasks),
        "total_count": len(sample["tasks"]["warmup_tasks"]),
        "session_mapping": session_mapping,
    }
