from __future__ import annotations

import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def assigned_literal(tree: ast.AST, name: str):
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    return ast.literal_eval(node.value)
    raise RuntimeError(f"Missing assignment: {name}")


def main() -> int:
    required = [
        "power_plan_switcher.py",
        "config.json",
        "VERSION.txt",
        "build.bat",
        "README.md",
        "README_EN.md",
        "requirements.txt",
    ]
    missing = [name for name in required if not (ROOT / name).exists()]
    if missing:
        raise RuntimeError("Missing release files: " + ", ".join(missing))

    source = (ROOT / "power_plan_switcher.py").read_text(encoding="utf-8")
    tree = ast.parse(source, filename="power_plan_switcher.py")
    app_version = str(assigned_literal(tree, "APP_VERSION"))
    schema_version = int(assigned_literal(tree, "CONFIG_SCHEMA_VERSION"))

    version_file = (ROOT / "VERSION.txt").read_text(encoding="utf-8").strip()
    if version_file != app_version:
        raise RuntimeError(f"VERSION.txt={version_file!r}, APP_VERSION={app_version!r}")

    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8-sig"))
    if int(config.get("schema_version", -1)) != schema_version:
        raise RuntimeError(
            f"config.json schema={config.get('schema_version')!r}, CONFIG_SCHEMA_VERSION={schema_version}"
        )

    build_text = (ROOT / "build.bat").read_text(encoding="utf-8", errors="replace")
    if f"v{app_version}" not in build_text:
        raise RuntimeError("build.bat version does not match APP_VERSION")

    for readme_name in ("README.md", "README_EN.md"):
        first_line = (ROOT / readme_name).read_text(encoding="utf-8").splitlines()[0]
        if app_version not in first_line:
            raise RuntimeError(f"{readme_name} heading does not contain {app_version}")

    print(f"ePlan Switch {app_version}: release validation OK")
    print(f"Config schema: {schema_version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
