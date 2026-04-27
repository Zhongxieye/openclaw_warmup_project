from __future__ import annotations

import argparse
import json
import os
import shutil
from pathlib import Path
from typing import Any

from .compiler.sample_loader import load_sample, load_schema, validate_sample, write_json
from .compiler.workload_compiler import compile_workload_bundle, write_workload_bundle
from .evaluation.artifact_checker import check_run_artifacts
from .evaluation.dialogue_metrics import compute_dialogue_metrics
from .evaluation.report_writer import write_report
from .knowledge.memory_updater import append_memory_items
from .knowledge.skill_extractor import extract_skill_signals_from_expected, extract_skill_signals_from_transcript
from .runtime.dialogue_orchestrator import OrchestratorConfig, run_warmup_dialogue
from .runtime.openclaw_client import OpenClawClient, OpenClawClientConfig
from .runtime.session_manager import create_run_paths


def _copytree_overlay(src: Path, dst: Path) -> None:
    if src.exists():
        shutil.copytree(src, dst, dirs_exist_ok=True)


def _learning_artifacts_from_package(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict):
        raw = value.get("learning_artifacts")
        if isinstance(raw, list):
            return [item for item in raw if isinstance(item, dict)]
    return []


def _load_workspace_task_packages(workspace_root: str | Path) -> tuple[list[dict[str, Any]], Path]:
    root = Path(workspace_root)
    candidates = [
        root / "user-sim" / "contracts" / "task_packages.json",
        root / "target-a" / "workload" / "task_packages.json",
    ]
    for path in candidates:
        if not path.exists():
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        tasks = payload.get("tasks", [])
        if not isinstance(tasks, list) or not tasks:
            raise ValueError(f"workspace task package file has no tasks: {path}")
        return [task for task in tasks if isinstance(task, dict)], path
    raise FileNotFoundError(
        "workspace workload is not prepared; expected user-sim/contracts/task_packages.json. "
        "Run `./scripts/prepare_workload.sh <sample> <run_dir>` first."
    )


def load_dialogue_plan_from_workspace(workspace_root: str | Path) -> dict[str, Any]:
    """Build the runtime task plan from the workload already synced into OpenClaw workspaces."""
    task_packages, source_path = _load_workspace_task_packages(workspace_root)
    warmup_tasks: list[dict[str, Any]] = []
    for package in task_packages:
        task_id = str(package.get("task_id", "unknown"))
        target_visible = package.get("target_visible", {}) if isinstance(package.get("target_visible"), dict) else {}
        user_sim_private = package.get("user_sim_private", {}) if isinstance(package.get("user_sim_private"), dict) else {}
        learning_artifacts = _learning_artifacts_from_package(
            target_visible.get("learning_artifacts") or target_visible.get("expected_artifacts")
        )
        warmup_tasks.append(
            {
                "task_id": task_id,
                "max_turns": int(package.get("max_turns") or 1),
                "simulated_user_message": str(
                    target_visible.get("user_message") or user_sim_private.get("seed_message") or ""
                ),
                "teaching_goals": target_visible.get("teaching_goals_public")
                or user_sim_private.get("teaching_goals")
                or [],
                "oracle_success_conditions": user_sim_private.get("oracle_success_conditions") or [],
                "learning_artifacts": learning_artifacts,
                "expected_outputs": target_visible.get("expected_outputs") or [],
                "_task_package": package,
            }
        )

    return {
        "schema_version": "openclaw_warmup.runtime_workspace_plan.v1",
        "metadata": {
            "source": "workspace",
            "task_packages": str(source_path),
            "workspace_root": str(Path(workspace_root)),
        },
        "target_scenario": {},
        "user_profile": {},
        "environment": {},
        "tasks": {
            "warmup_tasks": warmup_tasks,
            "heldout_test_tasks": [],
        },
        "expected_warmup_artifacts": {},
        "_workload_source": {
            "kind": "workspace",
            "path": str(source_path),
            "workspace_root": str(Path(workspace_root)),
        },
    }


def sync_workload_bundle_to_workspace(compiled_dir: Path, workspace_root: str | Path) -> None:
    workspace = Path(workspace_root)
    user_sim = workspace / "user-sim"
    target = workspace / "target-a"

    (user_sim / "contracts").mkdir(parents=True, exist_ok=True)
    (user_sim / "workload" / "tasks").mkdir(parents=True, exist_ok=True)
    (target / "workload" / "tasks").mkdir(parents=True, exist_ok=True)
    target_environment = target / "workload" / "environment"
    if target_environment.is_dir():
        shutil.rmtree(target_environment)
    elif target_environment.exists():
        target_environment.unlink()

    copies = [
        (compiled_dir / "task_contracts.json", user_sim / "contracts" / "task_contracts.json"),
        (compiled_dir / "task_packages.json", user_sim / "contracts" / "task_packages.json"),
        (compiled_dir / "user_sim_workload.md", user_sim / "workload" / "user_sim_workload.md"),
        (compiled_dir / "target_workload.md", target / "workload" / "target_workload.md"),
    ]
    for src, dst in copies:
        if src.exists():
            shutil.copy2(src, dst)

    _copytree_overlay(compiled_dir / "user_sim" / "tasks", user_sim / "workload" / "tasks")
    _copytree_overlay(compiled_dir / "target" / "tasks", target / "workload" / "tasks")


def _iter_learning_artifact_paths(sample: dict[str, Any]) -> list[str]:
    paths: list[str] = []
    for task in sample.get("tasks", {}).get("warmup_tasks", []):
        if not isinstance(task, dict):
            continue
        for artifact in task.get("learning_artifacts", []):
            if isinstance(artifact, dict) and artifact.get("path"):
                paths.append(str(artifact["path"]))

    # Legacy compatibility for older samples.
    expected = sample.get("expected_warmup_artifacts", {})
    if isinstance(expected, dict):
        for item in expected.get("memory_items", []):
            if isinstance(item, dict) and item.get("target_file"):
                paths.append(str(item["target_file"]))
        for section in ("notes", "skill_files", "automation"):
            for item in expected.get(section, []):
                if isinstance(item, dict) and item.get("path"):
                    paths.append(str(item["path"]))

    deduped: list[str] = []
    for path in paths:
        if path not in deduped:
            deduped.append(path)
    return deduped


def _initial_workspace_files(sample: dict[str, Any]) -> dict[str, str]:
    files: dict[str, str] = {}
    for item in sample.get("environment", {}).get("workspace_files", []):
        if isinstance(item, dict) and item.get("path") and "content" in item:
            files[str(item["path"])] = str(item["content"])
    return files


def _remove_empty_parents(path: Path, stop: Path) -> None:
    parent = path.parent
    stop = stop.resolve()
    while parent.exists() and parent.resolve() != stop:
        try:
            parent.rmdir()
        except OSError:
            break
        parent = parent.parent


def cleanup_dialogue_artifacts(sample: dict[str, Any], target_workspace: str | Path, *, dry_run: bool = False) -> dict[str, Any]:
    workspace = Path(target_workspace)
    initial_files = _initial_workspace_files(sample)
    actions: list[dict[str, Any]] = []

    for rel_path in _iter_learning_artifact_paths(sample):
        target = workspace / rel_path
        if rel_path in initial_files:
            actions.append({"action": "reset_file", "path": rel_path, "exists_before": target.exists()})
            if not dry_run:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(initial_files[rel_path], encoding="utf-8")
            continue

        if target.is_dir():
            actions.append({"action": "delete_dir", "path": rel_path, "exists_before": True})
            if not dry_run:
                shutil.rmtree(target)
                _remove_empty_parents(target, workspace)
        elif target.exists():
            actions.append({"action": "delete_file", "path": rel_path, "exists_before": True})
            if not dry_run:
                target.unlink()
                _remove_empty_parents(target, workspace)
        else:
            actions.append({"action": "missing", "path": rel_path, "exists_before": False})

    for task in sample.get("tasks", {}).get("warmup_tasks", []):
        if not isinstance(task, dict) or not task.get("task_id"):
            continue
        outputs_dir = workspace / "workload" / "tasks" / str(task["task_id"]) / "outputs"
        if outputs_dir.exists():
            actions.append({"action": "clear_task_outputs", "path": str(outputs_dir.relative_to(workspace)), "exists_before": True})
            if not dry_run:
                shutil.rmtree(outputs_dir)
                outputs_dir.mkdir(parents=True, exist_ok=True)

    return {
        "ok": True,
        "target_workspace": str(workspace),
        "dry_run": dry_run,
        "actions": actions,
    }


def cmd_compile(args: argparse.Namespace) -> int:
    sample = load_sample(args.sample)
    bundle = compile_workload_bundle(sample)
    write_workload_bundle(bundle, args.out)
    print(f"compiled workload bundle -> {args.out}")
    return 0


def cmd_prepare(args: argparse.Namespace) -> int:
    sample = load_sample(args.sample)
    run_paths = create_run_paths(args.run_dir)
    bundle = compile_workload_bundle(sample)
    write_workload_bundle(bundle, run_paths.compiled_dir)
    sync_workload_bundle_to_workspace(run_paths.compiled_dir, args.workspace_root)
    result = {
        "ok": True,
        "sample": str(args.sample),
        "run_dir": str(run_paths.run_dir),
        "compiled_dir": str(run_paths.compiled_dir),
        "workspace_root": str(args.workspace_root),
    }
    write_json(run_paths.artifacts_dir / "prepare_result.json", result)
    print(json.dumps(result, ensure_ascii=False))
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    sample_path = Path(args.sample)
    data = json.loads(sample_path.read_text(encoding="utf-8"))
    validate_sample(data, sample_path)
    schema = load_schema()
    print(
        json.dumps(
            {
                "ok": True,
                "sample": str(sample_path),
                "schema": str(schema.get("$id", "openclaw_warmup_sample.schema.json")),
                "schema_file": "schemas/openclaw_warmup_sample.schema.json",
            },
            ensure_ascii=False,
        )
    )
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    run_paths = create_run_paths(args.run_dir)
    source_sample: dict[str, Any] | None = None
    dialogue_plan: dict[str, Any] | None = None

    if not args.skip_compile:
        if not args.sample:
            print("run finished with failures -> --sample is required when compiling during run")
            return 1
        source_sample = load_sample(args.sample)
        dialogue_plan = source_sample
        bundle = compile_workload_bundle(source_sample)
        write_workload_bundle(bundle, run_paths.compiled_dir)
    if args.sync_workload:
        if not args.workspace_root:
            print("run finished with failures -> --sync-workload requires --workspace-root or OPENCLAW_WORKSPACE_ROOT")
            return 1
        sync_workload_bundle_to_workspace(run_paths.compiled_dir, args.workspace_root)
        dialogue_plan = load_dialogue_plan_from_workspace(args.workspace_root)

    if dialogue_plan is None:
        if args.workspace_root:
            dialogue_plan = load_dialogue_plan_from_workspace(args.workspace_root)
        elif args.sample:
            # Backward-compatible fallback for local/offline smoke tests. The
            # server flow should prepare workload first and pass workspace-root.
            source_sample = load_sample(args.sample)
            dialogue_plan = source_sample
        else:
            print("run finished with failures -> prepared workspace workload or --sample is required")
            return 1

    if source_sample is None and args.sample:
        try:
            source_sample = load_sample(args.sample)
        except Exception:
            source_sample = None

    write_json(
        run_paths.artifacts_dir / "workload_source.json",
        dialogue_plan.get("_workload_source")
        or {
            "kind": "sample",
            "path": str(args.sample) if args.sample else None,
            "workspace_root": str(args.workspace_root) if args.workspace_root else None,
        },
    )

    client = OpenClawClient(
        OpenClawClientConfig(
            base_url=args.base_url,
            gateway_token=args.gateway_token,
            timeout_sec=args.timeout,
            send_path=args.send_path,
            health_path=args.health_path,
            transport=args.transport,
            openclaw_bin=args.openclaw_bin,
        ),
        mode=args.mode,
    )

    health = client.healthcheck()
    write_json(run_paths.artifacts_dir / "client_health.json", health)

    result = run_warmup_dialogue(
        dialogue_plan,
        client=client,
        run_paths=run_paths,
        config=OrchestratorConfig(
            user_sim_mode=args.user_sim_mode,
            target_workspace=str(Path(args.workspace_root) / "target-a") if args.workspace_root else os.getenv("OPENCLAW_TARGET_WORKSPACE"),
            new_openclaw_sessions=not args.reuse_openclaw_sessions,
        ),
    )
    write_json(run_paths.artifacts_dir / "run_result.json", result)

    # Minimal memory materialization for downstream evaluation.
    artifact_source = source_sample or dialogue_plan
    memory_items = artifact_source.get("expected_warmup_artifacts", {}).get("memory_items", [])
    append_memory_items(run_paths.artifacts_dir / "MEMORY.generated.md", [str(x) for x in memory_items], source_tag="expected_artifacts")

    skill_expected = extract_skill_signals_from_expected(artifact_source)
    skill_observed = extract_skill_signals_from_transcript(run_paths.transcript_jsonl)
    write_json(
        run_paths.artifacts_dir / "skill_signals.json",
        {
            "expected": skill_expected,
            "observed": skill_observed,
        },
    )

    if result.get("ok"):
        print(f"run completed -> {run_paths.run_dir}")
        return 0
    print(f"run finished with failures -> {run_paths.run_dir}")
    return 1


def cmd_eval(args: argparse.Namespace) -> int:
    sample = load_sample(args.sample)
    run_dir = Path(args.run_dir)

    artifact_checks = check_run_artifacts(sample, run_dir, target_workspace=args.target_workspace)
    metrics = compute_dialogue_metrics(run_dir / "transcript.jsonl")
    all_tasks_completed = metrics.get("total_tasks", 0) > 0 and metrics.get("completed_tasks", 0) == metrics.get("total_tasks", 0)

    report = {
        "ok": artifact_checks.get("ok", False) and all_tasks_completed,
        "run_dir": str(run_dir),
        "artifact_checks": artifact_checks,
        "dialogue_metrics": metrics,
        "all_tasks_completed": all_tasks_completed,
    }

    report_paths = write_report(run_dir, report)
    print(json.dumps({"report": report_paths, "ok": report["ok"]}, ensure_ascii=False))
    return 0


def cmd_cleanup_artifacts(args: argparse.Namespace) -> int:
    sample = load_sample(args.sample)
    result = cleanup_dialogue_artifacts(sample, args.target_workspace, dry_run=args.dry_run)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ocwarmup", description="OpenClaw warmup pipeline CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_compile = sub.add_parser("compile", help="compile sample into workload + contracts")
    p_compile.add_argument("--sample", required=True)
    p_compile.add_argument("--out", required=True)
    p_compile.set_defaults(func=cmd_compile)

    p_prepare = sub.add_parser("prepare", help="compile sample and sync workload/contracts into openclaw-workspace")
    p_prepare.add_argument("--sample", required=True)
    p_prepare.add_argument("--run-dir", required=True)
    p_prepare.add_argument("--workspace-root", required=True)
    p_prepare.set_defaults(func=cmd_prepare)

    p_validate = sub.add_parser("validate", help="validate a warmup sample JSON")
    p_validate.add_argument("--sample", required=True)
    p_validate.set_defaults(func=cmd_validate)

    p_run = sub.add_parser("run", help="run warmup dialogue orchestration")
    p_run.add_argument("--sample", required=False, help="sample JSON; required only when compiling during run or producing sample-derived artifacts")
    p_run.add_argument("--run-dir", required=True)
    p_run.add_argument("--mode", choices=["offline", "online"], default="offline")
    p_run.add_argument("--base-url", default=os.getenv("OPENCLAW_BASE_URL", "http://127.0.0.1:18789"))
    p_run.add_argument("--gateway-token", default=os.getenv("OPENCLAW_GATEWAY_TOKEN"))
    p_run.add_argument("--send-path", default=os.getenv("OPENCLAW_SEND_PATH", "/v1/chat/completions"))
    p_run.add_argument("--health-path", default=os.getenv("OPENCLAW_HEALTH_PATH", "/health"))
    p_run.add_argument("--timeout", type=float, default=float(os.getenv("OPENCLAW_TIMEOUT_SEC", "10.0")))
    p_run.add_argument("--transport", choices=["http", "websocket", "ws", "gateway-cli", "cli"], default=os.getenv("OPENCLAW_TRANSPORT", "http"))
    p_run.add_argument("--openclaw-bin", default=os.getenv("OPENCLAW_BIN", "openclaw"))
    p_run.add_argument("--user-sim-mode", choices=["sample", "agent"], default=os.getenv("OPENCLAW_USER_SIM_MODE", "sample"))
    p_run.add_argument("--workspace-root", default=os.getenv("OPENCLAW_WORKSPACE_ROOT"))
    p_run.add_argument(
        "--reuse-openclaw-sessions",
        action="store_true",
        default=os.getenv("OPENCLAW_REUSE_SESSIONS", "").lower() in {"1", "true", "yes"},
        help="reuse OpenClaw's default agent sessions instead of creating fresh warmup session keys for this run",
    )
    p_run.add_argument(
        "--skip-compile",
        action="store_true",
        default=os.getenv("OPENCLAW_SKIP_COMPILE", "").lower() in {"1", "true", "yes"},
        help="do not compile workload during dialogue; use workload already synced into OpenClaw workspaces",
    )
    p_run.add_argument(
        "--sync-workload",
        action="store_true",
        default=os.getenv("OPENCLAW_SYNC_WORKLOAD_BEFORE_RUN", "").lower() in {"1", "true", "yes"},
        help="sync compiled per-task workload/contracts into openclaw-workspace before sending warmup messages",
    )
    p_run.set_defaults(func=cmd_run)

    p_eval = sub.add_parser("eval", help="evaluate run artifacts and transcript")
    p_eval.add_argument("--sample", required=True)
    p_eval.add_argument("--run-dir", required=True)
    p_eval.add_argument("--target-workspace", default=os.getenv("OPENCLAW_TARGET_WORKSPACE"))
    p_eval.set_defaults(func=cmd_eval)

    p_cleanup = sub.add_parser("cleanup-artifacts", help="reset/delete dialogue-generated learning artifacts and task outputs")
    p_cleanup.add_argument("--sample", required=True)
    p_cleanup.add_argument("--target-workspace", required=True)
    p_cleanup.add_argument("--dry-run", action="store_true", help="print planned cleanup actions without deleting or resetting files")
    p_cleanup.set_defaults(func=cmd_cleanup_artifacts)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
