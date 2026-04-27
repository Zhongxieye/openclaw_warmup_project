from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def write_report(run_dir: str | Path, report: dict[str, Any]) -> dict[str, str]:
    root = Path(run_dir) / "reports"
    root.mkdir(parents=True, exist_ok=True)

    json_path = root / "evaluation_report.json"
    md_path = root / "evaluation_report.md"

    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = [
        "# Warmup Evaluation Report",
        "",
        "## Summary",
        "",
        f"- ok: {report.get('ok')}",
        f"- run_dir: {report.get('run_dir')}",
        "",
        "## Artifact Checks",
        "",
    ]

    artifact_checks = report.get("artifact_checks", {})
    for key, value in artifact_checks.get("checks", {}).items():
        lines.append(f"- {key}: {value}")
    if artifact_checks.get("issues"):
        lines.append("")
        lines.append("Issues:")
        for issue in artifact_checks["issues"]:
            lines.append(f"- {issue}")

    trajectory = artifact_checks.get("session_trajectory", {})
    if trajectory:
        lines.extend(["", "## Session Trajectory", ""])
        for agent_key, info in trajectory.get("agents", {}).items():
            lines.append(
                f"- {agent_key}: expected={info.get('expected')} events={info.get('event_count')} file={info.get('session_file')}"
            )
        for task in trajectory.get("tasks", []):
            lines.append(
                "- {task_id}: user_sim_read_private_task={user_sim_read_private_task}, "
                "target_read_task_md={target_read_task_md}, completion_marker={completion_marker}, "
                "correction_round={correction_round}".format(**task)
            )

    coverage = artifact_checks.get("artifact_coverage", {})
    if coverage:
        lines.extend(["", "## Artifact Coverage", ""])
        lines.append(f"- spec_count: {coverage.get('spec_count')}")
        for item in coverage.get("artifacts", []):
            lines.append(
                f"- {item.get('path')}: ok={item.get('ok')} missing_should_cover={item.get('missing_should_cover')}"
            )

    lines.extend(
        [
            "",
            "## Dialogue Metrics",
            "",
        ]
    )

    metrics = report.get("dialogue_metrics", {})
    for key, value in metrics.items():
        lines.append(f"- {key}: {value}")

    md_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return {"json": str(json_path), "md": str(md_path)}
