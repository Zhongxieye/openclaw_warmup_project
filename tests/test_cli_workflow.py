import json
from pathlib import Path

from openclaw_warmup.cli import cleanup_dialogue_artifacts, load_dialogue_plan_from_workspace, sync_workload_bundle_to_workspace
from openclaw_warmup.compiler.sample_loader import load_sample
from openclaw_warmup.compiler.workload_compiler import compile_workload_bundle, write_workload_bundle


def test_sync_workload_overwrites_same_named_files(tmp_path: Path) -> None:
    sample_path = Path(__file__).resolve().parents[1] / "inputs" / "openclaw_research_workflow_sample.json"
    sample = load_sample(sample_path)
    compiled = tmp_path / "compiled"
    workspace_root = tmp_path / "workspaces"

    write_workload_bundle(compile_workload_bundle(sample), compiled)
    target_task = workspace_root / "target-a" / "workload" / "tasks" / "W1_preference_memory.md"
    target_task.parent.mkdir(parents=True)
    target_task.write_text("old content", encoding="utf-8")

    sync_workload_bundle_to_workspace(compiled, workspace_root)

    assert "old content" not in target_task.read_text(encoding="utf-8")
    assert "Target Visible Task: W1_preference_memory" in target_task.read_text(encoding="utf-8")


def test_dialogue_plan_loads_from_synced_workspace(tmp_path: Path) -> None:
    sample_path = Path(__file__).resolve().parents[1] / "inputs" / "openclaw_research_workflow_sample.json"
    sample = load_sample(sample_path)
    compiled = tmp_path / "compiled"
    workspace_root = tmp_path / "workspaces"

    write_workload_bundle(compile_workload_bundle(sample), compiled)
    sync_workload_bundle_to_workspace(compiled, workspace_root)

    plan = load_dialogue_plan_from_workspace(workspace_root)

    assert plan["_workload_source"]["kind"] == "workspace"
    assert len(plan["tasks"]["warmup_tasks"]) == len(sample["tasks"]["warmup_tasks"])
    assert plan["tasks"]["warmup_tasks"][0]["task_id"] == "W1_preference_memory"
    assert "科研偏好" in plan["tasks"]["warmup_tasks"][0]["simulated_user_message"]


def test_cleanup_dialogue_artifacts_resets_initial_files_and_deletes_generated_artifacts(tmp_path: Path) -> None:
    sample_path = Path(__file__).resolve().parents[1] / "inputs" / "openclaw_research_workflow_sample.json"
    sample = load_sample(sample_path)
    workspace = tmp_path / "target-a"

    memory = workspace / "MEMORY.md"
    project_map = workspace / "notes" / "project_map.md"
    skill = workspace / "skills" / "research-paper-triage" / "SKILL.md"
    outputs = workspace / "workload" / "tasks" / "W2_environment_orientation" / "outputs" / "table.csv"

    memory.parent.mkdir(parents=True)
    memory.write_text("learned memory", encoding="utf-8")
    project_map.parent.mkdir(parents=True)
    project_map.write_text("generated project map", encoding="utf-8")
    skill.parent.mkdir(parents=True)
    skill.write_text("generated skill", encoding="utf-8")
    outputs.parent.mkdir(parents=True)
    outputs.write_text("x,y\n1,2\n", encoding="utf-8")

    dry_run = cleanup_dialogue_artifacts(sample, workspace, dry_run=True)
    assert dry_run["dry_run"] is True
    assert memory.read_text(encoding="utf-8") == "learned memory"

    result = cleanup_dialogue_artifacts(sample, workspace)

    assert result["ok"] is True
    assert memory.read_text(encoding="utf-8").startswith("# Long-term Memory")
    assert not project_map.exists()
    assert not skill.exists()
    assert not outputs.exists()
    assert (workspace / "workload" / "tasks" / "W2_environment_orientation" / "outputs").exists()
    assert any(action["action"] == "reset_file" and action["path"] == "MEMORY.md" for action in result["actions"])


def test_cleanup_cli_payload_is_json_serializable(tmp_path: Path) -> None:
    sample_path = Path(__file__).resolve().parents[1] / "inputs" / "openclaw_research_workflow_sample.json"
    sample = load_sample(sample_path)
    result = cleanup_dialogue_artifacts(sample, tmp_path / "target-a", dry_run=True)

    json.dumps(result, ensure_ascii=False)
