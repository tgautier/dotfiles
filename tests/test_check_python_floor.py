"""Tests for tests/check_python_floor.py, run as the recipes run it."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "check_python_floor.py"
REPOSITORY = SCRIPT.parent.parent

MISE = '[settings]\nexperimental = true\n\n[tools]\nnode = "24.1.0"\npython = "{}"\n'
RUFF = 'required-version = "==0.17.7"\ntarget-version = "{}"\n'
TY = '[environment]\npython-version = "{}"\n\n[rules]\ndeprecated = "error"\n'


class CheckPythonFloorTests(unittest.TestCase):
    """Exercise the exit status and message for each configuration state."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.mise = self.root / "config.toml"
        self.ruff = self.root / "ruff.toml"
        self.ty = self.root / "ty.toml"

    def write(
        self, *, pin: str = "3.15.3", ruff: str = "py315", ty: str = "3.15"
    ) -> None:
        self.mise.write_text(MISE.format(pin), encoding="utf-8")
        self.ruff.write_text(RUFF.format(ruff), encoding="utf-8")
        self.ty.write_text(TY.format(ty), encoding="utf-8")

    def run_check(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        if not arguments:
            arguments = (str(self.mise), str(self.ruff), str(self.ty))
        return subprocess.run(
            [sys.executable, "-I", str(SCRIPT), *arguments],
            capture_output=True,
            check=False,
            text=True,
            timeout=60,
        )

    def test_matching_versions_pass(self) -> None:
        self.write()
        completed = self.run_check()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stderr, "")

    def test_two_part_pin_passes(self) -> None:
        self.write(pin="3.15")
        completed = self.run_check()
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_stale_ruff_target_fails(self) -> None:
        self.write(ruff="py39")
        completed = self.run_check()
        self.assertEqual(completed.returncode, 1)
        self.assertIn("target-version is 'py39'", completed.stderr)
        self.assertIn("set 'py315'", completed.stderr)
        self.assertNotIn("python-version", completed.stderr)

    def test_stale_ty_version_fails(self) -> None:
        self.write(ty="3.9")
        completed = self.run_check()
        self.assertEqual(completed.returncode, 1)
        self.assertIn("python-version is '3.9'", completed.stderr)
        self.assertNotIn("target-version", completed.stderr)

    def test_bumped_pin_reports_both_files(self) -> None:
        self.write(pin="3.16.0")
        completed = self.run_check()
        self.assertEqual(completed.returncode, 1)
        self.assertEqual(len(completed.stderr.splitlines()), 2, completed.stderr)
        self.assertIn("set 'py316'", completed.stderr)
        self.assertIn("set '3.16'", completed.stderr)

    def test_inexact_pin_fails(self) -> None:
        for pin in ("latest", "3", "3.15.3rc1", "prefix:3.15"):
            with self.subTest(pin=pin):
                self.write(pin=pin)
                completed = self.run_check()
                self.assertEqual(completed.returncode, 1)
                self.assertIn("not an exact version", completed.stderr)

    def test_missing_python_pin_fails(self) -> None:
        self.write()
        self.mise.write_text('[tools]\nnode = "24.1.0"\n', encoding="utf-8")
        completed = self.run_check()
        self.assertEqual(completed.returncode, 1)
        self.assertIn("sets no string python", completed.stderr)

    def test_missing_ty_environment_fails(self) -> None:
        self.write()
        self.ty.write_text('[rules]\ndeprecated = "error"\n', encoding="utf-8")
        completed = self.run_check()
        self.assertEqual(completed.returncode, 1)
        self.assertIn("has no [environment] table", completed.stderr)

    def test_malformed_toml_fails(self) -> None:
        self.write()
        self.ruff.write_text('target-version = "py315\n', encoding="utf-8")
        completed = self.run_check()
        self.assertEqual(completed.returncode, 1)
        self.assertIn(f"cannot read {self.ruff}", completed.stderr)

    def test_missing_file_fails(self) -> None:
        self.write()
        self.ty.unlink()
        completed = self.run_check()
        self.assertEqual(completed.returncode, 1)
        self.assertIn(f"cannot read {self.ty}", completed.stderr)

    def test_wrong_argument_count_is_a_usage_error(self) -> None:
        completed = self.run_check(str(self.mise))
        self.assertEqual(completed.returncode, 2)
        self.assertIn("usage:", completed.stderr)

    def test_repository_configuration_passes(self) -> None:
        completed = self.run_check(
            str(REPOSITORY / "config/mise/config.toml"),
            str(REPOSITORY / "ruff.toml"),
            str(REPOSITORY / "ty.toml"),
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)


if __name__ == "__main__":
    unittest.main()
