from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import mise_python_pin
import python_launcher
import setup_acceptance as acceptance


def row(target: str, shape: str, aggregate: str | None) -> dict[str, str]:
    """One dedicated-target manifest row; None leaves the aggregate column out."""

    fields = {"target": target, "future_owner": "fixture-owner", "target_shape": shape}
    if aggregate is not None:
        fields["aggregate"] = aggregate
    return fields


class DedicatedTargetTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        source = self.home / "source"
        source.write_text("fixture\n", encoding="utf-8")
        (self.home / ".config").mkdir()
        (self.home / ".config/installed-link").symlink_to(source)
        (self.home / "installed-file").write_text("fixture\n", encoding="utf-8")

    def rows(self, skip_aggregate: str | None = "skip") -> list[dict[str, str]]:
        return [
            row(".config/installed-link", "file-symlink", "install"),
            row("installed-file", "generated-file", "install"),
            row(".config/skipped-unit", "file-symlink", skip_aggregate),
        ]

    def test_checks_installed_rows_and_allows_absent_skipped_rows(self) -> None:
        targets = acceptance.verify_dedicated_targets(self.rows(), self.home)

        self.assertEqual(
            targets,
            {self.home / ".config/installed-link", self.home / "installed-file"},
        )

    def test_missing_installed_row_fails(self) -> None:
        (self.home / "installed-file").unlink()

        with self.assertRaisesRegex(acceptance.AcceptanceError, "installed-file"):
            acceptance.verify_dedicated_targets(self.rows(), self.home)

    def test_installed_row_with_wrong_shape_fails(self) -> None:
        rows = self.rows()
        rows[1]["target_shape"] = "file-symlink"

        with self.assertRaisesRegex(acceptance.AcceptanceError, "wrong shape"):
            acceptance.verify_dedicated_targets(rows, self.home)

    def test_present_skipped_row_fails(self) -> None:
        skipped = self.home / ".config/skipped-unit"
        # A dangling symlink reaches only is_symlink(); a regular file reaches
        # only exists(), so each case fails when its own check is removed.
        shapes = {
            "dangling symlink": lambda: skipped.symlink_to(self.home / "missing"),
            "regular file": lambda: skipped.write_text("fixture\n", encoding="utf-8"),
        }
        for shape, create in shapes.items():
            with self.subTest(shape=shape):
                create()
                with self.assertRaisesRegex(acceptance.AcceptanceError, "skips"):
                    acceptance.verify_dedicated_targets(self.rows(), self.home)
                skipped.unlink()

    def test_missing_aggregate_column_fails_closed(self) -> None:
        with self.assertRaisesRegex(
            acceptance.AcceptanceError, "no valid aggregate value: .config/skipped-unit"
        ):
            acceptance.verify_dedicated_targets(self.rows(None), self.home)

    def test_unknown_aggregate_value_fails_closed(self) -> None:
        for value in ("", "Install", "maybe"):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(
                    acceptance.AcceptanceError, "no valid aggregate value"
                ),
            ):
                acceptance.verify_dedicated_targets(self.rows(value), self.home)

    def test_manifest_without_installed_rows_fails(self) -> None:
        rows = [row(".config/skipped-unit", "file-symlink", "skip")]

        with self.assertRaisesRegex(acceptance.AcceptanceError, "no row"):
            acceptance.verify_dedicated_targets(rows, self.home)

    def test_real_manifest_header_is_read_from_tsv(self) -> None:
        manifest = self.home / "dedicated.tsv"
        manifest.write_text(
            "target\tfuture_owner\ttarget_shape\taggregate\n"
            "installed-file\tfixture-owner\tgenerated-file\tinstall\n"
            ".config/skipped-unit\tfixture-owner\tfile-symlink\tskip\n",
            encoding="utf-8",
        )

        targets = acceptance.verify_dedicated_targets(
            acceptance.read_manifest(manifest), self.home
        )

        self.assertEqual(targets, {self.home / "installed-file"})


class MiseGlobalTests(unittest.TestCase):
    """Pin when the global mise config needs the public links."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.public = root / "public"
        self.home = root / "home"
        self.config = self.home / ".config/mise/config.toml"
        self.config.parent.mkdir(parents=True)
        self.elsewhere = root / "private-config.toml"

    def test_a_usable_companion_config_needs_no_public_links(self) -> None:
        self.elsewhere.write_text("[tools]\n", encoding="utf-8")
        self.config.symlink_to(self.elsewhere)
        targets = acceptance.verify_mise_global(self.public, self.home, {self.config})
        self.assertEqual(targets, set())

    def test_a_dangling_companion_config_fails(self) -> None:
        self.config.symlink_to(self.elsewhere)
        with self.assertRaisesRegex(acceptance.AcceptanceError, "unusable"):
            acceptance.verify_mise_global(self.public, self.home, {self.config})

    def test_an_unowned_config_elsewhere_fails(self) -> None:
        self.elsewhere.write_text("[tools]\n", encoding="utf-8")
        self.config.symlink_to(self.elsewhere)
        with self.assertRaises(acceptance.AcceptanceError):
            acceptance.verify_mise_global(self.public, self.home, set())


class PinnedInterpreterTests(unittest.TestCase):
    """The harness runs only on the Python its tested tree pins."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.public = Path(temporary.name)
        (self.public / "config/mise").mkdir(parents=True)

    def pin(self, text: str) -> None:
        (self.public / "config/mise/config.toml").write_text(text, encoding="utf-8")

    def test_the_running_version_passes(self) -> None:
        major, minor, micro = sys.version_info[:3]
        self.pin(f'[tools]\npython = "{major}.{minor}.{micro}"\n')

        acceptance.require_pinned_interpreter(self.public)

    def test_a_two_part_pin_matching_the_running_version_passes(self) -> None:
        major, minor = sys.version_info[:2]
        self.pin(f'[tools]\npython = "{major}.{minor}"\n')

        acceptance.require_pinned_interpreter(self.public)

    def test_another_version_fails(self) -> None:
        self.pin('[tools]\npython = "3.9.6"\n')

        with self.assertRaisesRegex(acceptance.AcceptanceError, "pins 3.9.6"):
            acceptance.require_pinned_interpreter(self.public)

    def test_a_shared_prefix_is_not_a_match(self) -> None:
        # 3.1 is a string prefix of 3.15.3 but a different version.
        major, minor = sys.version_info[:2]
        self.pin(f'[tools]\npython = "{major}.{str(minor)[0]}"\n')
        if str(minor)[0] == str(minor):
            self.skipTest("the running minor version has one digit")

        with self.assertRaises(acceptance.AcceptanceError):
            acceptance.require_pinned_interpreter(self.public)

    def test_a_missing_pin_fails(self) -> None:
        self.pin('[tools]\nnode = "24"\n')

        with self.assertRaisesRegex(acceptance.AcceptanceError, "pins no Python"):
            acceptance.require_pinned_interpreter(self.public)

    def test_a_non_string_pin_fails(self) -> None:
        self.pin("[tools]\npython = 3.15\n")

        with self.assertRaisesRegex(acceptance.AcceptanceError, "not a version"):
            acceptance.require_pinned_interpreter(self.public)


class PythonLauncherTests(unittest.TestCase):
    """Generated fixtures run on the chosen interpreter, never PATH's python3."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        # A python3 first on PATH that must never run.
        broken = self.root / "broken-path"
        broken.mkdir()
        (broken / "python3").write_text("#!/bin/sh\nexit 97\n", encoding="utf-8")
        (broken / "python3").chmod(0o755)
        self.environment = {
            **os.environ,
            "PATH": f"{broken}{os.pathsep}{os.environ['PATH']}",
        }

    def fixture(self, header: str) -> Path:
        script = self.root / "fixture tool"
        script.write_text(
            header + "import json, sys\nprint(json.dumps(sys.argv))\n",
            encoding="utf-8",
        )
        script.chmod(0o755)
        return script

    def run_fixture(self, script: Path) -> list[str]:
        completed = subprocess.run(
            [str(script), "one", "two words"],
            env=self.environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return json.loads(completed.stdout)

    def test_the_module_launcher_runs_this_interpreter(self) -> None:
        script = self.fixture(python_launcher.PYTHON_SHEBANG)

        self.assertEqual(self.run_fixture(script), [str(script), "one", "two words"])

    def test_an_interpreter_path_with_a_space_and_a_quote_runs(self) -> None:
        directory = self.root / "a b'c"
        directory.mkdir()
        interpreter = directory / "python"
        interpreter.symlink_to(sys.executable)
        script = self.fixture(python_launcher.launcher_for(str(interpreter)))

        self.assertEqual(self.run_fixture(script), [str(script), "one", "two words"])

    def test_a_path_python_cannot_read_is_refused(self) -> None:
        for interpreter in ("/opt/py\\thon", "/opt/py\nthon"):
            with self.subTest(interpreter=interpreter), self.assertRaises(ValueError):
                python_launcher.launcher_for(interpreter)


REPOSITORY = Path(__file__).resolve().parent.parent
LINUX_URL = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/"
    "20261201/cpython-3.15.3-x86_64-unknown-linux-gnu-install_only.tar.gz"
)
LINUX_SHA = "a" * 64


def lock_entry(
    version: str, *, url: str = LINUX_URL, checksum: str = f"sha256:{LINUX_SHA}"
) -> str:
    """One [[tools.python]] lock entry, in the shape mise lock writes."""

    return (
        f'[[tools.python]]\nversion = "{version}"\nbackend = "core:python"\n\n'
        f'[tools.python."platforms.linux-x64"]\nchecksum = "{checksum}"\nurl = "{url}"\n\n'
    )


class LockedPythonTests(unittest.TestCase):
    """The image installs the one locked Python that the pin names."""

    def test_an_exact_pin_selects_its_entry(self) -> None:
        download = mise_python_pin.locked_download(
            '[tools]\npython = "3.15.3"\n', lock_entry("3.14.9") + lock_entry("3.15.3")
        )

        self.assertEqual(
            (download.version, download.url, download.sha256),
            ("3.15.3", LINUX_URL, LINUX_SHA),
        )

    def test_a_two_part_pin_selects_its_patch_release(self) -> None:
        download = mise_python_pin.locked_download(
            '[tools]\npython = "3.15"\n', lock_entry("3.15.3")
        )

        self.assertEqual(download.version, "3.15.3")

    def test_an_unrelated_release_is_refused(self) -> None:
        for pin in ("3.15", "3.1", "3.15.30"):
            with (
                self.subTest(pin=pin),
                self.assertRaisesRegex(mise_python_pin.PinError, "0 entries"),
            ):
                mise_python_pin.locked_download(
                    f'[tools]\npython = "{pin}"\n',
                    lock_entry("3.150.1") + lock_entry("3.16.0"),
                )

    def test_an_exact_pin_does_not_match_a_longer_version(self) -> None:
        config = '[tools]\npython = "3.15.3"\n'
        with self.assertRaisesRegex(mise_python_pin.PinError, "0 entries"):
            mise_python_pin.locked_download(config, lock_entry("3.15.3.1"))

        download = mise_python_pin.locked_download(
            config, lock_entry("3.15.3.1") + lock_entry("3.15.3")
        )

        self.assertEqual(download.version, "3.15.3")

    def test_two_matching_entries_are_refused(self) -> None:
        with self.assertRaisesRegex(mise_python_pin.PinError, "2 entries"):
            mise_python_pin.locked_download(
                '[tools]\npython = "3.15"\n',
                lock_entry("3.15.2") + lock_entry("3.15.3"),
            )

    def test_a_download_outside_the_release_host_or_without_a_sha256_is_refused(
        self,
    ) -> None:
        for entry in (
            lock_entry("3.15.3", url="https://example.invalid/python.tar.gz"),
            lock_entry("3.15.3", checksum="sha256:abc"),
            lock_entry("3.15.3", checksum=f"blake3:{LINUX_SHA}"),
            lock_entry("3.15.3", url=LINUX_URL + "\\n" + "b" * 64),
            lock_entry("3.15.3", url=LINUX_URL + " extra"),
        ):
            with (
                self.subTest(entry=entry),
                self.assertRaisesRegex(mise_python_pin.PinError, "SHA-256"),
            ):
                mise_python_pin.locked_download('[tools]\npython = "3.15.3"\n', entry)

    def test_the_tracked_lock_holds_the_tracked_pin(self) -> None:
        config = (REPOSITORY / "config/mise/config.toml").read_text(encoding="utf-8")
        lock = (REPOSITORY / "config/mise/mise.lock").read_text(encoding="utf-8")

        download = mise_python_pin.locked_download(config, lock)

        self.assertTrue(
            mise_python_pin.pin_matches(
                mise_python_pin.read_pin(config), download.version
            )
        )


if __name__ == "__main__":
    unittest.main()
