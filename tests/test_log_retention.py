"""Bounded ePlan log files, without affecting profile persistence."""
import logging
import sys
import tempfile
import unittest
from logging.handlers import RotatingFileHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import power_plan_switcher as app


class LogRetentionTests(unittest.TestCase):
    def test_runtime_logging_has_bounded_rotation(self):
        handlers = [
            h for h in logging.getLogger().handlers
            if isinstance(h, RotatingFileHandler) and Path(h.baseFilename) == app.LOG_PATH
        ]
        self.assertEqual(len(handlers), 1)
        self.assertEqual(handlers[0].maxBytes, 2 * 1024 * 1024)
        self.assertEqual(handlers[0].backupCount, 2)

    def test_rotation_keeps_only_current_and_two_backups(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "eplan-test.log"
            writer = RotatingFileHandler(path, maxBytes=200, backupCount=2, encoding="utf-8")
            writer.setFormatter(logging.Formatter("%(message)s"))
            try:
                for i in range(180):
                    writer.emit(logging.makeLogRecord({
                        "name": "eplan.test", "levelno": logging.INFO,
                        "levelname": "INFO", "msg": f"tick-{i:03d}: " + ("x" * 45),
                        "args": (), "exc_info": None,
                    }))
            finally:
                writer.close()
            self.assertTrue(path.is_file())
            self.assertTrue((Path(folder) / "eplan-test.log.1").is_file())
            self.assertTrue((Path(folder) / "eplan-test.log.2").is_file())
            self.assertFalse((Path(folder) / "eplan-test.log.3").exists())
            self.assertLessEqual(sum(p.stat().st_size for p in Path(folder).glob("*.log*")), 600)


if __name__ == "__main__":
    unittest.main()
