import os
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

from bot.production.runtime_helpers import resolve_tracker_from_record


REPO_ROOT = Path(__file__).resolve().parents[1]
PRODUCTION_DIR = REPO_ROOT / "bot" / "production"
STATE_FILES = (
    PRODUCTION_DIR / "sil_tradovate_state.json",
    PRODUCTION_DIR / "mgc_prod_state.json",
    PRODUCTION_DIR / "sil_rithmic_state.json",
)


class SmokeTests(unittest.TestCase):
    def tearDown(self) -> None:
        for path in STATE_FILES:
            path.unlink(missing_ok=True)

    def run_status(self, relative_path: str, *args: str) -> str:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "cp1252"
        completed = subprocess.run(
            [sys.executable, str(REPO_ROOT / relative_path), *args],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        output = f"{completed.stdout}\n{completed.stderr}"
        self.assertEqual(
            completed.returncode,
            0,
            msg=f"{relative_path} exited with {completed.returncode}\n{output}",
        )
        self.assertNotIn("UnicodeEncodeError", output)
        return output

    def test_runtime_helper_uses_symbology_map(self) -> None:
        mgc_tracker = SimpleNamespace(cfg=SimpleNamespace(databento_symbol="MGCM6"))
        sil_tracker = SimpleNamespace(cfg=SimpleNamespace(databento_symbol="SILK6"))
        client = SimpleNamespace(symbology_map={101: "MGCM6", 202: "SILK6"})

        self.assertIs(
            resolve_tracker_from_record(
                SimpleNamespace(instrument_id=101),
                client,
                {"MGC": mgc_tracker, "SIL": sil_tracker},
            ),
            mgc_tracker,
        )
        self.assertIs(
            resolve_tracker_from_record(
                SimpleNamespace(instrument_id=202),
                client,
                {"MGC": mgc_tracker, "SIL": sil_tracker},
            ),
            sil_tracker,
        )
        self.assertIs(
            resolve_tracker_from_record(
                SimpleNamespace(instrument_id=999),
                client,
                {"MGC": mgc_tracker},
            ),
            mgc_tracker,
        )

    def test_tradovate_status_is_console_safe(self) -> None:
        output = self.run_status(
            "bot/production/metals_sil_tradovate.py",
            "--paper-only",
            "--status",
        )
        self.assertIn("Micro Silver", output)

    def test_webull_status_is_console_safe(self) -> None:
        output = self.run_status(
            "bot/production/metals_mgc_production.py",
            "--status",
        )
        self.assertIn("Webull trading: HALTED", output)

    def test_rithmic_status_is_console_safe(self) -> None:
        output = self.run_status(
            "bot/production/metals_sil_rithmic.py",
            "--paper-only",
            "--status",
        )
        self.assertIn("Rithmic trading: DISABLED (--paper-only flag)", output)
