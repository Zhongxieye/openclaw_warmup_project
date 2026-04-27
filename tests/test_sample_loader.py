from pathlib import Path

from openclaw_warmup.compiler.sample_loader import load_sample


def test_load_sample_success() -> None:
    sample_path = Path(__file__).resolve().parents[1] / "inputs" / "openclaw_research_workflow_sample.json"
    sample = load_sample(sample_path)

    assert sample["metadata"]["sample_id"]
    assert len(sample["tasks"]["warmup_tasks"]) > 0
    assert len(sample["tasks"]["heldout_test_tasks"]) > 0
