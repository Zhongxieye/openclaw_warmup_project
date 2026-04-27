from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any


@dataclass
class TaskContract:
    task_id: str
    phase: str
    user_message: str
    success_conditions: list[str]
    artifact_targets: list[str]
    expected_outputs: list[dict[str, Any]] | None = None
    max_turns: int = 1
    environment_refs: dict[str, list[str]] | None = None



def _normalize_success_conditions(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(item) for item in raw]
    if isinstance(raw, dict):
        return [f"{k}: {v}" for k, v in raw.items()]
    if raw is None:
        return []
    return [str(raw)]


def _expected_outputs(task: dict[str, Any]) -> list[dict[str, Any]]:
    task_id = str(task.get("task_id", "unknown"))
    outputs: list[dict[str, Any]] = []
    raw_outputs = task.get("expected_outputs", [])
    if not isinstance(raw_outputs, list):
        return outputs
    for item in raw_outputs:
        if not isinstance(item, dict) or not item.get("path"):
            continue
        output = dict(item)
        output["workspace_path"] = f"workload/tasks/{task_id}/outputs/{item['path']}"
        outputs.append(output)
    return outputs


def build_task_contracts(sample: dict[str, Any]) -> list[TaskContract]:
    contracts: list[TaskContract] = []

    for task in sample["tasks"]["warmup_tasks"]:
        expected_outputs = _expected_outputs(task)
        contracts.append(
            TaskContract(
                task_id=str(task.get("task_id", "unknown")),
                phase="warmup",
                user_message=str(task.get("simulated_user_message", "")),
                success_conditions=_normalize_success_conditions(task.get("oracle_success_conditions")),
                artifact_targets=[str(item["workspace_path"]) for item in expected_outputs],
                expected_outputs=expected_outputs,
                max_turns=int(task.get("max_turns") or 1),
                environment_refs=task.get("environment_refs") if isinstance(task.get("environment_refs"), dict) else None,
            )
        )

    for task in sample["tasks"]["heldout_test_tasks"]:
        contracts.append(
            TaskContract(
                task_id=str(task.get("task_id", "unknown")),
                phase="heldout",
                user_message=str(task.get("user_message", "")),
                success_conditions=_normalize_success_conditions(task.get("expected_behavior")),
                artifact_targets=["evaluation"],
            )
        )

    return contracts


def contracts_to_dicts(contracts: list[TaskContract]) -> list[dict[str, Any]]:
    return [asdict(contract) for contract in contracts]
