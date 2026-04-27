from pathlib import Path
import json
import re
from unittest.mock import patch

from openclaw_warmup.cli import load_dialogue_plan_from_workspace, sync_workload_bundle_to_workspace
from openclaw_warmup.compiler.sample_loader import load_sample
from openclaw_warmup.compiler.workload_compiler import compile_workload_bundle, write_workload_bundle
from openclaw_warmup.evaluation.artifact_checker import check_run_artifacts
from openclaw_warmup.runtime.dialogue_orchestrator import (
    OrchestratorConfig,
    _render_target_turn_message,
    _render_user_sim_prompt,
    _validate_target_turn_trace,
    _validate_user_sim_turn_trace,
    run_warmup_dialogue,
)
from openclaw_warmup.runtime.openclaw_client import OpenClawClient, OpenClawClientConfig
from openclaw_warmup.runtime.session_manager import create_run_paths


def _proc(stdout: str, returncode: int = 0, stderr: str = ""):
    return type("Proc", (), {"returncode": returncode, "stdout": stdout, "stderr": stderr})()


def _write_should_cover_artifacts(sample: dict, target_workspace: Path) -> None:
    by_path: dict[str, list[str]] = {}
    for task in sample.get("tasks", {}).get("warmup_tasks", []):
        if not isinstance(task, dict):
            continue
        for artifact in task.get("learning_artifacts", []):
            if not isinstance(artifact, dict) or not artifact.get("path"):
                continue
            terms = by_path.setdefault(str(artifact["path"]), [])
            for term in artifact.get("should_cover", []):
                text = str(term)
                terms.append(text)
                if "/" in text:
                    terms.extend(part.strip() for part in text.split("/") if part.strip())

    for rel_path, terms in by_path.items():
        path = target_workspace / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(terms) + "\n", encoding="utf-8")


def test_orchestrator_offline_runs(tmp_path: Path) -> None:
    sample_path = Path(__file__).resolve().parents[1] / "inputs" / "openclaw_research_workflow_sample.json"
    sample = load_sample(sample_path)

    run_paths = create_run_paths(tmp_path / "run")
    client = OpenClawClient(OpenClawClientConfig(), mode="offline")

    result = run_warmup_dialogue(sample, client=client, run_paths=run_paths)

    assert result["ok"] is True
    assert result["completed_count"] == len(sample["tasks"]["warmup_tasks"])
    assert run_paths.transcript_jsonl.exists()
    mapping_path = run_paths.artifacts_dir / "session_mapping.json"
    assert mapping_path.exists()
    mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
    assert mapping["target"]["logical_session_key"] == "agent:target-a:main"
    assert "openclaw_session_id" in mapping["target"]


def test_orchestrator_online_defaults_to_fresh_target_session(tmp_path: Path) -> None:
    sample = {
        "tasks": {
            "warmup_tasks": [
                {
                    "task_id": "W1",
                    "simulated_user_message": "ping",
                }
            ]
        }
    }
    run_paths = create_run_paths(tmp_path / "run")
    client = OpenClawClient(
        OpenClawClientConfig(
            transport="websocket",
            openclaw_bin="openclaw-test",
            timeout_sec=10,
        ),
        mode="online",
    )

    with patch("openclaw_warmup.runtime.openclaw_client.subprocess.run") as run:
        run.side_effect = [
            _proc('{"ok":true,"sessionId":"11111111-1111-1111-1111-111111111111"}'),
            _proc('{"runId":"22222222-2222-2222-2222-222222222222","status":"started"}'),
            _proc('{"runId":"22222222-2222-2222-2222-222222222222","status":"completed"}'),
            _proc(
                json.dumps(
                    {
                        "messages": [
                            {
                                "role": "assistant",
                                "content": [{"type": "text", "text": "final target reply"}],
                            }
                        ]
                    }
                )
            ),
        ]

        result = run_warmup_dialogue(sample, client=client, run_paths=run_paths)

    assert result["ok"] is True
    assert run.call_count == 4
    create_cmd = run.call_args_list[0].args[0]
    send_cmd = run.call_args_list[1].args[0]
    wait_cmd = run.call_args_list[2].args[0]
    history_cmd = run.call_args_list[3].args[0]
    assert create_cmd[:4] == ["openclaw-test", "gateway", "call", "sessions.create"]
    assert send_cmd[:4] == ["openclaw-test", "gateway", "call", "sessions.send"]
    assert wait_cmd[:4] == ["openclaw-test", "gateway", "call", "agent.wait"]
    assert history_cmd[:4] == ["openclaw-test", "gateway", "call", "chat.history"]
    create_params = json.loads(create_cmd[create_cmd.index("--params") + 1])
    assert re.match(r"^agent:target-a:warmup:run:[0-9a-f]{8}$", create_params["key"])
    assert "--session-id" not in create_cmd

    mapping = json.loads((run_paths.artifacts_dir / "session_mapping.json").read_text(encoding="utf-8"))
    assert mapping["new_openclaw_sessions"] is True
    assert re.match(r"^agent:target-a:warmup:run:[0-9a-f]{8}$", mapping["target"]["logical_session_key"])
    assert mapping["target"]["openclaw_session_id"] == "11111111-1111-1111-1111-111111111111"
    assert mapping["target"]["latest_run_id"] == "22222222-2222-2222-2222-222222222222"


def test_orchestrator_can_reuse_default_openclaw_session_when_requested(tmp_path: Path) -> None:
    sample = {
        "tasks": {
            "warmup_tasks": [
                {
                    "task_id": "W1",
                    "simulated_user_message": "ping",
                }
            ]
        }
    }
    run_paths = create_run_paths(tmp_path / "run")
    client = OpenClawClient(
        OpenClawClientConfig(
            transport="websocket",
            openclaw_bin="openclaw-test",
            timeout_sec=10,
        ),
        mode="online",
    )

    with patch("openclaw_warmup.runtime.openclaw_client.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = '{"ok":true}'
        run.return_value.stderr = ""

        result = run_warmup_dialogue(
            sample,
            client=client,
            run_paths=run_paths,
            config=OrchestratorConfig(new_openclaw_sessions=False),
        )

    assert result["ok"] is True
    create_cmd = run.call_args_list[0].args[0]
    create_params = json.loads(create_cmd[create_cmd.index("--params") + 1])
    assert create_params["key"] == "agent:target-a:main"
    assert "--session-id" not in create_cmd


def test_orchestrator_runs_task_checker_after_target_response(tmp_path: Path) -> None:
    sample_path = Path(__file__).resolve().parents[1] / "inputs" / "openclaw_research_workflow_sample.json"
    sample = load_sample(sample_path)
    sample["tasks"]["warmup_tasks"] = [sample["tasks"]["warmup_tasks"][0]]

    run_paths = create_run_paths(tmp_path / "run")
    target_workspace = tmp_path / "target_workspace"
    checker_dir = target_workspace / "workload" / "tasks" / "W1_preference_memory"
    checker_dir.mkdir(parents=True)
    _write_should_cover_artifacts(sample, target_workspace)
    (checker_dir / "check.py").write_text(
        "import argparse, json\n"
        "parser = argparse.ArgumentParser()\n"
        "parser.add_argument('--workspace', required=True)\n"
        "parser.add_argument('--task-id', required=True)\n"
        "args = parser.parse_args()\n"
        "print(json.dumps({'ok': True, 'task_id': args.task_id}))\n",
        encoding="utf-8",
    )

    client = OpenClawClient(OpenClawClientConfig(), mode="offline")
    result = run_warmup_dialogue(
        sample,
        client=client,
        run_paths=run_paths,
        config=OrchestratorConfig(target_workspace=str(target_workspace)),
    )

    assert result["ok"] is True
    check_result = json.loads((run_paths.artifacts_dir / "task_checks" / "W1_preference_memory.json").read_text(encoding="utf-8"))
    assert check_result["ok"] is True


def test_decoupled_run_and_eval_use_workspace_workload(tmp_path: Path) -> None:
    sample_path = Path(__file__).resolve().parents[1] / "inputs" / "openclaw_research_workflow_sample.json"
    sample = load_sample(sample_path)
    compiled = tmp_path / "prepared" / "compiled"
    workspace_root = tmp_path / "workspaces"

    write_workload_bundle(compile_workload_bundle(sample), compiled)
    sync_workload_bundle_to_workspace(compiled, workspace_root)
    _write_should_cover_artifacts(sample, workspace_root / "target-a")

    run_paths = create_run_paths(tmp_path / "run")
    plan = load_dialogue_plan_from_workspace(workspace_root)
    client = OpenClawClient(OpenClawClientConfig(), mode="offline")

    result = run_warmup_dialogue(
        plan,
        client=client,
        run_paths=run_paths,
        config=OrchestratorConfig(target_workspace=str(workspace_root / "target-a")),
    )

    assert result["ok"] is True
    checks = check_run_artifacts(sample, run_paths.run_dir, target_workspace=workspace_root / "target-a")
    assert checks["ok"] is True
    assert checks["artifact_sources"]["task_packages"].endswith("user-sim/contracts/task_packages.json")


def test_websocket_transport_uses_gateway_session_rpc() -> None:
    client = OpenClawClient(
        OpenClawClientConfig(
            transport="websocket",
            openclaw_bin="openclaw-test",
            timeout_sec=10,
        ),
        mode="online",
    )

    with patch("openclaw_warmup.runtime.openclaw_client.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = '{"ok":true}'
        run.return_value.stderr = ""

        result = client.send_message(
            agent_id="target-a",
            session_key="agent:target-a:main",
            message="ping",
        )

    assert result["ok"] is True
    assert run.call_count == 2
    create_cmd = run.call_args_list[0].args[0]
    send_cmd = run.call_args_list[1].args[0]
    assert create_cmd[:4] == ["openclaw-test", "gateway", "call", "sessions.create"]
    assert send_cmd[:4] == ["openclaw-test", "gateway", "call", "sessions.send"]
    create_params = json.loads(create_cmd[create_cmd.index("--params") + 1])
    send_params = json.loads(send_cmd[send_cmd.index("--params") + 1])
    assert create_params == {"key": "agent:target-a:main", "agentId": "target-a"}
    assert send_params["key"] == "agent:target-a:main"
    assert send_params["message"] == "ping"
    assert "--expect-final" in send_cmd
    assert "--session-id" not in create_cmd
    assert "--session-id" not in send_cmd


def test_websocket_transport_reports_sessions_create_failure() -> None:
    client = OpenClawClient(
        OpenClawClientConfig(
            transport="websocket",
            openclaw_bin="openclaw-test",
            timeout_sec=10,
        ),
        mode="online",
    )

    with patch("openclaw_warmup.runtime.openclaw_client.subprocess.run") as run:
        run.return_value.returncode = 1
        run.return_value.stdout = ""
        run.return_value.stderr = "create failed"

        result = client.send_message(
            agent_id="target-a",
            session_key="agent:target-a:main",
            message="ping",
        )

    assert result["ok"] is False
    assert result["stage"] == "websocket.sessions.create"
    assert run.call_count == 1


def test_websocket_transport_extracts_openclaw_payload_text_before_run_id() -> None:
    client = OpenClawClient(
        OpenClawClientConfig(
            transport="websocket",
            openclaw_bin="openclaw-test",
            timeout_sec=10,
        ),
        mode="online",
    )

    with patch("openclaw_warmup.runtime.openclaw_client.subprocess.run") as run:
        run.side_effect = [
            type("Proc", (), {"returncode": 0, "stdout": '{"ok":true,"sessionId":"22222222-2222-2222-2222-222222222222"}', "stderr": ""})(),
            type(
                "Proc",
                (),
                {
                    "returncode": 0,
                    "stdout": json.dumps(
                        {
                            "runId": "11111111-1111-1111-1111-111111111111",
                            "status": "ok",
                            "result": {
                                "payloads": [
                                    {
                                        "text": "agent reply text",
                                        "mediaUrl": None,
                                    }
                                ]
                            },
                        }
                    ),
                    "stderr": "",
                },
            )(),
        ]

        result = client.send_message(
            agent_id="target-a",
            session_key="agent:target-a:main",
            message="ping",
        )

    assert result["ok"] is True
    assert result["message_text"] == "agent reply text"
    assert result["openclaw_session_id"] == "22222222-2222-2222-2222-222222222222"
    assert result["run_id"] == "11111111-1111-1111-1111-111111111111"


def test_websocket_transport_keeps_run_id_separate_from_session_id() -> None:
    client = OpenClawClient(
        OpenClawClientConfig(
            transport="websocket",
            openclaw_bin="openclaw-test",
            timeout_sec=10,
        ),
        mode="online",
    )

    with patch("openclaw_warmup.runtime.openclaw_client.subprocess.run") as run:
        run.side_effect = [
            _proc('{"ok":true,"sessionId":"22222222-2222-2222-2222-222222222222"}'),
            _proc(
                json.dumps(
                    {
                        "runId": "11111111-1111-1111-1111-111111111111",
                        "status": "started",
                        "messageSeq": 1,
                    }
                )
            ),
            _proc('{"runId":"11111111-1111-1111-1111-111111111111","status":"completed"}'),
            _proc(
                json.dumps(
                    {
                        "messages": [
                            {
                                "role": "assistant",
                                "content": [{"type": "text", "text": "final assistant text"}],
                            }
                        ]
                    }
                )
            ),
        ]

        result = client.send_message(
            agent_id="target-a",
            session_key="agent:target-a:main",
            message="ping",
        )

    assert result["ok"] is True
    assert run.call_count == 4
    assert result["openclaw_session_id"] == "22222222-2222-2222-2222-222222222222"
    assert result["run_id"] == "11111111-1111-1111-1111-111111111111"
    assert result["message_text"] == "final assistant text"


def test_websocket_transport_reports_agent_wait_timeout() -> None:
    client = OpenClawClient(
        OpenClawClientConfig(
            transport="websocket",
            openclaw_bin="openclaw-test",
            timeout_sec=10,
        ),
        mode="online",
    )

    with patch("openclaw_warmup.runtime.openclaw_client.subprocess.run") as run:
        run.side_effect = [
            _proc('{"ok":true,"sessionId":"22222222-2222-2222-2222-222222222222"}'),
            _proc('{"runId":"11111111-1111-1111-1111-111111111111","status":"started"}'),
            _proc('{"runId":"11111111-1111-1111-1111-111111111111","status":"timeout"}'),
        ]

        result = client.send_message(
            agent_id="target-a",
            session_key="agent:target-a:main",
            message="ping",
        )

    assert result["ok"] is False
    assert result["stage"] == "websocket.agent.wait"
    assert run.call_count == 3


def test_user_sim_prompt_requires_private_task_instead_of_suggested_draft() -> None:
    prompt = _render_user_sim_prompt(
        {
            "task_id": "W1",
            "simulated_user_message": "old draft",
        },
        {"user_profile": {"user_id": "u1", "role": "researcher"}},
        turn_index=2,
        max_turns=3,
        last_target_response={"ok": True, "final_assistant_text": "target final reply"},
    )

    assert "建议消息草稿" not in prompt
    assert "Target-Facing Seed Message" not in prompt
    assert "old draft" not in prompt
    assert "第一步必须调用 read" in prompt
    assert "private_task_file: workload/tasks/W1.md" in prompt
    assert "__OCWARMUP_TASK_COMPLETE__" in prompt
    assert "缺什么" in prompt
    assert "target final reply" in prompt

    later_prompt = _render_user_sim_prompt(
        {"task_id": "W1"},
        {"user_profile": {"user_id": "u1", "role": "researcher"}},
        turn_index=3,
        max_turns=3,
        private_task_already_read=True,
    )
    assert "已经成功读取过 private_task_file" in later_prompt
    assert "第一步必须调用 read" not in later_prompt


def test_target_turn_message_wraps_agent_generated_user_message() -> None:
    message = _render_target_turn_message("W1", "请记住我的偏好")

    assert "请记住我的偏好" in message
    assert "workload/tasks/W1.md" in message
    assert "第一工具调用必须读取" in message
    assert "workspace_path" in message
    assert 'mode: "append"' in message
    assert "read 旧文件再 merge/write" not in message


def test_target_trace_rejects_write_before_task_read_and_missing_append_mode() -> None:
    events = [
        {
            "type": "message",
            "message": {
                "role": "assistant",
                "content": [
                    {
                        "type": "toolCall",
                        "name": "write",
                        "arguments": {"path": "MEMORY.md", "content": "new"},
                    }
                ],
            },
        }
    ]

    check = _validate_target_turn_trace(
        task={"task_id": "W1"},
        events=events,
        session_file="/tmp/session.jsonl",
        target_workspace=None,
    )

    assert check["ok"] is False
    assert any("first tool call" in issue for issue in check["issues"])
    assert any('mode="append": MEMORY.md' in issue for issue in check["issues"])


def test_target_trace_allows_later_turn_after_task_md_was_read() -> None:
    events = [
        {
            "type": "message",
            "message": {
                "role": "assistant",
                "content": [
                    {
                        "type": "toolCall",
                        "name": "write",
                        "arguments": {"path": "MEMORY.md", "content": "appended", "mode": "append"},
                    },
                ],
            },
        }
    ]

    check = _validate_target_turn_trace(
        task={"task_id": "W1"},
        events=events,
        session_file="/tmp/session.jsonl",
        target_workspace=None,
        task_md_already_read=True,
    )

    assert check["ok"] is True
    assert check["read_task_this_turn"] is False


def test_target_trace_still_rejects_no_tool_calls_after_task_md_was_read() -> None:
    check = _validate_target_turn_trace(
        task={"task_id": "W1"},
        events=[{"type": "message", "message": {"role": "assistant", "content": [{"type": "text", "text": "done"}]}}],
        session_file="/tmp/session.jsonl",
        target_workspace=None,
        task_md_already_read=True,
    )

    assert check["ok"] is False
    assert any("did not make any tool calls" in issue for issue in check["issues"])


def test_user_sim_trace_allows_later_turn_after_private_task_was_read() -> None:
    completion_events = [
        {
            "type": "message",
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": "__OCWARMUP_TASK_COMPLETE__"}],
            },
        }
    ]

    first_check = _validate_user_sim_turn_trace(
        task_id="W1",
        events=completion_events,
        session_file="/tmp/session.jsonl",
        already_read=False,
    )
    later_check = _validate_user_sim_turn_trace(
        task_id="W1",
        events=completion_events,
        session_file="/tmp/session.jsonl",
        already_read=True,
    )

    assert first_check["ok"] is False
    assert later_check["ok"] is True
    assert later_check["read_this_turn"] is False


def test_evaluator_checks_session_trajectory_and_should_cover(tmp_path: Path) -> None:
    sample = {
        "tasks": {
            "warmup_tasks": [
                {
                    "task_id": "W1",
                    "learning_artifacts": [
                        {
                            "path": "MEMORY.md",
                            "should_cover": ["alpha", "beta"],
                        }
                    ],
                }
            ],
            "heldout_test_tasks": [],
        }
    }
    run_paths = create_run_paths(tmp_path / "run")
    run_paths.compiled_dir.mkdir(parents=True, exist_ok=True)
    (run_paths.compiled_dir / "task_contracts.json").write_text(
        json.dumps({"contracts": [{"task_id": "W1"}]}),
        encoding="utf-8",
    )
    (run_paths.compiled_dir / "task_packages.json").write_text(
        json.dumps(
            {
                "tasks": [
                    {
                        "task_id": "W1",
                        "target_visible": {
                            "learning_artifacts": {
                                "learning_artifacts": [
                                    {
                                        "path": "MEMORY.md",
                                        "should_cover": ["alpha", "beta"],
                                    }
                                ]
                            }
                        },
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (run_paths.compiled_dir / "target_workload.md").write_text("W1\n", encoding="utf-8")

    openclaw_root = tmp_path / "openclaw-workspace"
    target_workspace = openclaw_root / "workspaces" / "target-a"
    target_workspace.mkdir(parents=True)
    (target_workspace / "MEMORY.md").write_text("alpha\nbeta\n", encoding="utf-8")

    user_session_id = "33333333-3333-3333-3333-333333333333"
    target_session_id = "44444444-4444-4444-4444-444444444444"
    user_session_file = openclaw_root / "agents" / "user-sim" / "sessions" / f"{user_session_id}.jsonl"
    target_session_file = openclaw_root / "agents" / "target-a" / "sessions" / f"{target_session_id}.jsonl"
    user_session_file.parent.mkdir(parents=True)
    target_session_file.parent.mkdir(parents=True)
    (user_session_file.parent / "sessions.json").write_text(
        json.dumps(
            {
                "agent:user-sim:test": {
                    "sessionId": user_session_id,
                    "sessionFile": str(user_session_file),
                }
            }
        ),
        encoding="utf-8",
    )
    (target_session_file.parent / "sessions.json").write_text(
        json.dumps(
            {
                "agent:target-a:test": {
                    "sessionId": target_session_id,
                    "sessionFile": str(target_session_file),
                }
            }
        ),
        encoding="utf-8",
    )
    user_session_file.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "type": "message",
                        "message": {
                            "role": "assistant",
                            "content": [
                                {
                                    "type": "toolCall",
                                    "name": "read",
                                    "arguments": {"path": "workload/tasks/W1.md"},
                                }
                            ],
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "message",
                        "message": {
                            "role": "assistant",
                            "content": [{"type": "text", "text": "__OCWARMUP_TASK_COMPLETE__"}],
                        },
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    target_session_file.write_text(
        json.dumps(
            {
                "type": "message",
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "type": "toolCall",
                            "name": "read",
                            "arguments": {"path": "workload/tasks/W1.md"},
                        },
                        {
                            "type": "toolCall",
                            "name": "write",
                            "arguments": {"path": "MEMORY.md", "content": "alpha\nbeta\n", "mode": "append"},
                        }
                    ],
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (run_paths.artifacts_dir / "session_mapping.json").write_text(
        json.dumps(
            {
                "user_sim": {
                    "agent_id": "user-sim",
                    "logical_session_key": "agent:user-sim:test",
                    "openclaw_session_id": user_session_id,
                    "latest_run_id": "55555555-5555-5555-5555-555555555555",
                },
                "target": {
                    "agent_id": "target-a",
                    "logical_session_key": "agent:target-a:test",
                    "openclaw_session_id": target_session_id,
                    "latest_run_id": "66666666-6666-6666-6666-666666666666",
                },
            }
        ),
        encoding="utf-8",
    )
    run_paths.transcript_jsonl.write_text(
        json.dumps(
            {
                "task_id": "W1",
                "turn_index": 2,
                "actor": "user-sim",
                "message": "__OCWARMUP_TASK_COMPLETE__",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    checks = check_run_artifacts(sample, run_paths.run_dir, target_workspace=target_workspace)

    assert checks["ok"] is True
    assert checks["checks"]["trajectory:user_sim_read_private_task:W1"] is True
    assert checks["checks"]["trajectory:target_read_task_md:W1"] is True
    assert checks["checks"]["trajectory:target_writes_use_append_mode"] is True
    assert checks["checks"]["trajectory:completion_marker:W1"] is True
    assert checks["artifact_coverage"]["artifacts"][0]["ok"] is True
