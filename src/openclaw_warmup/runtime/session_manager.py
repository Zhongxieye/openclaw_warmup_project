from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass
class RunPaths:
    run_dir: Path
    transcript_jsonl: Path
    compiled_dir: Path
    artifacts_dir: Path
    reports_dir: Path


def create_run_paths(run_dir: str | Path) -> RunPaths:
    root = Path(run_dir)
    root.mkdir(parents=True, exist_ok=True)

    compiled_dir = root / "compiled"
    artifacts_dir = root / "artifacts"
    reports_dir = root / "reports"
    for directory in [compiled_dir, artifacts_dir, reports_dir]:
        directory.mkdir(parents=True, exist_ok=True)

    return RunPaths(
        run_dir=root,
        transcript_jsonl=root / "transcript.jsonl",
        compiled_dir=compiled_dir,
        artifacts_dir=artifacts_dir,
        reports_dir=reports_dir,
    )


def append_jsonl(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(payload, ensure_ascii=False) + "\n")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
