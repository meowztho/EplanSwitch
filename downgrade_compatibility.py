#!/usr/bin/env python3
"""Isolated downgrade-compatibility check against the historical 1.9.3 loader.

The check writes a schema-8 config and schema-1 runtime state with the current
candidate in a temporary directory, replaces the module with the 1.9.3 release
source from Git commit eab3491, and verifies that the older loader reads the
data unchanged. It exercises source loaders only; it does not launch a GUI,
change power plans, touch the registry or use the repository's runtime files.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
APP_FILE = "power_plan_switcher.py"
HISTORICAL_COMMIT = "eab3491"
HISTORICAL_LABEL = "Release 1.9.3 with responsive high-DPI UI and Windows control tests"
PLAN_GUID = "381b4222-f694-41f0-9685-ff5bb260df2e"

SCOPE = (
    "Source-level compatibility of schema-8 config and schema-1 runtime state written "
    "by the current candidate and read by the historical 1.9.3 release source."
)
LIMITATIONS = [
    "The historical side is the 1.9.3 release source from Git commit eab3491, not an officially distributed or independently preserved 1.9.3 binary.",
    "The check runs module loaders in isolated temporary directories; it does not launch the 1.9.3 or candidate GUI, tray icon, widget or powercfg paths.",
    "Real prior-release binary downgrade and productive installation remain production checks requiring separate authorization.",
]


def _worker(mode: str, app_dir: Path) -> dict[str, Any]:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(app_dir))
    import power_plan_switcher as app  # type: ignore[import-not-found]

    config_path = Path(app.CONFIG_PATH)
    state_path = Path(app.RUNTIME_STATE_PATH)

    def hashes() -> dict[str, str | None]:
        return {
            "config": hashlib.sha256(config_path.read_bytes()).hexdigest()
            if config_path.exists()
            else None,
            "state": hashlib.sha256(state_path.read_bytes()).hexdigest()
            if state_path.exists()
            else None,
        }

    before_hashes = hashes()
    config = app.load_or_create_config()
    if mode == "candidate-write":
        config["app"]["language"] = "en"
        config["profiles"]["summer"]["settings"]["processor_min_ac_percent"] = "33"
        config["custom_section"] = {"keep": True}
        app.write_json_atomic(config_path, config)
        app.save_runtime_state("summer", PLAN_GUID, "success", "downgrade-fixture")
        return {
            "app_version": getattr(app, "APP_VERSION", None),
            "config_schema": getattr(app, "CONFIG_SCHEMA_VERSION", None),
            "state_schema": getattr(app, "RUNTIME_STATE_SCHEMA_VERSION", None),
            "before_hashes": before_hashes,
            "hashes": hashes(),
            "config_path": str(config_path),
            "state_path": str(state_path),
        }

    state = app.load_runtime_state()
    files_after = sorted(path.name for path in app_dir.iterdir() if path.is_file())
    return {
        "app_version": getattr(app, "APP_VERSION", None),
        "config_schema": getattr(app, "CONFIG_SCHEMA_VERSION", None),
        "state_schema": getattr(app, "RUNTIME_STATE_SCHEMA_VERSION", None),
        "before_hashes": before_hashes,
        "hashes": hashes(),
        "files": files_after,
        "config": {
            "schema_version": config.get("schema_version"),
            "language": config.get("app", {}).get("language"),
            "processor_min_ac_percent": config.get("profiles", {})
            .get("summer", {})
            .get("settings", {})
            .get("processor_min_ac_percent"),
            "custom_section": config.get("custom_section"),
        },
        "state": {
            "schema_version": state.get("schema_version"),
            "active_profile_id": state.get("active_profile_id"),
            "windows_plan_guid": state.get("windows_plan_guid"),
            "apply_status": state.get("apply_status"),
            "profile_fingerprint": state.get("profile_fingerprint"),
        },
        "has_backup_or_error_file": any(
            name.startswith("config-fehlerhaft-") or name.endswith(".tmp")
            for name in files_after
        ),
    }


def _run_worker(mode: str, app_dir: Path) -> dict[str, Any]:
    environment = {
        **{
            key: value
            for key, value in os.environ.items()
            if key.upper() not in {"PYTHONPATH", "PYTHONHOME"}
        },
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONHASHSEED": "0",
    }
    result = subprocess.run(
        [sys.executable, "-B", str(Path(__file__).resolve()), "--worker", mode, str(app_dir)],
        capture_output=True,
        text=True,
        timeout=120,
        env=environment,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"worker {mode} failed: "
            + (result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}")
        )
    return json.loads(result.stdout)


def run() -> dict[str, Any]:
    candidate_bytes = (ROOT / APP_FILE).read_bytes()
    historical = subprocess.run(
        ["git", "-C", str(ROOT), "show", f"{HISTORICAL_COMMIT}:{APP_FILE}"],
        capture_output=True,
        timeout=60,
    )
    if historical.returncode != 0:
        raise RuntimeError(
            "could not read historical release source: "
            + historical.stderr.decode("utf-8", errors="replace").strip()
        )
    historical_bytes = historical.stdout

    with tempfile.TemporaryDirectory(prefix="eplan-downgrade-") as temporary:
        app_dir = Path(temporary)
        (app_dir / APP_FILE).write_bytes(candidate_bytes)
        written = _run_worker("candidate-write", app_dir)

        (app_dir / APP_FILE).write_bytes(historical_bytes)
        downgraded = _run_worker("historical-read", app_dir)

        (app_dir / APP_FILE).write_bytes(candidate_bytes)
        restored = _run_worker("candidate-reread", app_dir)

    expected_config = {
        "schema_version": written["config_schema"],
        "language": "en",
        "processor_min_ac_percent": "33",
        "custom_section": {"keep": True},
    }
    expected_state = {
        "schema_version": 1,
        "active_profile_id": "summer",
        "windows_plan_guid": PLAN_GUID,
        "apply_status": "success",
        "profile_fingerprint": "downgrade-fixture",
    }
    checks = {
        "candidate_wrote_schema8_config": written["config_schema"] == 8,
        "candidate_wrote_schema1_state": written["state_schema"] == 1,
        "historical_commit_differs_from_candidate": historical_bytes != candidate_bytes,
        "historical_source_declares_schema8": downgraded["config_schema"] == 8,
        "historical_read_config_matches": downgraded["config"] == expected_config,
        "historical_read_state_matches": downgraded["state"] == expected_state,
        "historical_read_kept_files_byte_identical": (
            downgraded["before_hashes"] == downgraded["hashes"] == written["hashes"]
        ),
        "historical_read_created_no_backup_or_temp": not downgraded[
            "has_backup_or_error_file"
        ],
        "candidate_reread_config_matches": restored["config"] == expected_config,
        "candidate_reread_state_matches": restored["state"] == expected_state,
        "candidate_reread_kept_files_byte_identical": (
            restored["before_hashes"] == restored["hashes"] == written["hashes"]
        ),
    }
    return {
        "kind": "downgrade_compatibility_source_check",
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "historical_commit": HISTORICAL_COMMIT,
        "historical_label": HISTORICAL_LABEL,
        "historical_source_sha256": hashlib.sha256(historical_bytes).hexdigest(),
        "historical_source_size": len(historical_bytes),
        "candidate_source": APP_FILE,
        "candidate_source_sha256": hashlib.sha256(candidate_bytes).hexdigest(),
        "candidate_source_size": len(candidate_bytes),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "checks": checks,
        "passed": all(checks.values()),
        "written": written,
        "downgraded": downgraded,
        "restored": restored,
        "scope": SCOPE,
        "limitations": LIMITATIONS,
        "isolation": "All modules executed from temporary copies; repository config/state/log untouched.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", nargs=2, metavar=("MODE", "APP_DIR"), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker:
        print(json.dumps(_worker(args.worker[0], Path(args.worker[1])), ensure_ascii=False))
        return 0
    result = run()
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
