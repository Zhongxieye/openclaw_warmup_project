from pathlib import Path
import json
import subprocess
import sys

from openclaw_warmup.compiler.sample_loader import load_sample
from openclaw_warmup.compiler.workload_compiler import compile_workload_bundle, write_workload_bundle


def test_compile_per_task_workloads_excludes_heldout_from_target() -> None:
    sample_path = Path(__file__).resolve().parents[1] / "inputs" / "openclaw_research_workflow_sample.json"
    sample = load_sample(sample_path)

    bundle = compile_workload_bundle(sample)

    assert "task_packages" in bundle
    assert len(bundle["task_packages"]) == len(sample["tasks"]["warmup_tasks"])
    assert "T1_heldout_paper_summary" not in bundle["target_workload_md"]
    assert "Evaluating Memory in LLM Agents via Incremental Multi-Turn Interactions" not in bundle["target_workload_md"]
    assert "T1_heldout_paper_summary" in bundle["user_sim_workload_md"]
    assert "W1_preference_memory" in bundle["target_task_md"]
    assert "workspace_files:MEMORY.md" in bundle["target_task_md"]["W1_preference_memory"]
    assert "the first target-a tool call on the first turn must read `workload/tasks/<task_id>.md`" in bundle["target_workload_md"]
    assert "read `workload/tasks/W1_preference_memory.md`" in bundle["target_task_md"]["W1_preference_memory"]
    assert "correction turns may skip rereading it" in bundle["target_task_md"]["W1_preference_memory"]
    assert "read each listed `workspace_path`" in bundle["target_task_md"]["W1_preference_memory"]
    assert 'mode: "append"' in bundle["target_task_md"]["W1_preference_memory"]


def test_write_workload_bundle_materializes_task_files(tmp_path: Path) -> None:
    sample_path = Path(__file__).resolve().parents[1] / "inputs" / "openclaw_research_workflow_sample.json"
    sample = load_sample(sample_path)
    bundle = compile_workload_bundle(sample)

    write_workload_bundle(bundle, tmp_path)

    task_packages = json.loads((tmp_path / "task_packages.json").read_text(encoding="utf-8"))
    assert len(task_packages["tasks"]) == len(sample["tasks"]["warmup_tasks"])
    assert (tmp_path / "user_sim" / "tasks" / "W1_preference_memory.md").exists()
    assert (tmp_path / "target" / "tasks" / "W1_preference_memory.md").exists()
    assert not (tmp_path / "target" / "environment").exists()
    assert (tmp_path / "target" / "tasks" / "W2_environment_orientation" / "environment" / "manifest.json").exists()
    assert (
        tmp_path
        / "target"
        / "tasks"
        / "W2_environment_orientation"
        / "environment"
        / "files"
        / "papers"
        / "visible_paper_links.json"
    ).exists()


def test_write_workload_bundle_copies_source_environment_files(tmp_path: Path) -> None:
    sample_path = Path(__file__).resolve().parents[1] / "inputs" / "openclaw_research_workflow_sample.json"
    sample = load_sample(sample_path)
    fixture_dir = tmp_path / "fixtures"
    fixture_dir.mkdir()
    fixture_file = fixture_dir / "paper.pdf"
    fixture_file.write_bytes(b"%PDF-1.4\nwarmup fixture\n")

    sample["_sample_base_dir"] = str(tmp_path)
    sample["tasks"]["warmup_tasks"][0]["environment"] = {
        "files": [
            {
                "path": "papers/paper.pdf",
                "source_path": "fixtures/paper.pdf",
                "mime_type": "application/pdf",
            }
        ],
        "links": [
            {
                "title": "source paper",
                "url": "https://example.test/paper.pdf",
            }
        ],
    }

    bundle = compile_workload_bundle(sample)
    write_workload_bundle(bundle, tmp_path / "compiled")

    copied = tmp_path / "compiled" / "target" / "tasks" / "W1_preference_memory" / "environment" / "files" / "papers" / "paper.pdf"
    manifest = tmp_path / "compiled" / "target" / "tasks" / "W1_preference_memory" / "environment" / "manifest.json"
    assert copied.read_bytes() == fixture_file.read_bytes()
    assert "https://example.test/paper.pdf" in manifest.read_text(encoding="utf-8")


def test_write_workload_bundle_generates_task_checker_for_expected_outputs(tmp_path: Path) -> None:
    sample_path = Path(__file__).resolve().parents[1] / "inputs" / "openclaw_research_workflow_sample.json"
    sample = load_sample(sample_path)
    sample["tasks"]["warmup_tasks"][0]["expected_outputs"] = [
        {
            "path": "tables/summary.csv",
            "format": "csv",
            "columns_must_include": ["metric", "value"],
            "min_rows": 1,
        }
    ]

    bundle = compile_workload_bundle(sample)
    write_workload_bundle(bundle, tmp_path / "compiled")

    checker = tmp_path / "compiled" / "target" / "tasks" / "W1_preference_memory" / "check.py"
    assert checker.exists()

    workspace = tmp_path / "target_workspace"
    output = workspace / "workload" / "tasks" / "W1_preference_memory" / "outputs" / "tables" / "summary.csv"
    output.parent.mkdir(parents=True)
    output.write_text("metric,value\naccuracy,0.9\n", encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, str(checker), "--workspace", str(workspace), "--task-id", "W1_preference_memory"],
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0
    payload = json.loads(proc.stdout)
    assert payload["ok"] is True
    assert payload["outputs"][0]["row_count"] == 1
