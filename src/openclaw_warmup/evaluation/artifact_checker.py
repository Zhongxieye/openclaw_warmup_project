from __future__ import annotations

import json
from pathlib import Path
from typing import Any


COMPLETION_MARKER = "__OCWARMUP_TASK_COMPLETE__"


def _task_ids_with_checkers(compiled_target_tasks: Path) -> list[str]:
    if not compiled_target_tasks.exists():
        return []
    return sorted(path.parent.name for path in compiled_target_tasks.glob("*/check.py"))


def _first_existing(candidates: list[Path]) -> Path:
    for path in candidates:
        if path.exists():
            return path
    return candidates[0]


def _workspace_root_from_target(target_workspace: str | Path | None) -> Path | None:
    if not target_workspace:
        return None
    target = Path(target_workspace)
    return target.parent


def _check_task_checker_results(root: Path, task_ids: list[str]) -> tuple[dict[str, bool], list[str], dict[str, Any]]:
    checks: dict[str, bool] = {}
    issues: list[str] = []
    results: dict[str, Any] = {}

    for task_id in task_ids:
        result_path = root / "artifacts" / "task_checks" / f"{task_id}.json"
        exists_key = f"task_check:{task_id}:exists"
        ok_key = f"task_check:{task_id}:ok"
        checks[exists_key] = result_path.exists()
        if not result_path.exists():
            checks[ok_key] = False
            issues.append(f"missing task check result: {task_id}")
            continue

        payload = json.loads(result_path.read_text(encoding="utf-8"))
        results[task_id] = payload
        checks[ok_key] = bool(payload.get("ok"))
        if not checks[ok_key]:
            issues.append(f"task check failed: {task_id}")

    return checks, issues, results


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


def _openclaw_root_from_target_workspace(target_workspace: Path | None) -> Path | None:
    if target_workspace is None:
        return None
    if target_workspace.parent.name == "workspaces":
        return target_workspace.parent.parent
    return target_workspace.parent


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


def _agent_session_expected(mapping: dict[str, Any]) -> bool:
    return bool(mapping.get("latest_run_id") or mapping.get("openclaw_session_id"))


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


def _tool_call_reads_path(events: list[dict[str, Any]], expected_path: str) -> bool:
    expected = expected_path.replace("\\", "/")
    for event in events:
        for call in _iter_tool_calls(event):
            name = str(call.get("name") or call.get("toolName") or call.get("tool_name") or "").lower()
            if name not in {"read", "filesystem.read"} and not name.endswith(".read"):
                continue
            args = call.get("arguments", call.get("args", call.get("input", {})))
            if expected in _json_text(args).replace("\\", "/"):
                return True
    return False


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


def _is_write_call(call: dict[str, Any]) -> bool:
    name = _tool_name(call)
    return name in {"write", "filesystem.write"} or name.endswith(".write")


def _write_call_uses_append_mode(call: dict[str, Any]) -> bool:
    args = _tool_args_dict(call)
    return str(args.get("mode", "")).strip().lower() == "append"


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


def _normalize_workspace_rel_path(path: str | None, target_workspace: Path | None) -> str | None:
    if not path:
        return None
    value = path.replace("\\", "/").strip()
    if target_workspace is not None:
        workspace = str(target_workspace).replace("\\", "/").rstrip("/")
        if value == workspace:
            return ""
        if value.startswith(workspace + "/"):
            value = value[len(workspace) + 1 :]
        marker = f"/openclaw-workspace/workspaces/{target_workspace.name}/"
        if marker in value:
            value = value.split(marker, 1)[1]
    value = value.lstrip("./")
    return value or None


def _write_append_mode_violations(events: list[dict[str, Any]], target_workspace: Path | None) -> list[str]:
    violations: list[str] = []
    for call in _iter_tool_calls(events):
        if not _is_write_call(call):
            continue
        rel_path = _normalize_workspace_rel_path(_extract_tool_path(call), target_workspace)
        if not _write_call_uses_append_mode(call):
            violations.append(rel_path or "<unknown>")
    return violations


def _text_from_content(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        parts: list[str] = []
        for key in ("text", "content", "message", "output", "reply"):
            nested = value.get(key)
            if isinstance(nested, (str, dict, list)):
                text = _text_from_content(nested)
                if text:
                    parts.append(text)
        return "\n".join(parts).strip()
    if isinstance(value, list):
        parts = [_text_from_content(item) for item in value]
        return "\n".join(part for part in parts if part).strip()
    return ""


def _assistant_session_texts(events: list[dict[str, Any]]) -> list[str]:
    texts: list[str] = []
    for event in events:
        message = event.get("message") if isinstance(event.get("message"), dict) else event
        if not isinstance(message, dict):
            continue
        if str(message.get("role", "")).lower() != "assistant":
            continue
        text = _text_from_content(message.get("content"))
        if text:
            texts.append(text)
    return texts


def _transcript_has_completion_marker(events: list[dict[str, Any]], task_id: str) -> bool:
    for event in events:
        if str(event.get("task_id", "")) != task_id:
            continue
        if str(event.get("message", "")).strip() == COMPLETION_MARKER:
            return True
        generation_response = event.get("generation_response")
        if isinstance(generation_response, dict):
            if str(generation_response.get("message_text", "")).strip() == COMPLETION_MARKER:
                return True
            if str(generation_response.get("response_text", "")).strip() == COMPLETION_MARKER:
                return True
    return False


def _has_correction_round(events: list[dict[str, Any]], task_id: str) -> bool:
    for event in events:
        if str(event.get("task_id", "")) != task_id:
            continue
        try:
            turn_index = int(event.get("turn_index") or 0)
        except (TypeError, ValueError):
            turn_index = 0
        if turn_index <= 1:
            continue
        actor = str(event.get("actor", ""))
        if "user-sim" not in actor:
            continue
        message = str(event.get("message") or "").strip()
        if not message:
            generation_response = event.get("generation_response")
            if isinstance(generation_response, dict):
                message = str(generation_response.get("message_text") or "").strip()
        if message and message != COMPLETION_MARKER:
            return True
    return False


def _session_trajectory_checks(
    sample: dict[str, Any],
    run_dir: Path,
    target_workspace: Path | None,
) -> tuple[dict[str, bool], list[str], dict[str, Any]]:
    checks: dict[str, bool] = {}
    issues: list[str] = []
    details: dict[str, Any] = {"agents": {}, "tasks": []}
    mapping_path = run_dir / "artifacts" / "session_mapping.json"
    transcript_events = _load_jsonl(run_dir / "transcript.jsonl")
    openclaw_root = _openclaw_root_from_target_workspace(target_workspace)

    if not mapping_path.exists():
        checks["session_trajectory:mapping_available"] = False
        return checks, issues, details

    try:
        mapping = _load_json(mapping_path)
    except Exception as exc:
        checks["session_trajectory:mapping_available"] = False
        issues.append(f"invalid session_mapping.json: {exc}")
        return checks, issues, details

    checks["session_trajectory:mapping_available"] = True
    agent_events: dict[str, list[dict[str, Any]]] = {}
    for key, default_agent_id in (("user_sim", "user-sim"), ("target", "target-a")):
        info = mapping.get(key, {}) if isinstance(mapping.get(key), dict) else {}
        agent_id = str(info.get("agent_id") or default_agent_id)
        session_file = _agent_session_file(
            openclaw_root=openclaw_root,
            agent_id=agent_id,
            session_key=info.get("logical_session_key"),
            session_id=info.get("openclaw_session_id"),
        )
        events = _load_jsonl(session_file)
        expected = _agent_session_expected(info)
        available = bool(events)
        checks[f"session_trajectory:{key}:available"] = available
        details["agents"][key] = {
            "agent_id": agent_id,
            "expected": expected,
            "session_file": str(session_file) if session_file else None,
            "event_count": len(events),
        }
        if expected and not available:
            issues.append(f"missing OpenClaw session trajectory for {key}")
        agent_events[key] = events

    user_events = agent_events.get("user_sim", [])
    target_events = agent_events.get("target", [])
    user_mapping = mapping.get("user_sim", {}) if isinstance(mapping.get("user_sim"), dict) else {}
    target_mapping = mapping.get("target", {}) if isinstance(mapping.get("target"), dict) else {}
    require_user = bool(user_events) or _agent_session_expected(user_mapping)
    require_target = bool(target_events) or _agent_session_expected(target_mapping)
    user_texts = _assistant_session_texts(user_events)
    append_mode_violations = _write_append_mode_violations(target_events, target_workspace)
    checks["trajectory:target_writes_use_append_mode"] = not append_mode_violations
    details["target_write_append_mode_violations"] = append_mode_violations
    for rel_path in append_mode_violations:
        issues.append(f'target write did not use mode="append": {rel_path}')

    for task in sample.get("tasks", {}).get("warmup_tasks", []):
        if not isinstance(task, dict):
            continue
        task_id = str(task.get("task_id", "unknown"))
        task_md = f"workload/tasks/{task_id}.md"
        user_read = _tool_call_reads_path(user_events, task_md)
        target_read = _tool_call_reads_path(target_events, task_md)
        completion_marker = _transcript_has_completion_marker(transcript_events, task_id) or (
            user_read and any(text.strip() == COMPLETION_MARKER for text in user_texts)
        )
        correction_round = _has_correction_round(transcript_events, task_id)

        checks[f"trajectory:user_sim_read_private_task:{task_id}"] = user_read
        checks[f"trajectory:target_read_task_md:{task_id}"] = target_read
        checks[f"trajectory:completion_marker:{task_id}"] = completion_marker
        checks[f"trajectory:correction_round:{task_id}"] = correction_round
        details["tasks"].append(
            {
                "task_id": task_id,
                "user_sim_read_private_task": user_read,
                "target_read_task_md": target_read,
                "completion_marker": completion_marker,
                "correction_round": correction_round,
            }
        )

        if require_user and not user_read:
            issues.append(f"user-sim did not read private task file: {task_md}")
        if require_user and not completion_marker:
            issues.append(f"user-sim did not emit completion marker for task: {task_id}")
        if require_target and not target_read:
            issues.append(f"target did not read target task file: {task_md}")

    return checks, issues, details


def _learning_artifact_entries(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict):
        raw = value.get("learning_artifacts")
        if isinstance(raw, list):
            return [item for item in raw if isinstance(item, dict)]
    return []


def _artifact_specs_from_task_packages(path: Path, sample: dict[str, Any]) -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = []
    if path.exists():
        try:
            payload = _load_json(path)
        except Exception:
            payload = {}
        task_packages = payload.get("tasks", []) if isinstance(payload, dict) else []
        for task in task_packages:
            if not isinstance(task, dict):
                continue
            task_id = str(task.get("task_id", "unknown"))
            visible = task.get("target_visible", {}) if isinstance(task.get("target_visible"), dict) else {}
            artifacts = _learning_artifact_entries(visible.get("learning_artifacts") or visible.get("expected_artifacts"))
            for artifact in artifacts:
                if artifact.get("path") and artifact.get("should_cover"):
                    item = dict(artifact)
                    item["task_id"] = task_id
                    specs.append(item)

    if specs:
        return specs

    for task in sample.get("tasks", {}).get("warmup_tasks", []):
        if not isinstance(task, dict):
            continue
        task_id = str(task.get("task_id", "unknown"))
        for artifact in _learning_artifact_entries(task.get("learning_artifacts")):
            if artifact.get("path") and artifact.get("should_cover"):
                item = dict(artifact)
                item["task_id"] = task_id
                specs.append(item)
    return specs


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


def _artifact_coverage_checks(
    compiled_task_packages: Path,
    sample: dict[str, Any],
    target_workspace: Path | None,
) -> tuple[dict[str, bool], list[str], dict[str, Any]]:
    checks: dict[str, bool] = {}
    issues: list[str] = []
    specs = _artifact_specs_from_task_packages(compiled_task_packages, sample)
    details: dict[str, Any] = {"spec_count": len(specs), "artifacts": []}

    checks["artifact_coverage:has_should_cover_specs"] = bool(specs)
    if not specs:
        return checks, issues, details
    if target_workspace is None:
        checks["artifact_coverage:target_workspace_available"] = False
        issues.append("target workspace is required to check learning artifact should_cover content")
        return checks, issues, details

    checks["artifact_coverage:target_workspace_available"] = target_workspace.exists()
    if not target_workspace.exists():
        issues.append(f"target workspace does not exist: {target_workspace}")
        return checks, issues, details

    for index, spec in enumerate(specs, start=1):
        rel_path = str(spec.get("path") or "").strip()
        task_id = str(spec.get("task_id", "unknown"))
        path = target_workspace / rel_path
        key_prefix = f"artifact_coverage:{task_id}:{index}:{rel_path}"
        exists = path.exists() and path.is_file()
        checks[f"{key_prefix}:exists"] = exists
        result: dict[str, Any] = {
            "task_id": task_id,
            "path": rel_path,
            "exists": exists,
            "ok": False,
            "missing_should_cover": [],
        }
        if not exists:
            issues.append(f"missing learning artifact for should_cover check: {rel_path}")
            details["artifacts"].append(result)
            checks[f"{key_prefix}:covers_should_cover"] = False
            continue

        text = path.read_text(encoding="utf-8", errors="replace")
        missing = [str(term) for term in spec.get("should_cover", []) if not _term_covered(text, str(term))]
        result["missing_should_cover"] = missing
        result["ok"] = not missing
        checks[f"{key_prefix}:covers_should_cover"] = not missing
        if missing:
            issues.append(f"learning artifact missing should_cover terms in {rel_path}: {missing}")
        details["artifacts"].append(result)

    details["ok"] = all(item.get("ok") for item in details["artifacts"])
    return checks, issues, details


def check_run_artifacts(
    sample: dict[str, Any],
    run_dir: str | Path,
    target_workspace: str | Path | None = None,
) -> dict[str, Any]:
    root = Path(run_dir)
    transcript = root / "transcript.jsonl"
    workspace_root = _workspace_root_from_target(target_workspace)
    target_workspace_path = Path(target_workspace) if target_workspace else None

    compiled_contracts = _first_existing(
        [
            root / "compiled" / "task_contracts.json",
            *( [workspace_root / "user-sim" / "contracts" / "task_contracts.json"] if workspace_root else [] ),
        ]
    )
    compiled_task_packages = _first_existing(
        [
            root / "compiled" / "task_packages.json",
            *( [workspace_root / "user-sim" / "contracts" / "task_packages.json"] if workspace_root else [] ),
        ]
    )
    compiled_target_workload = _first_existing(
        [
            root / "compiled" / "target_workload.md",
            *( [target_workspace_path / "workload" / "target_workload.md"] if target_workspace_path else [] ),
        ]
    )
    compiled_target_tasks = _first_existing(
        [
            root / "compiled" / "target" / "tasks",
            *( [target_workspace_path / "workload" / "tasks"] if target_workspace_path else [] ),
        ]
    )
    session_mapping = root / "artifacts" / "session_mapping.json"
    workload_source = root / "artifacts" / "workload_source.json"

    issues: list[str] = []
    checks: dict[str, bool] = {
        "transcript_exists": transcript.exists(),
        "contracts_exists": compiled_contracts.exists(),
        "task_packages_exists": compiled_task_packages.exists(),
        "target_workload_exists": compiled_target_workload.exists(),
        "session_mapping_exists": session_mapping.exists(),
        "workload_source_exists": workload_source.exists(),
    }

    if not checks["transcript_exists"]:
        issues.append("missing transcript.jsonl")
    if not checks["contracts_exists"]:
        issues.append("missing task_contracts.json in run compiled/ or prepared workspace")
    if not checks["task_packages_exists"]:
        issues.append("missing task_packages.json in run compiled/ or prepared workspace")
    if not checks["target_workload_exists"]:
        issues.append("missing target_workload.md in run compiled/ or target workspace")
    if not checks["session_mapping_exists"]:
        issues.append("missing artifacts/session_mapping.json")

    contract_count = 0
    if compiled_contracts.exists():
        payload = json.loads(compiled_contracts.read_text(encoding="utf-8"))
        contract_count = len(payload.get("contracts", []))

    expected_total = len(sample["tasks"]["warmup_tasks"]) + len(sample["tasks"]["heldout_test_tasks"])
    checks["contract_count_matches_expected"] = contract_count == expected_total
    if contract_count != expected_total:
        issues.append(f"contract count mismatch: got {contract_count}, expected {expected_total}")

    task_package_count = 0
    if compiled_task_packages.exists():
        payload = json.loads(compiled_task_packages.read_text(encoding="utf-8"))
        task_package_count = len(payload.get("tasks", []))
    expected_warmup_total = len(sample["tasks"]["warmup_tasks"])
    checks["task_package_count_matches_warmup"] = task_package_count == expected_warmup_total
    if task_package_count != expected_warmup_total:
        issues.append(f"task package count mismatch: got {task_package_count}, expected {expected_warmup_total}")

    if compiled_target_workload.exists():
        target_workload_text = compiled_target_workload.read_text(encoding="utf-8", errors="replace")
        leaked_heldout = [
            str(task.get("task_id"))
            for task in sample["tasks"].get("heldout_test_tasks", [])
            if str(task.get("task_id")) and str(task.get("task_id")) in target_workload_text
        ]
        checks["target_workload_excludes_heldout"] = not leaked_heldout
        if leaked_heldout:
            issues.append(f"target workload leaks held-out tasks: {leaked_heldout}")

    task_ids_with_checkers = _task_ids_with_checkers(compiled_target_tasks)
    task_check_checks, task_check_issues, task_check_results = _check_task_checker_results(root, task_ids_with_checkers)
    checks.update(task_check_checks)
    issues.extend(task_check_issues)

    trajectory_checks, trajectory_issues, trajectory_details = _session_trajectory_checks(sample, root, target_workspace_path)
    checks.update(trajectory_checks)
    issues.extend(trajectory_issues)

    coverage_checks, coverage_issues, coverage_details = _artifact_coverage_checks(
        compiled_task_packages,
        sample,
        target_workspace_path,
    )
    checks.update(coverage_checks)
    issues.extend(coverage_issues)

    coverage_failed_task_ids = {
        str(item.get("task_id"))
        for item in coverage_details.get("artifacts", [])
        if isinstance(item, dict) and not item.get("ok")
    }
    for task in trajectory_details.get("tasks", []):
        if not isinstance(task, dict):
            continue
        task_id = str(task.get("task_id"))
        if task_id in coverage_failed_task_ids and not task.get("correction_round"):
            checks[f"trajectory:correction_round_when_artifact_missing:{task_id}"] = False
            issues.append(f"task has missing artifact coverage but no correction round: {task_id}")
        elif task_id in coverage_failed_task_ids:
            checks[f"trajectory:correction_round_when_artifact_missing:{task_id}"] = True

    return {
        "ok": not issues,
        "checks": checks,
        "issues": issues,
        "contract_count": contract_count,
        "expected_contract_count": expected_total,
        "task_package_count": task_package_count,
        "expected_task_package_count": expected_warmup_total,
        "target_workspace": str(target_workspace) if target_workspace else None,
        "artifact_sources": {
            "contracts": str(compiled_contracts),
            "task_packages": str(compiled_task_packages),
            "target_workload": str(compiled_target_workload),
            "target_tasks": str(compiled_target_tasks),
        },
        "task_ids_with_checkers": task_ids_with_checkers,
        "task_check_results": task_check_results,
        "session_trajectory": trajectory_details,
        "artifact_coverage": coverage_details,
        "learning_artifact_policy": "checked_should_cover",
    }
