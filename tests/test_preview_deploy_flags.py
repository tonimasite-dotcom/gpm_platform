import ast
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import yaml


class PreviewAvailabilityFlagsTests(unittest.TestCase):
    def setUp(self):
        # Deployment runs these tests with its workflow inputs in the environment.
        fixture_environment = patch.dict(os.environ, clear=True)
        fixture_environment.start()
        self.addCleanup(fixture_environment.stop)

    def script(self):
        path = Path(__file__).resolve().parents[1]/".github/workflows/deploy-production.yml"
        data = yaml.safe_load(path.read_text())
        step = next(s for s in data["jobs"]["deploy"]["steps"] if s.get("name") == "Deploy backend")
        match = re.search(r"<<'PYFLAGS'\n(.*?)\nPYFLAGS", step["run"], re.S)
        self.assertIsNotNone(match)
        text = match.group(1)
        old = "Path('/root/gpm-app-env')"
        self.assertEqual(text.count(old), 1)
        text = text.replace(old, "Path(os.environ['GPM_FLAGS_FIXTURE'])")
        return compile(ast.parse(text), "<deployment flags>", "exec")

    def test_preview_toggle_preserves_crew_and_other_settings(self):
        script = self.script()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"runtime-env"
            original = "PRIVATE_FIXTURE=value\nGPM_APP_CREW_ATTENDANCE_ENABLED=true\n"
            path.write_text(original)
            with patch.dict(os.environ, {"GPM_FLAGS_FIXTURE":str(path),
                "CREW_ATTENDANCE_MODE":"keep","PREVIEW_SYNC_MODE":"enable","ADMIN_LOGIST_CRM_ID":""}):
                exec(script, {})
            self.assertEqual(path.read_text(), original+"GPM_REGISTRATION_PREVIEW_CRM_ENABLED=true\n")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_assignment_toggle_preserves_preview_crew_and_other_settings(self):
        script = self.script()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "runtime-env"
            original = (
                "PRIVATE_FIXTURE=value\n"
                "GPM_APP_CREW_ATTENDANCE_ENABLED=true\n"
                "GPM_REGISTRATION_PREVIEW_CRM_ENABLED=false\n"
            )
            path.write_text(original)
            with patch.dict(os.environ, {
                "GPM_FLAGS_FIXTURE": str(path),
                "CREW_ATTENDANCE_MODE": "keep",
                "PREVIEW_SYNC_MODE": "keep",
                "ADMIN_LOGIST_CRM_ID": "",
                "TS_ASSIGNMENT_SYNC_MODE": "enable",
            }):
                exec(script, {})
                flag = "GPM_TS_APPROVED_WORKERS_SYNC_ENABLED"
                self.assertEqual(path.read_text(), original + f"{flag}=true\n")
                os.environ["TS_ASSIGNMENT_SYNC_MODE"] = "disable"
                exec(script, {})
                self.assertEqual(path.read_text(), original + f"{flag}=false\n")
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_keep_does_not_rewrite_and_invalid_mode_cannot_mutate(self):
        script = self.script()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"runtime-env"
            path.write_text("PRIVATE_FIXTURE=value\n")
            with patch.dict(os.environ, {"GPM_FLAGS_FIXTURE":str(path),
                "CREW_ATTENDANCE_MODE":"keep","PREVIEW_SYNC_MODE":"keep","ADMIN_LOGIST_CRM_ID":""}):
                exec(script, {})
                self.assertEqual(path.read_text(), "PRIVATE_FIXTURE=value\n")
                os.environ["PREVIEW_SYNC_MODE"]="bad-mode"
                with self.assertRaises(ValueError):
                    exec(script, {})
            self.assertEqual(path.read_text(), "PRIVATE_FIXTURE=value\n")

    def test_admin_setting_is_explicit_and_preserves_flags(self):
        script = self.script()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"runtime-env"
            original = "PRIVATE_FIXTURE=value\nGPM_APP_CREW_ATTENDANCE_ENABLED=true\nGPM_APP_ADMIN_LOGIST_CRM_ID=4\n"
            path.write_text(original)
            with patch.dict(os.environ, {"GPM_FLAGS_FIXTURE":str(path),
                "CREW_ATTENDANCE_MODE":"keep","PREVIEW_SYNC_MODE":"keep",
                "ADMIN_LOGIST_CRM_ID":"crm-id:7"}):
                exec(script, {})
                expected = original.replace("GPM_APP_ADMIN_LOGIST_CRM_ID=4", "GPM_APP_ADMIN_LOGIST_CRM_ID=7")
                self.assertEqual(path.read_text(), expected)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                os.environ["ADMIN_LOGIST_CRM_ID"] = "8"
                exec(script, {})
                expected = expected.replace("GPM_APP_ADMIN_LOGIST_CRM_ID=7", "GPM_APP_ADMIN_LOGIST_CRM_ID=8")
                self.assertEqual(path.read_text(), expected)
                os.environ["ADMIN_LOGIST_CRM_ID"] = ""
                exec(script, {})
                self.assertEqual(path.read_text(), expected)
                os.environ["ADMIN_LOGIST_CRM_ID"] = "invalid"
                with self.assertRaises(ValueError):
                    exec(script, {})
                self.assertEqual(path.read_text(), expected)
