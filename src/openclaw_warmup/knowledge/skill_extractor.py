from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def extract_skill_signals_from_expected(sample: dict[str, Any]) -> list[str]:
    signals: list[str] = []
    for task in sample.get("tasks", {}).get("warmup_tasks", []):
        if not isinstance(task, dict):
            continue
        for item in task.get("learning_artifacts", []):
            if not isinstance(item, dict):
                continue
            path = str(item.get("path", ""))
            kind = str(item.get("kind", ""))
            if kind == "skill" or path.startswith("skills/"):
                signals.append(str(item))
    if signals:
        return signals

    expected = sample.get("expected_warmup_artifacts", {})
    raw = expected.get("skill_files", [])
    if isinstance(raw, list):
        return [str(item) for item in raw]
    if raw:
        return [str(raw)]
    return []


def extract_skill_signals_from_transcript(transcript_jsonl: str | Path) -> list[str]:
    path = Path(transcript_jsonl)
    if not path.exists():
        return []

    signals: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        payload: dict[str, Any] = json.loads(line)
        response = payload.get("response")
        if isinstance(response, dict) and response.get("ok"):
            echo = str(response.get("echo", ""))
            if "skill" in echo.lower():
                signals.append(echo)

    return signals
