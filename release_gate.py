#!/usr/bin/env python3
"""Isolated release gate for ePlan Switch.

The gate copies the product into a temporary directory and runs all mutating
checks there. It never changes a productive config, state file, registry value,
power plan or installation. Real Windows power/registry/UI acceptance remains
explicitly out of scope and is reported as NOT COVERED or UNVERIFIED.

The script itself uses only the Python standard library. Product and build
checks use the interpreter and toolchain selected by the caller; a missing
optional tool is recorded as UNVERIFIED instead of being silently skipped.

Evidence is written as one JSON object per line (JSONL). Status vocabulary:

    PASS        the check ran and met its acceptance condition
    FAIL        the check ran and a confirmed defect or release gap was found
    UNVERIFIED  the check could not be completed or needs external evidence
    NOT COVERED the check is outside the authorized/available scope

Exit codes: 0 = production GO, 1 = production NO-GO, 2 = gate internal error.
"""

from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import io
import json
import marshal
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import traceback
import types
import uuid
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

GATE_NAME = "eplan-switch-release-gate"
GATE_VERSION = "1.2"
APP_FILE = "power_plan_switcher.py"
EXE_NAME = "ePlan-Switch.exe"
EXPECTED_UNIT_TESTS = 160
EXPECTED_HARDENING_TESTS = 24
EXPECTED_WIDGET_TESTS = 27
STATUSES = {"PASS", "FAIL", "UNVERIFIED", "NOT COVERED"}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def text_tail(value: str | bytes | None, limit: int = 3000) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    value = value.strip()
    return value if len(value) <= limit else "..." + value[-limit:]


def _jsonable(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, bytes):
        return value.hex()
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    return repr(value)


def same_path(left: str | Path, right: str | Path) -> bool:
    return os.path.normcase(os.path.abspath(str(left))) == os.path.normcase(
        os.path.abspath(str(right))
    )


def decode_process_output(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value


def run_command(
    command: list[str],
    cwd: Path,
    timeout: int,
    *,
    env_extra: dict[str, str] | None = None,
    env_remove: set[str] | None = None,
) -> dict[str, Any]:
    """Run one child process and return bounded, JSON-friendly evidence."""
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for name in env_remove or set():
        env.pop(name, None)
    env.update(env_extra or {})
    started = time.monotonic()
    try:
        completed = subprocess.run(
            command,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
            check=False,
        )
        return {
            "command": command,
            "returncode": completed.returncode,
            "stdout": decode_process_output(completed.stdout),
            "stderr": decode_process_output(completed.stderr),
            "timed_out": False,
            "duration_ms": int((time.monotonic() - started) * 1000),
        }
    except subprocess.TimeoutExpired as exc:
        return {
            "command": command,
            "returncode": None,
            "stdout": decode_process_output(exc.stdout),
            "stderr": decode_process_output(exc.stderr),
            "timed_out": True,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "error": f"timeout after {timeout}s",
        }
    except OSError as exc:
        return {
            "command": command,
            "returncode": None,
            "stdout": "",
            "stderr": "",
            "timed_out": False,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "error": f"{type(exc).__name__}: {exc}",
        }


def copy_isolated_tree(source: Path, destination: Path) -> None:
    """Copy a clean product tree without local runtime/build side effects."""
    ignored_dirs = {
        ".git",
        ".venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "build",
        "dist",
        "node_modules",
    }

    def ignore(directory: str, names: list[str]) -> set[str]:
        ignored: set[str] = set()
        directory_path = Path(directory)
        for name in names:
            if name in ignored_dirs:
                ignored.add(name)
            elif name.endswith((".pyc", ".pyo", ".log", ".spec")):
                ignored.add(name)
            elif name == "state.json" or name.startswith("config-fehlerhaft-"):
                ignored.add(name)
            elif directory_path.name == "EPlanTaskbarWidget" and name in {"bin", "obj"}:
                ignored.add(name)
        return ignored

    shutil.copytree(source, destination, ignore=ignore, dirs_exist_ok=False)


def copy_runtime_files(source: Path, destination: Path) -> list[str]:
    """Copy the files that would sit next to the EXE, without config/state."""
    copied: list[str] = []
    for name in (
        APP_FILE,
        "VERSION.txt",
        "README.md",
        "README_EN.md",
        "logo.ico",
        "logo.png",
    ):
        candidate = source / name
        if candidate.is_file():
            shutil.copy2(candidate, destination / name)
            copied.append(name)
    return copied


def source_constants(path: Path) -> dict[str, Any]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    wanted = {"APP_VERSION", "CONFIG_SCHEMA_VERSION", "RUNTIME_STATE_SCHEMA_VERSION"}
    found: dict[str, Any] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in wanted:
                    try:
                        found[target.id] = ast.literal_eval(node.value)
                    except Exception:
                        pass
    return found


def parse_requirements(text: str) -> list[dict[str, Any]]:
    """Parse pip requirement files, including backslash-continued hash options."""
    logical_lines: list[str] = []
    pending = ""
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if pending:
            if not stripped or stripped.startswith("#"):
                continue
            line = f"{pending} {stripped}".strip()
            pending = ""
        else:
            if not stripped or stripped.startswith("#") or stripped.startswith("-"):
                continue
            line = stripped
        if line.endswith("\\"):
            pending = line[:-1].rstrip()
            continue
        logical_lines.append(line)
    if pending:
        logical_lines.append(pending)

    requirements: list[dict[str, Any]] = []
    for logical_line in logical_lines:
        line = logical_line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        parts = re.split(r"\s+(?=--)", line, maxsplit=1)
        requirement_text = parts[0].strip()
        options_text = parts[1] if len(parts) > 1 else ""
        hashes = re.findall(r"--hash=([A-Za-z0-9_]+:[0-9a-fA-F]+)", options_text)
        match = re.match(
            r"^([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]+\])?\s*(.*)$", requirement_text
        )
        if not match:
            requirements.append(
                {
                    "name": requirement_text,
                    "specifier": "",
                    "raw": requirement_text,
                    "hashes": hashes,
                }
            )
            continue
        requirements.append(
            {
                "name": match.group(1),
                "specifier": match.group(3).strip(),
                "raw": requirement_text,
                "hashes": hashes,
            }
        )
    return requirements


def parse_build_reproducible_env(build_bat_text: str) -> dict[str, str]:
    """Read the deterministic build environment pinned by build.bat."""
    environment: dict[str, str] = {}
    for name in ("PYTHONHASHSEED", "SOURCE_DATE_EPOCH", "PYTHONDONTWRITEBYTECODE"):
        match = re.search(
            rf'^\s*set\s+"{name}=([^"\r\n]+)"\s*$',
            build_bat_text,
            flags=re.IGNORECASE | re.MULTILINE,
        )
        if match:
            environment[name] = match.group(1).strip()
    return environment


def _version_parts(value: str) -> tuple[list[int], str] | None:
    match = re.match(r"^\s*(\d+(?:\.\d+)*)(.*)$", str(value))
    if not match:
        return None
    return [int(part) for part in match.group(1).split(".")], match.group(2).lower()


def compare_versions(left: str, right: str) -> int | None:
    parsed_left = _version_parts(left)
    parsed_right = _version_parts(right)
    if parsed_left is None or parsed_right is None:
        return None
    left_numbers, left_suffix = parsed_left
    right_numbers, right_suffix = parsed_right
    width = max(len(left_numbers), len(right_numbers))
    padded_left = left_numbers + [0] * (width - len(left_numbers))
    padded_right = right_numbers + [0] * (width - len(right_numbers))
    if padded_left != padded_right:
        return -1 if padded_left < padded_right else 1
    if left_suffix == right_suffix:
        return 0
    if not left_suffix and right_suffix:
        return 1
    if left_suffix and not right_suffix:
        return -1
    return -1 if left_suffix < right_suffix else 1


def version_satisfies(installed: str | None, specifier: str) -> bool:
    if not specifier.strip():
        return installed is not None
    if installed is None:
        return False
    for clause in specifier.split(","):
        clause = clause.strip()
        match = re.fullmatch(r"(==|>=|<=|>|<)\s*([0-9][0-9A-Za-z._+-]*)", clause)
        if not match:
            return False
        operator, target = match.groups()
        comparison = compare_versions(installed, target)
        if comparison is None:
            return False
        if operator == "==" and comparison != 0:
            return False
        if operator == ">=" and comparison < 0:
            return False
        if operator == "<=" and comparison > 0:
            return False
        if operator == ">" and comparison <= 0:
            return False
        if operator == "<" and comparison >= 0:
            return False
    return True


def parse_json_report(stdout: str) -> dict[str, Any] | None:
    for line in reversed(stdout.splitlines()):
        if line.startswith("GATE_JSON:"):
            try:
                payload = json.loads(line[len("GATE_JSON:") :])
            except json.JSONDecodeError:
                return None
            return payload if isinstance(payload, dict) else None
    return None


# ---------------------------------------------------------------------------
# Evidence and process-local archive inspection
# ---------------------------------------------------------------------------

class EvidenceLog:
    def __init__(self, path: Path, run_id: str, product_version: str) -> None:
        self.path = path
        self.run_id = run_id
        self.product_version = product_version
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._handle = self.path.open("w", encoding="utf-8", newline="\n")

    def write(self, kind: str, **fields: Any) -> None:
        record = {
            "gate": GATE_NAME,
            "gate_version": GATE_VERSION,
            "run_id": self.run_id,
            "product_version": self.product_version,
            "timestamp": utc_now(),
            "kind": kind,
        }
        record.update(fields)
        line = json.dumps(_jsonable(record), ensure_ascii=False, sort_keys=True)
        self._handle.write(line + "\n")
        self._handle.flush()
        os.fsync(self._handle.fileno())

    def close(self) -> None:
        self._handle.close()


class CArchive:
    """Minimal read-only CArchive (PyInstaller PKG) reader."""

    MAGIC = b"MEI\014\013\012\013\016"
    COOKIE = struct.Struct("!8sIIII64s")
    TOC_ENTRY = struct.Struct("!IIIIBc")

    def __init__(self, path: Path) -> None:
        self.path = path
        data = path.read_bytes()
        cookie_start = data.rfind(self.MAGIC)
        if cookie_start < 0:
            raise ValueError("PyInstaller COOKIE not found")
        cookie_end = cookie_start + self.COOKIE.size
        magic, archive_length, toc_offset, toc_length, _pyvers, pylib = self.COOKIE.unpack_from(
            data, cookie_start
        )
        if magic != self.MAGIC or not pylib:
            raise ValueError("invalid PyInstaller COOKIE")
        self.end = cookie_end
        self.start = cookie_end - archive_length
        if self.start < 0 or self.start >= self.end:
            raise ValueError("invalid archive bounds")
        self.toc: dict[str, tuple[int, int, int, int, str]] = {}
        cursor = self.start + toc_offset
        toc_end = cursor + toc_length
        if toc_end > len(data):
            raise ValueError("TOC exceeds file bounds")
        while cursor < toc_end:
            entry_length, entry_offset, data_length, uncompressed, compressed, typecode = (
                self.TOC_ENTRY.unpack_from(data, cursor)
            )
            cursor += self.TOC_ENTRY.size
            if entry_length < self.TOC_ENTRY.size:
                raise ValueError("invalid TOC entry length")
            name_length = entry_length - self.TOC_ENTRY.size
            name_bytes = data[cursor : cursor + name_length].rstrip(b"\0")
            cursor += name_length
            name = name_bytes.decode("utf-8", "replace")
            if typecode != b"o":
                self.toc[name] = (
                    entry_offset,
                    data_length,
                    uncompressed,
                    compressed,
                    typecode.decode("ascii", "replace"),
                )
        self._data = data

    def extract(self, name: str) -> bytes:
        entry = self.toc.get(name)
        if entry is None:
            raise KeyError(name)
        offset, length, _uncompressed, compressed, _typecode = entry
        start = self.start + offset
        payload = self._data[start : start + length]
        if len(payload) != length:
            raise ValueError(f"truncated archive entry {name!r}")
        if compressed:
            payload = zlib.decompress(payload)
        return payload

    def base_library_info(self) -> dict[str, Any]:
        try:
            payload = self.extract("base_library.zip")
            archive = zipfile.ZipFile(io.BytesIO(payload))
            names = archive.namelist()
            content_digest = hashlib.sha256()
            for name in sorted(names):
                content_digest.update(name.encode("utf-8", "replace"))
                content_digest.update(b"\0")
                content_digest.update(archive.read(name))
            return {
                "member_count": len(names),
                "member_order_sha256": sha256_bytes("\n".join(names).encode("utf-8")),
                "content_sha256": content_digest.hexdigest(),
                "first_members": names[:12],
            }
        except Exception as exc:
            return {"error": f"{type(exc).__name__}: {exc}"}


def inspect_pe(path: Path) -> dict[str, Any]:
    """Read PE headers without executing or modifying the artifact."""
    result: dict[str, Any] = {
        "path": str(path),
        "file_size": path.stat().st_size,
        "sha256": sha256_file(path),
    }
    try:
        data = path.read_bytes()
        if data[:2] != b"MZ":
            result.update({"valid": False, "error": "missing MZ header"})
            return result
        pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
        if data[pe_offset : pe_offset + 4] != b"PE\0\0":
            result.update({"valid": False, "error": "missing PE signature"})
            return result
        coff = pe_offset + 4
        machine, section_count, timestamp, _symbol_table, _symbol_count, optional_size, characteristics = (
            struct.unpack_from("<HHIIIHH", data, coff)
        )
        optional = coff + 20
        magic = struct.unpack_from("<H", data, optional)[0]
        if magic == 0x20B:
            is_64 = True
            subsystem_offset = optional + 68
            data_dir_offset = optional + 112
            data_dir_count_offset = optional + 108
        elif magic == 0x10B:
            is_64 = False
            subsystem_offset = optional + 68
            data_dir_offset = optional + 96
            data_dir_count_offset = optional + 92
        else:
            result.update({"valid": False, "error": f"unknown optional-header magic {magic:#x}"})
            return result
        subsystem = struct.unpack_from("<H", data, subsystem_offset)[0]
        data_dir_count = struct.unpack_from("<I", data, data_dir_count_offset)[0]
        security_va = 0
        security_size = 0
        if data_dir_count > 4:
            security_va, security_size = struct.unpack_from("<II", data, data_dir_offset + 4 * 8)
        result.update(
            {
                "valid": True,
                "pe_offset": pe_offset,
                "machine": machine,
                "machine_name": "x64" if machine == 0x8664 else hex(machine),
                "section_count": section_count,
                "timestamp": timestamp,
                "optional_magic": hex(magic),
                "is_pe32_plus": is_64,
                "subsystem": subsystem,
                "subsystem_name": {2: "windows-gui", 3: "console"}.get(subsystem, "other"),
                "characteristics": characteristics,
                "optional_header_size": optional_size,
                "security_directory_va": security_va,
                "security_directory_size": security_size,
                "signed": bool(security_va and security_size),
            }
        )
        return result
    except Exception as exc:
        result.update({"valid": False, "error": f"{type(exc).__name__}: {exc}"})
        return result


def _feed_literal(digest: "hashlib._Hash", value: Any) -> None:
    """Feed a code constant without relying on hash-randomized repr order."""
    if isinstance(value, types.CodeType):
        digest.update(b"C")
        digest.update(
            repr(
                (
                    value.co_argcount,
                    value.co_posonlyargcount,
                    value.co_kwonlyargcount,
                    value.co_nlocals,
                    value.co_stacksize,
                    value.co_flags,
                    value.co_firstlineno,
                    value.co_name,
                    value.co_qualname,
                    value.co_names,
                    value.co_varnames,
                    value.co_freevars,
                    value.co_cellvars,
                    value.co_code,
                    value.co_linetable if hasattr(value, "co_linetable") else b"",
                    value.co_exceptiontable if hasattr(value, "co_exceptiontable") else b"",
                )
            ).encode("utf-8", "backslashreplace")
        )
        for constant in value.co_consts:
            _feed_literal(digest, constant)
    elif isinstance(value, tuple):
        digest.update(b"T")
        for item in value:
            _feed_literal(digest, item)
    elif isinstance(value, (set, frozenset)):
        digest.update(b"S")
        for item in sorted(value, key=repr):
            _feed_literal(digest, item)
    elif isinstance(value, dict):
        digest.update(b"D")
        for key in sorted(value, key=repr):
            _feed_literal(digest, key)
            _feed_literal(digest, value[key])
    elif isinstance(value, (bytes, bytearray)):
        digest.update(b"B")
        digest.update(bytes(value))
    else:
        digest.update(b"V")
        digest.update(repr(value).encode("utf-8", "backslashreplace"))


def code_digest(code: types.CodeType) -> str:
    """Hash a code object recursively, excluding file/build-path metadata."""
    digest = hashlib.sha256()
    _feed_literal(digest, code)
    return digest.hexdigest()


def walk_code(code: types.CodeType) -> list[types.CodeType]:
    found = [code]
    for constant in code.co_consts:
        if isinstance(constant, types.CodeType):
            found.extend(walk_code(constant))
    return found


def compare_artifacts(left: Path, right: Path) -> dict[str, Any]:
    """Compare two EXEs, including the source of non-reproducible bytes."""
    details: dict[str, Any] = {
        "left": {"path": str(left), "size": left.stat().st_size, "sha256": sha256_file(left)},
        "right": {"path": str(right), "size": right.stat().st_size, "sha256": sha256_file(right)},
        "byte_identical": left.read_bytes() == right.read_bytes(),
    }
    try:
        left_archive = CArchive(left)
        right_archive = CArchive(right)
        details["left_entry_count"] = len(left_archive.toc)
        details["right_entry_count"] = len(right_archive.toc)
        details["entry_names_equal"] = set(left_archive.toc) == set(right_archive.toc)
        differences: list[str] = []
        for name in sorted(set(left_archive.toc) & set(right_archive.toc)):
            try:
                if left_archive.extract(name) != right_archive.extract(name):
                    differences.append(name)
            except Exception as exc:
                differences.append(f"{name} ({type(exc).__name__})")
        details["outer_content_difference_count"] = len(differences)
        details["outer_content_differences"] = differences[:20]
        details["base_library_left"] = left_archive.base_library_info()
        details["base_library_right"] = right_archive.base_library_info()
    except Exception as exc:
        details["archive_comparison_error"] = f"{type(exc).__name__}: {exc}"
    return details


# ---------------------------------------------------------------------------
# Isolated child-process scripts
# ---------------------------------------------------------------------------

_BOOTSTRAP = """\
import hashlib
import json
import os
import sys
from pathlib import Path
sys.path.insert(0, os.getcwd())
"""

_RUNTIME_DEPENDENCY_SCRIPT = _BOOTSTRAP + """\
report = {"app_imported": False, "import_error": None, "packages": {}}
try:
    import tkinter as tk
    report["tk_version"] = str(getattr(tk, "TkVersion", ""))
    from importlib import metadata
    for name in __REQUIREMENT_NAMES__:
        try:
            report["packages"][name] = metadata.version(name)
        except Exception:
            report["packages"][name] = None
    import power_plan_switcher as app
    report["app_imported"] = True
    report["app_version"] = app.APP_VERSION
    report["schema_version"] = app.CONFIG_SCHEMA_VERSION
    report["module_file"] = str(Path(app.__file__).resolve())
    report["app_dir"] = str(Path(app.APP_DIR).resolve())
    report["config_path"] = str(Path(app.CONFIG_PATH).resolve())
    report["powercfg"] = str(app.POWERCFG)
    report["powercfg_exists"] = Path(app.POWERCFG).is_file()
except Exception as exc:
    report["import_error"] = type(exc).__name__ + ": " + str(exc)
print("GATE_JSON:" + json.dumps(report, ensure_ascii=False))
"""

_DEFAULT_CONFIG_SCRIPT = _BOOTSTRAP + """\
import power_plan_switcher as app
print("GATE_JSON:" + json.dumps(app.DEFAULT_CONFIG, ensure_ascii=False))
"""

_FRESH_FIRST_RUN_SCRIPT = _BOOTSTRAP + """\
import power_plan_switcher as app
out = {"error": None}
try:
    out["app_dir"] = str(Path(app.APP_DIR).resolve())
    out["config_path"] = str(Path(app.CONFIG_PATH).resolve())
    out["state_path"] = str(Path(app.RUNTIME_STATE_PATH).resolve())
    out["initial_config_exists"] = app.CONFIG_PATH.exists()
    out["initial_state_exists"] = app.RUNTIME_STATE_PATH.exists()
    config = app.load_or_create_config()
    out["created_config_exists"] = app.CONFIG_PATH.exists()
    out["default_equals"] = config == app.DEFAULT_CONFIG
    out["schema_version"] = config.get("schema_version")
    out["state_exists_after_initial"] = app.RUNTIME_STATE_PATH.exists()
    out["files_initial"] = sorted(item.name for item in Path(app.APP_DIR).iterdir())
    config["app"]["language"] = "en"
    config["profiles"]["summer"]["settings"]["processor_min_ac_percent"] = 37
    app.write_json_atomic(app.CONFIG_PATH, config)
    out["modified"] = True
except Exception as exc:
    out["error"] = type(exc).__name__ + ": " + str(exc)
print("GATE_JSON:" + json.dumps(out, ensure_ascii=False))
"""

_FRESH_SECOND_RUN_SCRIPT = _BOOTSTRAP + """\
import power_plan_switcher as app
out = {"error": None}
try:
    before = hashlib.sha256(app.CONFIG_PATH.read_bytes()).hexdigest()
    config = app.load_or_create_config()
    after = hashlib.sha256(app.CONFIG_PATH.read_bytes()).hexdigest()
    out["config_unchanged"] = before == after
    out["language"] = config.get("app", {}).get("language")
    out["setting"] = config.get("profiles", {}).get("summer", {}).get("settings", {}).get(
        "processor_min_ac_percent"
    )
    out["schema_version"] = config.get("schema_version")
    out["state_exists"] = app.RUNTIME_STATE_PATH.exists()
    out["backups"] = sorted(
        item.name for item in Path(app.APP_DIR).glob("config-fehlerhaft-*.json")
    )
    out["files"] = sorted(item.name for item in Path(app.APP_DIR).iterdir())
except Exception as exc:
    out["error"] = type(exc).__name__ + ": " + str(exc)
print("GATE_JSON:" + json.dumps(out, ensure_ascii=False))
"""

_READ_CONFIG_SCRIPT = _BOOTSTRAP + """\
import power_plan_switcher as app
out = {"error": None}
try:
    config_path = Path(app.CONFIG_PATH)
    state_path = Path(app.RUNTIME_STATE_PATH)
    out["config_before_sha256"] = hashlib.sha256(config_path.read_bytes()).hexdigest()
    out["state_before_sha256"] = (
        hashlib.sha256(state_path.read_bytes()).hexdigest() if state_path.exists() else None
    )
    config = app.load_or_create_config()
    state = app.load_runtime_state()
    out["schema_version"] = config.get("schema_version")
    out["language"] = config.get("app", {}).get("language")
    out["hotkey"] = config.get("app", {}).get("hotkey", {}).get("key")
    out["setting"] = config.get("profiles", {}).get("summer", {}).get("settings", {}).get(
        "processor_min_ac_percent"
    )
    out["custom_section"] = config.get("custom_section")
    out["custom_setting"] = config.get("profiles", {}).get("summer", {}).get("settings", {}).get(
        "custom_setting"
    )
    out["patterns"] = config.get("app", {}).get("dynamic_switch", {}).get("load", {}).get(
        "always_process_patterns"
    )
    out["rdp_trigger"] = config.get("app", {}).get("dynamic_switch", {}).get("load", {}).get(
        "rdp_session_trigger_enabled"
    )
    out["rdp_idle_minutes"] = config.get("app", {}).get("dynamic_switch", {}).get("load", {}).get(
        "rdp_idle_minutes"
    )
    out["state_active_profile"] = state.get("active_profile_id")
    out["app_dir"] = str(Path(app.APP_DIR).resolve())
    out["module_file"] = str(Path(app.__file__).resolve())
    out["config_after_sha256"] = hashlib.sha256(config_path.read_bytes()).hexdigest()
    out["state_after_sha256"] = (
        hashlib.sha256(state_path.read_bytes()).hexdigest() if state_path.exists() else None
    )
    out["backups"] = sorted(
        item.name for item in Path(app.APP_DIR).glob("config-fehlerhaft-*.json")
    )
except Exception as exc:
    out["error"] = type(exc).__name__ + ": " + str(exc)
print("GATE_JSON:" + json.dumps(out, ensure_ascii=False))
"""


# ---------------------------------------------------------------------------
# Gate runner
# ---------------------------------------------------------------------------

class GateRunner:
    def __init__(
        self,
        root: Path,
        app_copy: Path,
        workdir: Path,
        evidence: EvidenceLog,
        source_meta: dict[str, Any],
        args: argparse.Namespace,
    ) -> None:
        self.root = root
        self.app_copy = app_copy
        self.workdir = workdir
        self.evidence = evidence
        self.source_meta = source_meta
        self.args = args
        self.results: list[dict[str, Any]] = []
        self.artifact: Path | None = None
        self.artifact_origin: str | None = None
        self.build_result: dict[str, Any] | None = None
        self.build_copy: Path | None = None
        self.repro_build_result: dict[str, Any] | None = None

    def add(
        self,
        check: str,
        scope: str,
        status: str,
        summary: str,
        *,
        duration_ms: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        if status not in STATUSES:
            raise ValueError(f"invalid gate status: {status}")
        record = {
            "check": check,
            "scope": scope,
            "status": status,
            "summary": summary,
            "duration_ms": duration_ms,
            "details": details or {},
        }
        self.results.append(record)
        self.evidence.write("check", **record)
        print(f"{status:11} {check:34} {summary}")

    def _run_json_script(
        self, cwd: Path, script: str, *, timeout: int = 60
    ) -> tuple[dict[str, Any] | None, dict[str, Any]]:
        result = run_command(
            [sys.executable, "-B", "-I", "-c", script],
            cwd,
            timeout,
            env_extra={"PYTHONHASHSEED": "0"},
        )
        report = parse_json_report(result["stdout"])
        return report, result

    def _build_candidate(self, source_root: Path, label: str) -> dict[str, Any]:
        build_copy = self.workdir / f"build-src-{label}"
        copy_isolated_tree(source_root, build_copy)
        icon = None
        if (build_copy / "logo.ico").is_file():
            icon = build_copy / "logo.ico"
        elif (build_copy / "logo.png").is_file():
            icon = build_copy / "logo.png"
        command = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--onefile",
            "--windowed",
            "--name",
            "ePlan-Switch",
            "--specpath",
            os.path.join("build", "spec"),
        ]
        if icon is not None:
            command.append(f"--icon={icon}")
        command.append(APP_FILE)
        build_env = parse_build_reproducible_env(
            (source_root / "build.bat").read_text(encoding="utf-8", errors="replace")
        )
        result = run_command(
            command,
            build_copy,
            timeout=300,
            env_extra=build_env,
            env_remove={
                "PYTHONHASHSEED",
                "PYTHONDONTWRITEBYTECODE",
                "SOURCE_DATE_EPOCH",
            },
        )
        executable = build_copy / "dist" / EXE_NAME
        return {
            "label": label,
            "build_copy": build_copy,
            "command": command,
            "build_env": build_env,
            "result": result,
            "executable": executable,
            "exists": executable.is_file(),
            "sha256": sha256_file(executable) if executable.is_file() else None,
            "size": executable.stat().st_size if executable.is_file() else None,
        }

    # -- isolated static and regression checks --------------------------------

    def check_release_consistency(self) -> None:
        started = time.monotonic()
        result = run_command(
            [sys.executable, "-B", "validate_release.py"], self.app_copy, timeout=30
        )
        ok = result["returncode"] == 0 and "release validation OK" in result["stdout"]
        self.add(
            "RG-01-release-consistency",
            "isolated",
            "PASS" if ok else "FAIL",
            "validate_release.py checks version, schema, build label and README headings."
            if ok
            else "validate_release.py failed in the isolated copy.",
            duration_ms=int((time.monotonic() - started) * 1000),
            details={
                "returncode": result["returncode"],
                "stdout": text_tail(result["stdout"], 1200),
                "stderr": text_tail(result["stderr"], 1200),
                "product_version": self.source_meta.get("app_version"),
                "config_schema": self.source_meta.get("schema_version"),
            },
        )

    def check_source_compile(self) -> None:
        started = time.monotonic()
        errors: list[str] = []
        compiled: list[str] = []
        for path in sorted(self.app_copy.rglob("*.py")):
            relative = path.relative_to(self.app_copy)
            if any(part in {".venv", "build", "dist", "__pycache__"} for part in relative.parts):
                continue
            try:
                source = path.read_bytes()
                compile(source, str(relative), "exec")
                compiled.append(str(relative))
            except Exception as exc:
                errors.append(f"{relative}: {type(exc).__name__}: {exc}")
        self.add(
            "RG-02-source-compile",
            "isolated",
            "PASS" if not errors else "FAIL",
            f"In-memory compilation succeeded for {len(compiled)} Python files."
            if not errors
            else f"In-memory compilation failed for {len(errors)} file(s).",
            duration_ms=int((time.monotonic() - started) * 1000),
            details={"compiled_count": len(compiled), "errors": errors[:20]},
        )

    def check_unit_tests(self) -> None:
        started = time.monotonic()
        result = run_command(
            [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-q"],
            self.app_copy,
            timeout=240,
        )
        output = result["stdout"] + "\n" + result["stderr"]
        ran_match = re.search(r"Ran (\d+) tests? in [0-9.]+s", output)
        skipped_match = re.search(r"skipped=(\d+)", output)
        ran = int(ran_match.group(1)) if ran_match else None
        skipped = int(skipped_match.group(1)) if skipped_match else 0
        ok = (
            result["returncode"] == 0
            and ran is not None
            and ran >= EXPECTED_UNIT_TESTS
            and skipped == 0
            and "FAILED" not in output
        )
        self.add(
            "RG-03-unit-regression",
            "isolated",
            "PASS" if ok else "FAIL",
            f"unittest discovery: ran {ran if ran is not None else 'unknown'} tests, "
            f"{skipped} skipped."
            if ok
            else "unittest discovery failed or did not meet the expected test count.",
            duration_ms=int((time.monotonic() - started) * 1000),
            details={
                "returncode": result["returncode"],
                "ran": ran,
                "skipped": skipped,
                "expected_minimum": EXPECTED_UNIT_TESTS,
                "timed_out": result["timed_out"],
                "output_tail": text_tail(output),
            },
        )

    def check_widget_self_test(self) -> None:
        started = time.monotonic()
        dotnet = shutil.which("dotnet")
        if not dotnet:
            self.add(
                "RG-04-widget-self-test",
                "isolated",
                "UNVERIFIED",
                "dotnet is unavailable; WPF widget state self-test could not run.",
                duration_ms=int((time.monotonic() - started) * 1000),
                details={"tool": "dotnet", "available": False},
            )
            return
        result = run_command(
            [
                dotnet,
                "run",
                "--project",
                "widget/EPlanTaskbarWidget/EPlanTaskbarWidget.csproj",
                "-c",
                "Release",
                "--",
                "--self-test",
            ],
            self.app_copy,
            timeout=300,
            env_extra={
                "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
                "DOTNET_NOLOGO": "1",
                "DOTNET_SKIP_FIRST_TIME_EXPERIENCE": "1",
            },
        )
        output = result["stdout"] + "\n" + result["stderr"]
        match = re.search(r"WIDGET_STATE_TESTS\s+(\d+)/(\d+)\s+PASS", output)
        passed = int(match.group(1)) if match else None
        total = int(match.group(2)) if match else None
        ok = (
            result["returncode"] == 0
            and match is not None
            and passed == total
            and total is not None
            and total >= EXPECTED_WIDGET_TESTS
        )
        self.add(
            "RG-04-widget-self-test",
            "isolated",
            "PASS" if ok else "FAIL",
            f"WPF widget state self-test: {passed}/{total} PASS."
            if ok
            else "WPF widget state self-test failed or its result marker was absent.",
            duration_ms=int((time.monotonic() - started) * 1000),
            details={
                "returncode": result["returncode"],
                "passed": passed,
                "total": total,
                "expected_minimum": EXPECTED_WIDGET_TESTS,
                "timed_out": result["timed_out"],
                "output_tail": text_tail(output),
            },
        )

    def check_performance_budget(self) -> None:
        started = time.monotonic()
        result = run_command(
            [sys.executable, "-B", "performance_benchmark.py", "--iterations", "20"],
            self.app_copy,
            timeout=180,
        )
        try:
            report = json.loads(result["stdout"])
        except json.JSONDecodeError:
            report = None
        expected_hash = sha256_file(self.app_copy / APP_FILE)
        ok = (
            result["returncode"] == 0
            and isinstance(report, dict)
            and report.get("passed") is True
            and report.get("source_sha256") == expected_hash
            and report.get("source") == APP_FILE
            and not report.get("violations")
        )
        metrics = report.get("metrics") if isinstance(report, dict) else None
        self.add(
            "RG-18-performance-budget",
            "isolated",
            "PASS" if ok else "FAIL",
            "Isolated backend performance budget passed for config load, atomic write, "
            "state roundtrip, schema migration and process matching."
            if ok
            else "Isolated backend performance budget failed or returned invalid evidence.",
            duration_ms=int((time.monotonic() - started) * 1000),
            details={
                "returncode": result["returncode"],
                "timed_out": result["timed_out"],
                "source_sha256": expected_hash,
                "budgets_ms": report.get("budgets_ms") if isinstance(report, dict) else None,
                "metrics": metrics,
                "violations": report.get("violations") if isinstance(report, dict) else None,
                "scope": report.get("scope") if isinstance(report, dict) else None,
                "non_goals": report.get("non_goals") if isinstance(report, dict) else None,
                "stderr_tail": text_tail(result["stderr"]),
                "stdout_tail": text_tail(result["stdout"]),
            },
        )

    def check_runtime_dependencies(self) -> None:
        started = time.monotonic()
        requirements_path = self.app_copy / "requirements.txt"
        requirements = parse_requirements(requirements_path.read_text(encoding="utf-8"))
        names = [item["name"] for item in requirements]
        script = _RUNTIME_DEPENDENCY_SCRIPT.replace(
            "__REQUIREMENT_NAMES__", repr(names)
        )
        report, result = self._run_json_script(self.app_copy, script, timeout=90)
        if report is None:
            self.add(
                "RG-05-runtime-dependencies",
                "isolated",
                "FAIL",
                "Runtime dependency probe did not produce a JSON report.",
                duration_ms=int((time.monotonic() - started) * 1000),
                details={
                    "returncode": result["returncode"],
                    "stdout_tail": text_tail(result["stdout"]),
                    "stderr_tail": text_tail(result["stderr"]),
                },
            )
            return
        versions = report.get("packages", {})
        unsatisfied = [
            {
                "requirement": item["raw"],
                "installed": versions.get(item["name"]),
                "specifier": item["specifier"],
            }
            for item in requirements
            if not version_satisfies(versions.get(item["name"]), item["specifier"])
        ]
        isolation_ok = (
            same_path(report.get("module_file", ""), self.app_copy / APP_FILE)
            and same_path(report.get("app_dir", ""), self.app_copy)
            and same_path(report.get("config_path", ""), self.app_copy / "config.json")
        )
        powercfg_ok = report.get("powercfg_exists") is True or sys.platform != "win32"
        ok = (
            report.get("import_error") is None
            and report.get("app_imported") is True
            and not unsatisfied
            and isolation_ok
            and powercfg_ok
        )
        self.add(
            "RG-05-runtime-dependencies",
            "isolated",
            "PASS" if ok else "FAIL",
            "Product imports from the isolated copy and installed dependencies satisfy "
            "requirements.txt."
            if ok
            else "Runtime import, dependency version or isolation check failed.",
            duration_ms=int((time.monotonic() - started) * 1000),
            details={
                "python": sys.version,
                "executable": sys.executable,
                "packages": versions,
                "requirements": requirements,
                "unsatisfied": unsatisfied,
                "app_imported": report.get("app_imported"),
                "import_error": report.get("import_error"),
                "module_file": report.get("module_file"),
                "app_dir": report.get("app_dir"),
                "config_path": report.get("config_path"),
                "powercfg": report.get("powercfg"),
                "powercfg_exists": report.get("powercfg_exists"),
                "tk_version": report.get("tk_version"),
                "app_version": report.get("app_version"),
                "schema_version": report.get("schema_version"),
                "isolation_ok": isolation_ok,
                "stdout_tail": text_tail(result["stdout"]),
                "stderr_tail": text_tail(result["stderr"]),
            },
        )

    def check_pip_check(self) -> None:
        started = time.monotonic()
        result = run_command(
            [sys.executable, "-B", "-m", "pip", "check"], self.app_copy, timeout=60
        )
        combined = (result["stdout"] + "\n" + result["stderr"]).strip()
        if result["returncode"] == 0:
            status = "PASS"
            summary = "pip check reports no broken requirements."
        elif "No module named pip" in combined:
            status = "UNVERIFIED"
            summary = "pip is unavailable; environment consistency could not be checked."
        else:
            status = "FAIL"
            summary = "pip check reports an inconsistent Python environment."
        self.add(
            "RG-06-python-environment",
            "isolated",
            status,
            summary,
            duration_ms=int((time.monotonic() - started) * 1000),
            details={
                "returncode": result["returncode"],
                "output_tail": text_tail(combined),
            },
        )

    def check_first_run(self) -> None:
        started = time.monotonic()
        fresh = self.workdir / "fresh-install"
        fresh.mkdir()
        copied = copy_runtime_files(self.app_copy, fresh)
        phase_one, first_result = self._run_json_script(
            fresh, _FRESH_FIRST_RUN_SCRIPT, timeout=60
        )
        phase_two, second_result = self._run_json_script(
            fresh, _FRESH_SECOND_RUN_SCRIPT, timeout=60
        )
        phase_one = phase_one or {}
        phase_two = phase_two or {}
        initial_files = phase_one.get("files_initial", [])
        phase_two_files = phase_two.get("files", [])
        checks = {
            "phase_one_error": phase_one.get("error"),
            "phase_two_error": phase_two.get("error"),
            "isolated_app_dir": same_path(phase_one.get("app_dir", ""), fresh),
            "initial_config_absent": phase_one.get("initial_config_exists") is False,
            "initial_state_absent": phase_one.get("initial_state_exists") is False,
            "defaults_created": phase_one.get("created_config_exists") is True,
            "defaults_equal": phase_one.get("default_equals") is True,
            "schema_matches": phase_one.get("schema_version")
            == self.source_meta.get("schema_version"),
            "no_state_created": phase_one.get("state_exists_after_initial") is False,
            "second_run_language": phase_two.get("language") == "en",
            "second_run_setting": phase_two.get("setting") == 37,
            "second_run_config_unchanged": phase_two.get("config_unchanged") is True,
            "second_run_no_state": phase_two.get("state_exists") is False,
            "no_recovery_backup": not phase_two.get("backups"),
            "no_temp_files": not any(
                name.endswith(".tmp") for name in initial_files + phase_two_files
            ),
        }
        ok = all(value is None or value is True for value in checks.values())
        self.add(
            "RG-07-first-run-simulated",
            "isolated",
            "PASS" if ok else "FAIL",
            "Fresh directory created defaults and a second start preserved user values "
            "without state or recovery files."
            if ok
            else "Fresh-install simulation found a first-run, persistence or cleanup defect.",
            duration_ms=int((time.monotonic() - started) * 1000),
            details={
                "fresh_dir": str(fresh),
                "copied_runtime_files": copied,
                "checks": checks,
                "phase_one": phase_one,
                "phase_two": phase_two,
                "phase_one_returncode": first_result["returncode"],
                "phase_two_returncode": second_result["returncode"],
                "phase_one_stderr": text_tail(first_result["stderr"]),
                "phase_two_stderr": text_tail(second_result["stderr"]),
            },
        )

    def _default_config(self) -> dict[str, Any] | None:
        generator = self.workdir / "fixture-generator"
        generator.mkdir()
        copy_runtime_files(self.app_copy, generator)
        report, _result = self._run_json_script(generator, _DEFAULT_CONFIG_SCRIPT, timeout=60)
        return report if isinstance(report, dict) else None

    def check_upgrade_and_rollback(self) -> None:
        started = time.monotonic()
        defaults = self._default_config()
        if defaults is None:
            self.add(
                "RG-08-upgrade-rollback-simulated",
                "isolated",
                "FAIL",
                "Could not obtain DEFAULT_CONFIG for the upgrade fixture.",
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            self.add_downgrade_boundary(None, None)
            return

        baseline_origin = "git HEAD"
        baseline = self._git_head_source()
        if baseline is None:
            baseline_origin = "candidate copy (no usable git baseline)"
            baseline = (self.app_copy / APP_FILE).read_bytes()
        candidate = (self.app_copy / APP_FILE).read_bytes()
        upgrade_dir = self.workdir / "upgrade-install"
        upgrade_dir.mkdir()
        copy_runtime_files(self.app_copy, upgrade_dir)
        (upgrade_dir / APP_FILE).write_bytes(baseline)

        legacy = copy.deepcopy(defaults)
        legacy["schema_version"] = 6
        legacy["custom_section"] = {"keep": True}
        legacy["app"]["language"] = "en"
        legacy["app"]["hotkey"]["key"] = "F11"
        legacy["profiles"]["summer"]["settings"]["processor_min_ac_percent"] = "33"
        legacy["profiles"]["summer"]["settings"]["custom_setting"] = "kept"
        legacy["app"]["dynamic_switch"]["mode"] = "load"
        legacy["app"]["dynamic_switch"]["load"]["always_process_patterns"] = [
            "RDPClip.exe",
            "custom.exe",
        ]
        legacy["app"]["dynamic_switch"]["load"].pop("rdp_session_trigger_enabled", None)
        legacy["app"]["dynamic_switch"]["load"].pop("rdp_idle_minutes", None)
        legacy_config_path = upgrade_dir / "config.json"
        legacy_state_path = upgrade_dir / "state.json"
        legacy_config_path.write_bytes(
            (json.dumps(legacy, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        )
        legacy_state_path.write_bytes(
            (
                json.dumps(
                    {
                        "schema_version": 1,
                        "active_profile_id": "summer",
                        "windows_plan_guid": "381b4222-f694-41f0-9685-ff5bb260df2e",
                        "apply_status": "success",
                        "profile_fingerprint": "legacy",
                        "updated_at_utc": "2026-01-01T00:00:00Z",
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n"
            ).encode("utf-8")
        )
        seeded_config_sha = sha256_file(legacy_config_path)
        seeded_state_sha = sha256_file(legacy_state_path)

        before, before_result = self._run_json_script(
            upgrade_dir, _READ_CONFIG_SCRIPT, timeout=60
        )
        (upgrade_dir / APP_FILE).write_bytes(candidate)
        after, after_result = self._run_json_script(
            upgrade_dir, _READ_CONFIG_SCRIPT, timeout=60
        )
        (upgrade_dir / APP_FILE).write_bytes(baseline)
        rollback, rollback_result = self._run_json_script(
            upgrade_dir, _READ_CONFIG_SCRIPT, timeout=60
        )
        before = before or {}
        after = after or {}
        rollback = rollback or {}
        checks = {
            "baseline_error": before.get("error"),
            "candidate_error": after.get("error"),
            "rollback_error": rollback.get("error"),
            "baseline_reads_legacy": before.get("schema_version")
            == self.source_meta.get("schema_version"),
            "candidate_schema": after.get("schema_version")
            == self.source_meta.get("schema_version"),
            "candidate_language_preserved": after.get("language") == "en",
            "candidate_hotkey_preserved": after.get("hotkey") == "F11",
            "candidate_setting_preserved": str(after.get("setting")) == "33",
            "candidate_custom_setting_preserved": after.get("custom_setting") == "kept",
            "candidate_custom_section_preserved": after.get("custom_section")
            == {"keep": True},
            "rdpclip_filtered": after.get("patterns") == ["custom.exe"],
            "rdp_defaults_added": after.get("rdp_trigger") is True
            and after.get("rdp_idle_minutes") == 5,
            "runtime_state_preserved": after.get("state_active_profile") == "summer",
            "candidate_config_unchanged": after.get("config_before_sha256")
            == seeded_config_sha
            and after.get("config_after_sha256") == seeded_config_sha,
            "candidate_state_unchanged": after.get("state_before_sha256")
            == seeded_state_sha
            and after.get("state_after_sha256") == seeded_state_sha,
            "no_recovery_backup": not after.get("backups"),
            "rollback_schema": rollback.get("schema_version")
            == self.source_meta.get("schema_version"),
            "rollback_config_unchanged": rollback.get("config_after_sha256")
            == seeded_config_sha,
            "rollback_state_unchanged": rollback.get("state_after_sha256")
            == seeded_state_sha,
            "rollback_runtime_state": rollback.get("state_active_profile") == "summer",
        }
        ok = all(value is None or value is True for value in checks.values())
        self.add(
            "RG-08-upgrade-rollback-simulated",
            "isolated",
            "PASS" if ok else "FAIL",
            "Legacy config/state survived code replacement; migration preserved user data "
            "and rollback left both files untouched."
            if ok
            else "Simulated upgrade or file-level rollback changed or lost user data.",
            duration_ms=int((time.monotonic() - started) * 1000),
            details={
                "baseline_origin": baseline_origin,
                "baseline_sha256": sha256_bytes(baseline),
                "candidate_sha256": sha256_bytes(candidate),
                "baseline_differs": baseline != candidate,
                "seeded_config_sha256": seeded_config_sha,
                "seeded_state_sha256": seeded_state_sha,
                "checks": checks,
                "before": before,
                "after": after,
                "rollback": rollback,
                "before_returncode": before_result["returncode"],
                "after_returncode": after_result["returncode"],
                "rollback_returncode": rollback_result["returncode"],
                "stderr_tail": text_tail(
                    before_result["stderr"]
                    + "\n"
                    + after_result["stderr"]
                    + "\n"
                    + rollback_result["stderr"]
                ),
            },
        )
        self.add_downgrade_boundary(baseline_origin, defaults)

    def add_downgrade_boundary(
        self, baseline_origin: str | None, defaults: dict[str, Any] | None
    ) -> None:
        self.add(
            "RW-06-downgrade-after-save",
            "production",
            "UNVERIFIED",
            "No prior release binary, tag or older schema contract is available to prove "
            "downgrade after the candidate saves schema 8.",
            details={
                "baseline_origin": baseline_origin,
                "candidate_schema": self.source_meta.get("schema_version"),
                "reason": "Repository has no release tags/artifacts; HEAD baseline also "
                "declares the candidate schema, so it is not an older release.",
                "defaults_available": defaults is not None,
            },
        )

    def _git_head_source(self) -> bytes | None:
        if not (self.root / ".git").exists():
            return None
        try:
            result = subprocess.run(
                ["git", "-C", str(self.root), "show", f"HEAD:{APP_FILE}"],
                capture_output=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if result.returncode != 0 or not result.stdout or b"APP_VERSION" not in result.stdout:
            return None
        return result.stdout

    def check_fault_injection(self) -> None:
        started = time.monotonic()
        result = run_command(
            [sys.executable, "-B", "-m", "unittest", "tests.test_release_hardening", "-q"],
            self.app_copy,
            timeout=120,
        )
        output = result["stdout"] + "\n" + result["stderr"]
        ran_match = re.search(r"Ran (\d+) tests? in [0-9.]+s", output)
        ran = int(ran_match.group(1)) if ran_match else None
        ok = (
            result["returncode"] == 0
            and ran is not None
            and ran >= EXPECTED_HARDENING_TESTS
            and "FAILED" not in output
        )
        self.add(
            "RG-09-fault-injection-hardening",
            "isolated",
            "PASS" if ok else "FAIL",
            f"Fault-injection and hardening suite: {ran if ran is not None else 'unknown'} "
            "tests."
            if ok
            else "Fault-injection or hardening suite failed.",
            duration_ms=int((time.monotonic() - started) * 1000),
            details={
                "returncode": result["returncode"],
                "ran": ran,
                "expected_minimum": EXPECTED_HARDENING_TESTS,
                "output_tail": text_tail(output),
            },
        )

    def check_dependency_pinning(self) -> None:
        started = time.monotonic()
        text = (self.app_copy / "requirements.txt").read_text(encoding="utf-8")
        requirements = parse_requirements(text)
        unpinned = [
            item["raw"]
            for item in requirements
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*\s*==\s*[^,;\s]+", item["raw"])
        ]
        missing_hashes = [item["raw"] for item in requirements if not item["hashes"]]
        hashed = any(item["hashes"] for item in requirements)
        require_hashes = "--require-hashes" in text
        lock_files = sorted(
            path.name
            for pattern in ("requirements*.lock", "requirements.lock*", "*.lock")
            for path in self.app_copy.glob(pattern)
            if path.is_file()
        )
        all_hashed = bool(requirements) and not missing_hashes
        ok = bool(requirements) and not unpinned and hashed and require_hashes and all_hashed
        self.add(
            "RG-10-dependency-pinning",
            "isolated",
            "PASS" if ok else "FAIL",
            "requirements.txt is exactly pinned and hash-locked."
            if ok
            else "requirements.txt is not exactly pinned/hash-locked; release builds can "
            "resolve different dependency bytes.",
            duration_ms=int((time.monotonic() - started) * 1000),
            details={
                "requirements": requirements,
                "unpinned_or_ranged": unpinned,
                "hashes_present": hashed,
                "require_hashes_present": require_hashes,
                "requirements_missing_hashes": missing_hashes,
                "all_requirements_hashed": all_hashed,
                "lock_files": lock_files,
                "remediation": "Generate a hash-locked requirements file from a verified "
                "wheelhouse; the offline environment cannot produce verified hashes.",
            },
        )

    def check_build_hygiene(self) -> None:
        started = time.monotonic()
        text = (self.app_copy / "build.bat").read_text(encoding="utf-8", errors="replace")
        pause_lines = [
            line.strip()
            for line in text.splitlines()
            if re.match(r"^\s*pause\b", line, flags=re.IGNORECASE)
        ]
        starts_explorer = bool(
            re.search(r'^\s*start\s+""\s+.*\bdist\b', text, flags=re.IGNORECASE | re.MULTILINE)
        )
        pip_upgrade = bool(re.search(r"pip\s+install\s+--upgrade\s+pip", text, flags=re.IGNORECASE))
        pip_requirements = bool(
            re.search(r"pip\s+install\b[^\r\n]*-r\s+requirements\.txt", text, flags=re.IGNORECASE)
        )
        unattended = not pause_lines and not starts_explorer and not pip_upgrade
        self.add(
            "RG-11-build-automation-hygiene",
            "isolated",
            "PASS" if unattended else "FAIL",
            "build.bat can run unattended."
            if unattended
            else "build.bat is interactive and not CI-safe: pause/Explorer start or a "
            "floating pip bootstrap remains.",
            duration_ms=int((time.monotonic() - started) * 1000),
            details={
                "pause_count": len(pause_lines),
                "pause_lines": pause_lines,
                "starts_explorer": starts_explorer,
                "pip_upgrade": pip_upgrade,
                "pip_requirements": pip_requirements,
                "reproducible_env": parse_build_reproducible_env(text),
                "unattended": unattended,
                "build_script_executed_by_gate": False,
            },
        )

    def check_config_copy_hazard(self) -> None:
        started = time.monotonic()
        text = (self.app_copy / "build.bat").read_text(encoding="utf-8", errors="replace")
        copy_line = next(
            (
                line.strip()
                for line in text.splitlines()
                if re.search(r"\bcopy\s+/y\s+.*config\.json.*dist\\config\.json", line, re.IGNORECASE)
            ),
            None,
        )
        sidecars = [
            line.strip()
            for line in text.splitlines()
            if re.search(r"\bcopy\s+/y\s+.*\bdist\\", line, re.IGNORECASE)
        ]
        config_guard = re.search(
            r'if\s+exist\s+"dist\\config\.json"',
            text,
            flags=re.IGNORECASE,
        )
        dist_removal = re.search(r'rmdir\s+/s\s+/q\s+"dist"', text, flags=re.IGNORECASE)
        guard_before_dist_removal = bool(
            config_guard and (dist_removal is None or config_guard.start() < dist_removal.start())
        )
        ok = copy_line is None and guard_before_dist_removal
        self.add(
            "RG-12-config-overwrite-hazard",
            "isolated",
            "PASS" if ok else "FAIL",
            "build.bat does not copy config.json into dist and refuses to delete a config there."
            if ok
            else "build.bat copies config.json into dist or deletes dist\\config.json "
            "during cleanup without a guard.",
            duration_ms=int((time.monotonic() - started) * 1000),
            details={
                "config_copy_command": copy_line,
                "distribution_copy_commands": sidecars,
                "dist_config_deletion_guard": config_guard.group(0) if config_guard else None,
                "guard_before_dist_removal": guard_before_dist_removal,
                "whole_folder_deployment_overwrites_config": copy_line is not None,
                "installer_or_upgrade_guard_present": guard_before_dist_removal,
            },
        )

    # -- build and artifact checks -------------------------------------------

    def check_build(self) -> None:
        started = time.monotonic()
        if self.args.artifact:
            artifact = Path(self.args.artifact)
            if not artifact.is_absolute():
                artifact = (self.root / artifact).resolve()
            if artifact.is_file():
                self.artifact = artifact
                self.artifact_origin = "external artifact"
                self.add(
                    "RG-13-isolated-build",
                    "isolated",
                    "UNVERIFIED",
                    "External artifact supplied; the gate did not execute its own build.",
                    duration_ms=int((time.monotonic() - started) * 1000),
                    details={"artifact": str(artifact), "sha256": sha256_file(artifact)},
                )
            else:
                self.add(
                    "RG-13-isolated-build",
                    "isolated",
                    "FAIL",
                    "The requested external artifact does not exist.",
                    duration_ms=int((time.monotonic() - started) * 1000),
                    details={"artifact": str(artifact)},
                )
            return
        if self.args.skip_build:
            self.add(
                "RG-13-isolated-build",
                "isolated",
                "UNVERIFIED",
                "Build skipped by --skip-build; no candidate artifact was produced.",
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            return
        build = self._build_candidate(self.root, "1")
        self.build_result = build
        self.build_copy = build["build_copy"]
        result = build["result"]
        if build["exists"]:
            self.artifact = build["executable"]
            self.artifact_origin = "gate build"
        ok = result["returncode"] == 0 and build["exists"]
        self.add(
            "RG-13-isolated-build",
            "isolated",
            "PASS" if ok else "FAIL",
            "PyInstaller built the one-file GUI candidate from an isolated copy."
            if ok
            else "PyInstaller candidate build failed or produced no EXE.",
            duration_ms=int((time.monotonic() - started) * 1000),
            details={
                "command": build["command"],
                "build_copy": str(build["build_copy"]),
                "returncode": result["returncode"],
                "timed_out": result["timed_out"],
                "artifact": str(build["executable"]) if build["exists"] else None,
                "size": build["size"],
                "sha256": build["sha256"],
                "mirrors_build_bat_flags": [
                    "--noconfirm",
                    "--clean",
                    "--onefile",
                    "--windowed",
                    "--name ePlan-Switch",
                    "--specpath build\\spec",
                    "icon when logo.ico/logo.png exists",
                ],
                "build_bat_steps_not_executed": [
                    "virtualenv creation and hash-locked pip install",
                    "validate_release.py",
                    "copy sidecars into dist",
                ],
                "output_tail": text_tail(result["stdout"] + "\n" + result["stderr"]),
            },
        )

    def _artifact_or_skip(self, check: str) -> bool:
        if self.artifact is None or not self.artifact.is_file():
            self.add(
                check,
                "isolated",
                "UNVERIFIED",
                "No candidate artifact is available for this artifact-level check.",
            )
            return False
        return True

    def check_artifact_pe(self) -> None:
        started = time.monotonic()
        if not self._artifact_or_skip("RG-14-artifact-pe-structure"):
            return
        info = inspect_pe(self.artifact)
        ok = (
            info.get("valid") is True
            and info.get("machine") == 0x8664
            and info.get("is_pe32_plus") is True
            and info.get("subsystem") == 2
            and int(info.get("file_size", 0)) >= 1_000_000
        )
        self.add(
            "RG-14-artifact-pe-structure",
            "isolated",
            "PASS" if ok else "FAIL",
            "Artifact has a valid PE32+ x64 Windows GUI header and plausible size."
            if ok
            else "Artifact header is invalid or does not match the expected x64 Windows GUI "
            "shape.",
            duration_ms=int((time.monotonic() - started) * 1000),
            details=info,
        )

    def check_artifact_bytecode(self) -> None:
        started = time.monotonic()
        if not self._artifact_or_skip("RG-15-artifact-embedded-bytecode"):
            return
        source_bytes = (self.app_copy / APP_FILE).read_bytes()
        module_name = APP_FILE[:-3]
        try:
            archive = CArchive(self.artifact)
            entry = archive.toc.get(module_name)
            if entry is None:
                raise KeyError(f"main-script entry {module_name!r} not found")
            embedded = marshal.loads(archive.extract(module_name))
            compiled = compile(source_bytes, APP_FILE, "exec")
            source_digest = code_digest(compiled)
            embedded_digest = code_digest(embedded)
            source_objects = walk_code(compiled)
            embedded_objects = walk_code(embedded)
            source_names = sorted(item.co_name for item in source_objects)
            embedded_names = sorted(item.co_name for item in embedded_objects)
            checks = {
                "module_bytecode_equal": compiled.co_code == embedded.co_code,
                "module_names_equal": compiled.co_names == embedded.co_names,
                "module_constant_count_equal": len(compiled.co_consts) == len(embedded.co_consts),
                "recursive_code_digest_equal": source_digest == embedded_digest,
                "code_object_count_equal": len(source_objects) == len(embedded_objects),
                "function_names_equal": source_names == embedded_names,
            }
            build_source = self.build_copy / APP_FILE if self.build_copy else None
            build_source_sha = (
                sha256_file(build_source) if build_source and build_source.is_file() else None
            )
            if build_source_sha is not None:
                checks["source_sha256_matches_build_input"] = (
                    sha256_bytes(source_bytes) == build_source_sha
                )
            ok = all(checks.values())
            details = {
                "archive_entry": entry,
                "source_sha256": sha256_bytes(source_bytes),
                "build_source_sha256": build_source_sha,
                "build_source_checked": build_source_sha is not None,
                "source_code_objects": len(source_objects),
                "embedded_code_objects": len(embedded_objects),
                "source_code_digest": source_digest,
                "embedded_code_digest": embedded_digest,
                "checks": checks,
                "artifact_sha256": sha256_file(self.artifact),
            }
        except Exception as exc:
            ok = False
            details = {
                "error": f"{type(exc).__name__}: {exc}",
                "artifact_sha256": sha256_file(self.artifact),
            }
        self.add(
            "RG-15-artifact-embedded-bytecode",
            "isolated",
            "PASS" if ok else "FAIL",
            "Embedded main-module bytecode matches the candidate source recursively."
            if ok
            else "Embedded bytecode is missing or differs from the candidate source.",
            duration_ms=int((time.monotonic() - started) * 1000),
            details=details,
        )

    def check_artifact_signature(self) -> None:
        started = time.monotonic()
        if not self._artifact_or_skip("RG-16-artifact-signature"):
            return
        info = inspect_pe(self.artifact)
        if not info.get("valid"):
            self.add(
                "RG-16-artifact-signature",
                "isolated",
                "FAIL",
                "Artifact header is invalid; signature state cannot be trusted.",
                duration_ms=int((time.monotonic() - started) * 1000),
                details=info,
            )
            return
        if info.get("signed"):
            self.add(
                "RG-16-artifact-signature",
                "isolated",
                "UNVERIFIED",
                "Authenticode certificate table is present, but its trust chain and "
                "timestamp were not independently verified.",
                duration_ms=int((time.monotonic() - started) * 1000),
                details=info,
            )
        else:
            self.add(
                "RG-16-artifact-signature",
                "isolated",
                "FAIL",
                "Artifact has no Authenticode signature; release artifact is unsigned.",
                duration_ms=int((time.monotonic() - started) * 1000),
                details=info,
            )

    def check_reproducibility(self) -> None:
        started = time.monotonic()
        if self.build_result is None or not self.build_result.get("exists"):
            self.add(
                "RG-17-build-reproducibility",
                "isolated",
                "UNVERIFIED",
                "Reproducibility requires two successful gate builds; no first build is "
                "available.",
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            return
        build_env = self.build_result.get("build_env") or {}
        required_env = {"PYTHONHASHSEED", "SOURCE_DATE_EPOCH"}
        missing_env = sorted(required_env - set(build_env))
        if missing_env:
            self.add(
                "RG-17-build-reproducibility",
                "isolated",
                "FAIL",
                "build.bat does not pin PYTHONHASHSEED and SOURCE_DATE_EPOCH; the "
                "reproducible build environment is incomplete.",
                duration_ms=int((time.monotonic() - started) * 1000),
                details={
                    "build_environment": build_env,
                    "missing_environment": missing_env,
                },
            )
            return
        second = self._build_candidate(self.root, "2")
        self.repro_build_result = second
        result = second["result"]
        if not second["exists"] or result["returncode"] != 0:
            self.add(
                "RG-17-build-reproducibility",
                "isolated",
                "FAIL",
                "Second isolated build failed; byte-for-byte reproducibility is not met.",
                duration_ms=int((time.monotonic() - started) * 1000),
                details={
                    "returncode": result["returncode"],
                    "timed_out": result["timed_out"],
                    "output_tail": text_tail(result["stdout"] + "\n" + result["stderr"]),
                },
            )
            return
        comparison = compare_artifacts(self.build_result["executable"], second["executable"])
        ok = comparison.get("byte_identical") is True
        self.add(
            "RG-17-build-reproducibility",
            "isolated",
            "PASS" if ok else "FAIL",
            "Two independent clean builds produced byte-identical EXEs."
            if ok
            else "Two independent clean builds produced different EXEs.",
            duration_ms=int((time.monotonic() - started) * 1000),
            details={
                "first": self.build_result["sha256"],
                "second": second["sha256"],
                "first_size": self.build_result["size"],
                "second_size": second["size"],
                "comparison": comparison,
                "build_environment": build_env,
                "build_environment_source": "build.bat",
            },
        )

    # -- production boundary and final verdict -------------------------------

    def add_production_boundaries(self) -> None:
        boundaries = [
            (
                "RW-01-real-power-plan-io",
                "NOT COVERED",
                "Reading or changing active Windows power plans and powercfg effects is "
                "prohibited by the project safety boundary.",
                {
                    "authorization_required": True,
                    "not_run": True,
                    "reason": "No separate authorization for productive power-plan/registry "
                    "acceptance.",
                },
            ),
            (
                "RW-02-real-registry-autostart",
                "NOT COVERED",
                "HKCU autostart, taskbar widget registration and their rollback were not "
                "executed against a real user profile.",
                {"authorization_required": True, "not_run": True},
            ),
            (
                "RW-03-real-tray-gui-hotkey-widget",
                "NOT COVERED",
                "Real tray icon, popup, hotkey and WPF taskbar-widget behavior were not "
                "exercised on a physical Windows desktop.",
                {"authorization_required": True, "not_run": True},
            ),
            (
                "RW-04-productive-install-upgrade-reboot",
                "NOT COVERED",
                "Fresh productive installation, in-place upgrade, reboot persistence and "
                "single-instance behavior were not executed.",
                {"authorization_required": True, "not_run": True},
            ),
            (
                "RW-05-built-exe-smoke-launch",
                "NOT COVERED",
                "The built EXE was not launched; doing so would create real tray/GUI "
                "side effects and is outside the authorized isolated scope.",
                {"authorization_required": True, "not_run": True},
            ),
            (
                "RW-08-real-widget-integration",
                "NOT COVERED",
                "Widget state self-tests do not prove real taskbar hosting, ePlan profile "
                "switching or cross-process event delivery.",
                {"authorization_required": True, "not_run": True},
            ),
        ]
        for check, status, summary, details in boundaries:
            self.add(check, "production", status, summary, details=details)

    def verdict(self) -> tuple[str, str, list[str], list[str], list[str]]:
        isolated = [item for item in self.results if item["scope"] == "isolated"]
        failed = [item["check"] for item in self.results if item["status"] == "FAIL"]
        unverified = [
            item["check"] for item in self.results if item["status"] == "UNVERIFIED"
        ]
        not_covered = [
            item["check"] for item in self.results if item["status"] == "NOT COVERED"
        ]
        isolated_failed = [item["check"] for item in isolated if item["status"] == "FAIL"]
        isolated_incomplete = [
            item["check"]
            for item in isolated
            if item["status"] in {"UNVERIFIED", "NOT COVERED"}
        ]
        if isolated_failed:
            isolated_verdict = "FAIL"
        elif isolated_incomplete:
            isolated_verdict = "INCOMPLETE"
        else:
            isolated_verdict = "PASS"
        production_go = not failed and not unverified and not not_covered
        production_verdict = "GO" if production_go else "NO-GO"
        return isolated_verdict, production_verdict, failed, unverified, not_covered

    def run(self) -> None:
        self.check_release_consistency()
        self.check_source_compile()
        self.check_unit_tests()
        self.check_widget_self_test()
        self.check_performance_budget()
        self.check_runtime_dependencies()
        self.check_pip_check()
        self.check_first_run()
        self.check_upgrade_and_rollback()
        self.check_fault_injection()
        self.check_dependency_pinning()
        self.check_build_hygiene()
        self.check_config_copy_hazard()
        self.check_build()
        self.check_artifact_pe()
        self.check_artifact_bytecode()
        self.check_artifact_signature()
        self.check_reproducibility()
        self.add_production_boundaries()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run isolated ePlan Switch release gates and write JSONL evidence."
    )
    parser.add_argument(
        "--skip-build",
        action="store_true",
        help="skip the isolated PyInstaller build and dependent artifact checks",
    )
    parser.add_argument(
        "--artifact",
        type=Path,
        help="verify an existing EXE instead of building one (relative to repository root)",
    )
    parser.add_argument(
        "--evidence",
        type=Path,
        help="JSONL evidence path; defaults to reviews/evidence/release_gate_<run>.jsonl",
    )
    parser.add_argument(
        "--keep-workdir",
        action="store_true",
        help="keep the isolated temporary work directory for inspection",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    root = Path(__file__).resolve().parent
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    source_path = root / APP_FILE
    source_meta_raw = source_constants(source_path)
    source_meta = {
        "app_version": source_meta_raw.get("APP_VERSION"),
        "schema_version": source_meta_raw.get("CONFIG_SCHEMA_VERSION"),
        "runtime_state_schema": source_meta_raw.get("RUNTIME_STATE_SCHEMA_VERSION"),
        "source_sha256": sha256_file(source_path),
        "source_size": source_path.stat().st_size,
    }
    if args.evidence is None:
        evidence_path = root / "reviews" / "evidence" / f"release_gate_{run_id}.jsonl"
    else:
        evidence_path = args.evidence
        if not evidence_path.is_absolute():
            evidence_path = (root / evidence_path).resolve()
    workdir = Path(tempfile.mkdtemp(prefix="eplan-release-gate-"))
    evidence = EvidenceLog(evidence_path, run_id, str(source_meta["app_version"]))
    runner: GateRunner | None = None
    exit_code = 2
    try:
        app_copy = workdir / "app"
        copy_isolated_tree(root, app_copy)
        evidence.write(
            "gate_start",
            root=str(root),
            workdir=str(workdir),
            source=source_meta,
            requirements=(root / "requirements.txt").read_text(encoding="utf-8"),
            python=sys.version,
            executable=sys.executable,
            platform=platform.platform(),
            skip_build=args.skip_build,
            artifact=str(args.artifact) if args.artifact else None,
        )
        runner = GateRunner(
            root=root,
            app_copy=app_copy,
            workdir=workdir,
            evidence=evidence,
            source_meta=source_meta,
            args=args,
        )
        runner.run()
        isolated_verdict, production_verdict, failed, unverified, not_covered = runner.verdict()
        counts: dict[str, int] = {}
        for result in runner.results:
            counts[result["status"]] = counts.get(result["status"], 0) + 1
        evidence.write(
            "gate_end",
            isolated_verdict=isolated_verdict,
            production_verdict=production_verdict,
            failed_checks=failed,
            unverified_checks=unverified,
            not_covered_checks=not_covered,
            counts=counts,
            evidence_path=str(evidence_path),
            kept_workdir=str(workdir) if args.keep_workdir else None,
        )
        print()
        print(f"Isolated verdict: {isolated_verdict}")
        print(f"Production verdict: {production_verdict}")
        print(f"Evidence: {evidence_path}")
        if failed:
            print("Failed: " + ", ".join(failed))
        if unverified:
            print("Unverified: " + ", ".join(unverified))
        if not_covered:
            print("Not covered: " + ", ".join(not_covered))
        exit_code = 0 if production_verdict == "GO" else 1
    except Exception as exc:
        traceback_text = traceback.format_exc()
        evidence.write(
            "gate_error",
            error_type=type(exc).__name__,
            error=str(exc),
            traceback=text_tail(traceback_text, 8000),
        )
        print(f"Gate internal error: {type(exc).__name__}: {exc}", file=sys.stderr)
        exit_code = 2
    finally:
        evidence.close()
        if args.keep_workdir:
            print(f"Work directory kept: {workdir}")
        else:
            shutil.rmtree(workdir, ignore_errors=True)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
