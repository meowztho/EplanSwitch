#!/usr/bin/env python3
"""Isolated, revision-bound performance budget check for ePlan Switch.

The runtime module is executed from a temporary copy, so the benchmark never
reads or writes the repository's config.json, state.json or log files. It covers
pure/backend hot paths only; tray, WPF taskbar, powercfg and real startup
latency are production checks outside this harness.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
APP_FILE = "power_plan_switcher.py"
DEFAULT_ITERATIONS = 30
WARMUP_ITERATIONS = 3
PROCESS_MATCH_CALLS = 10_000

# Millisecond budgets. p50 protects steady-state behavior; p95 catches outliers
# (for example fsync stalls or accidental quadratic work) without hiding them.
BUDGETS_MS: dict[str, float] = {
    "config_load_p50": 20.0,
    "config_load_p95": 50.0,
    "config_write_p50": 50.0,
    "config_write_p95": 150.0,
    "state_roundtrip_p50": 50.0,
    "state_roundtrip_p95": 150.0,
    "legacy_migration_p50": 20.0,
    "legacy_migration_p95": 50.0,
    "process_match_10k_p50": 50.0,
    "process_match_10k_p95": 100.0,
}

SCOPE = (
    "Isolated backend hot paths of power_plan_switcher.py: config load/validate, "
    "atomic config write, runtime-state roundtrip, schema-6 migration and process "
    "pattern matching."
)
NON_GOALS = [
    "PyInstaller one-file extraction/startup time of the built EXE",
    "Tk tray/popup/hotkey interaction latency",
    "WPF taskbar widget hosting or icon refresh latency (E2E-O1)",
    "powercfg execution or Windows power-plan apply latency",
    "Memory footprint or long-running idle CPU usage",
]


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return float("nan")
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _timed_ms(operation: Any) -> float:
    started = time.perf_counter()
    operation()
    return (time.perf_counter() - started) * 1000.0


def _run_worker(app_dir: Path, iterations: int) -> dict[str, Any]:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(app_dir))
    import power_plan_switcher as app  # type: ignore[import-not-found]

    config = app.load_or_create_config()
    if config.get("schema_version") != app.CONFIG_SCHEMA_VERSION:
        raise RuntimeError("default config did not load at the expected schema")
    if not app.CONFIG_PATH.exists():
        raise RuntimeError("load_or_create_config did not create the isolated config")

    legacy = json.loads(json.dumps(config))
    legacy["schema_version"] = 6
    legacy["custom_section"] = {"keep": True}
    load = legacy["app"]["dynamic_switch"]["load"]
    load["always_process_patterns"] = ["RDPClip.exe", "custom.exe"]
    load.pop("rdp_session_trigger_enabled", None)
    load.pop("rdp_idle_minutes", None)

    patterns = ["game-server.exe"] + [f"background-service-{index}.exe" for index in range(39)]

    samples: dict[str, list[float]] = {
        "config_load": [],
        "config_write": [],
        "state_roundtrip": [],
        "legacy_migration": [],
        "process_match_10k": [],
    }

    for iteration in range(WARMUP_ITERATIONS + iterations):
        index = iteration - WARMUP_ITERATIONS
        load_ms = _timed_ms(app.load_or_create_config)
        write_ms = _timed_ms(lambda: app.write_json_atomic(app.CONFIG_PATH, config))

        def roundtrip() -> None:
            app.save_runtime_state(
                "performance",
                "381b4222-f694-41f0-9685-ff5bb260df2e",
                "success",
                "benchmark-fingerprint",
            )
            state = app.load_runtime_state()
            if state.get("active_profile_id") != "performance":
                raise RuntimeError("runtime-state roundtrip lost the active profile")

        state_ms = _timed_ms(roundtrip)

        def migrate() -> None:
            migrated = app.migrate_config(legacy)
            if migrated.get("schema_version") != app.CONFIG_SCHEMA_VERSION:
                raise RuntimeError("legacy config did not migrate to the current schema")

        migrate_ms = _timed_ms(migrate)

        def match_batch() -> None:
            matched = 0
            for _ in range(PROCESS_MATCH_CALLS):
                if app.process_name_matches("GAME-SERVER.EXE", patterns):
                    matched += 1
            if matched != PROCESS_MATCH_CALLS:
                raise RuntimeError("process matcher did not find the configured pattern")

        match_ms = _timed_ms(match_batch)

        if index >= 0:
            samples["config_load"].append(load_ms)
            samples["config_write"].append(write_ms)
            samples["state_roundtrip"].append(state_ms)
            samples["legacy_migration"].append(migrate_ms)
            samples["process_match_10k"].append(match_ms)

    metrics: dict[str, dict[str, float]] = {}
    for name, values in samples.items():
        metrics[name] = {
            "p50_ms": round(_percentile(values, 0.50), 4),
            "p95_ms": round(_percentile(values, 0.95), 4),
            "min_ms": round(min(values), 4),
            "max_ms": round(max(values), 4),
            "mean_ms": round(statistics.fmean(values), 4),
        }
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "iterations": iterations,
        "warmup_iterations": WARMUP_ITERATIONS,
        "path": str(app.__file__),
        "config_path": str(app.CONFIG_PATH),
        "state_path": str(app.RUNTIME_STATE_PATH),
        "metrics": metrics,
    }


def evaluate(
    metrics: dict[str, dict[str, float]],
    budgets: dict[str, float] | None = None,
) -> list[str]:
    active_budgets = BUDGETS_MS if budgets is None else budgets
    violations: list[str] = []
    for key, budget in active_budgets.items():
        metric, _, percentile = key.rpartition("_")
        actual = metrics.get(metric, {}).get(f"{percentile}_ms")
        if actual is None or not math.isfinite(actual):
            violations.append(f"{key}: missing or non-finite measurement")
        elif actual > budget:
            violations.append(f"{key}: {actual:.4f} ms exceeds budget {budget:.4f} ms")
    return violations


def run(iterations: int = DEFAULT_ITERATIONS) -> dict[str, Any]:
    if iterations < 1:
        raise ValueError("iterations must be at least 1")
    source_path = ROOT / APP_FILE
    source_bytes = source_path.read_bytes()
    with tempfile.TemporaryDirectory(prefix="eplan-perf-") as temporary:
        app_dir = Path(temporary)
        shutil.copy2(source_path, app_dir / APP_FILE)
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(Path(__file__).resolve()),
                "--worker",
                str(app_dir),
                "--iterations",
                str(iterations),
            ],
            capture_output=True,
            text=True,
            timeout=180,
            env={
                **{
                    key: value
                    for key, value in os.environ.items()
                    if key.upper() not in {"PYTHONPATH", "PYTHONHOME"}
                },
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONHASHSEED": "0",
            },
        )
        if result.returncode != 0:
            raise RuntimeError(
                "benchmark worker failed: "
                + (result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}")
            )
        worker = json.loads(result.stdout)
    worker.pop("iterations", None)
    metrics = worker["metrics"]
    violations = evaluate(metrics)
    return {
        "kind": "performance_budget_check",
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": APP_FILE,
        "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
        "source_size": len(source_bytes),
        "iterations": iterations,
        "warmup_iterations": WARMUP_ITERATIONS,
        "worker": worker,
        "budgets_ms": BUDGETS_MS,
        "metrics": metrics,
        "violations": violations,
        "passed": not violations,
        "scope": SCOPE,
        "non_goals": NON_GOALS,
        "isolation": "Runtime module executed from a temporary copy; repository config/state/log untouched.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=DEFAULT_ITERATIONS)
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker is not None:
        print(json.dumps(_run_worker(args.worker, args.iterations), ensure_ascii=False))
        return 0
    result = run(args.iterations)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
