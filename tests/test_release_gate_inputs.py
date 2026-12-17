"""Regression tests for release-gate parsing of build inputs (no OS side effects)."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import release_gate as gate


class RequirementParsingTests(unittest.TestCase):
    def test_continuation_lines_are_joined_and_hashes_extracted(self):
        text = (
            "# lock file\n"
            "--require-hashes\n"
            "--only-binary=:all:\n"
            "Pillow==12.3.0 \\\n"
            "    --hash=sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n"
            "pystray==0.19.5 \\\n"
            "    --hash=sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb \\\n"
            "    --hash=sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc\n"
            "six==1.17.0 --hash=sha256:dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd\n"
        )
        requirements = gate.parse_requirements(text)
        self.assertEqual([item["name"] for item in requirements], ["Pillow", "pystray", "six"])
        self.assertEqual(
            [item["raw"] for item in requirements],
            ["Pillow==12.3.0", "pystray==0.19.5", "six==1.17.0"],
        )
        self.assertEqual(
            [item["specifier"] for item in requirements],
            ["==12.3.0", "==0.19.5", "==1.17.0"],
        )
        self.assertTrue(all(len(item["hashes"]) >= 1 for item in requirements))
        self.assertEqual(len(requirements[1]["hashes"]), 2)
        self.assertTrue(gate.version_satisfies("12.3.0", requirements[0]["specifier"]))
        self.assertFalse(gate.version_satisfies("12.3.1", requirements[0]["specifier"]))

    def test_repository_requirements_are_exactly_pinned_and_hashed(self):
        requirements = gate.parse_requirements(
            (ROOT / "requirements.txt").read_text(encoding="utf-8")
        )
        self.assertGreaterEqual(len(requirements), 3)
        for item in requirements:
            self.assertRegex(item["raw"], r"^[A-Za-z0-9][A-Za-z0-9._-]*==[^,;\s]+$")
            self.assertRegex(item["specifier"], r"^==[^,;\s]+$")
            self.assertTrue(item["hashes"], f"missing hash for {item['raw']}")
            for value in item["hashes"]:
                self.assertRegex(value, r"^sha256:[0-9a-f]{64}$")


class BuildInputContractTests(unittest.TestCase):
    def test_reproducible_environment_is_parsed_from_build_bat(self):
        text = (
            "@echo off\n"
            'set "PYTHONHASHSEED=0"\n'
            'set "SOURCE_DATE_EPOCH=1797379200"\n'
            'set "PYTHONDONTWRITEBYTECODE=1"\n'
        )
        self.assertEqual(
            gate.parse_build_reproducible_env(text),
            {
                "PYTHONHASHSEED": "0",
                "SOURCE_DATE_EPOCH": "1797379200",
                "PYTHONDONTWRITEBYTECODE": "1",
            },
        )

    def test_repository_build_bat_is_unattended_and_config_safe(self):
        text = (ROOT / "build.bat").read_text(encoding="utf-8", errors="replace")
        self.assertIsNone(re.search(r"^\s*pause\b", text, flags=re.IGNORECASE | re.MULTILINE))
        self.assertIsNone(
            re.search(r'^\s*start\s+""\s+.*\bdist\b', text, flags=re.IGNORECASE | re.MULTILINE)
        )
        self.assertIsNone(re.search(r"pip\s+install\s+--upgrade\s+pip", text, flags=re.IGNORECASE))
        self.assertIsNone(
            re.search(r"\bcopy\s+/y\s+.*config\.json.*dist\\config\.json", text, flags=re.IGNORECASE)
        )
        self.assertRegex(text, r"pip\s+install\b[^\r\n]*-r\s+requirements\.txt")
        guard = re.search(
            r'if\s+exist\s+"dist\\config\.json"', text, flags=re.IGNORECASE
        )
        removal = re.search(r'rmdir\s+/s\s+/q\s+"dist"', text, flags=re.IGNORECASE)
        self.assertIsNotNone(guard)
        self.assertIsNotNone(removal)
        self.assertLess(guard.start(), removal.start())
        self.assertEqual(
            gate.parse_build_reproducible_env(text),
            {
                "PYTHONHASHSEED": "0",
                "SOURCE_DATE_EPOCH": "1797379200",
                "PYTHONDONTWRITEBYTECODE": "1",
            },
        )


if __name__ == "__main__":
    unittest.main()
