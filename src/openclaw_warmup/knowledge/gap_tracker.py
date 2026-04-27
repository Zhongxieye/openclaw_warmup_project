from __future__ import annotations

from typing import Any


def compute_artifact_gap(expected: dict[str, Any], observed: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key in ["memory_items", "skill_files", "automation", "notes"]:
        exp_raw = expected.get(key, [])
        obs_raw = observed.get(key, [])

        exp = [str(x) for x in exp_raw] if isinstance(exp_raw, list) else [str(exp_raw)]
        obs = [str(x) for x in obs_raw] if isinstance(obs_raw, list) else [str(obs_raw)]

        exp_set = set(exp)
        obs_set = set(obs)
        result[key] = {
            "expected_count": len(exp_set),
            "observed_count": len(obs_set),
            "missing": sorted(exp_set - obs_set),
            "unexpected": sorted(obs_set - exp_set),
        }
    return result
