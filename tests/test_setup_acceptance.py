from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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

    def verify(
        self, rows: list[dict[str, str]], platform_name: str = "linux"
    ) -> set[Path]:
        return acceptance.verify_dedicated_targets(rows, self.home, platform_name)

    def test_checks_installed_rows_and_allows_absent_skipped_rows(self) -> None:
        targets = self.verify(self.rows())

        self.assertEqual(
            targets,
            {self.home / ".config/installed-link", self.home / "installed-file"},
        )

    def test_missing_installed_row_fails(self) -> None:
        (self.home / "installed-file").unlink()

        with self.assertRaisesRegex(acceptance.AcceptanceError, "installed-file"):
            self.verify(self.rows())

    def test_installed_row_with_wrong_shape_fails(self) -> None:
        rows = self.rows()
        rows[1]["target_shape"] = "file-symlink"

        with self.assertRaisesRegex(acceptance.AcceptanceError, "wrong shape"):
            self.verify(rows)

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
                    self.verify(self.rows())
                skipped.unlink()

    def test_missing_aggregate_column_fails_closed(self) -> None:
        with self.assertRaisesRegex(
            acceptance.AcceptanceError, "no valid aggregate value: .config/skipped-unit"
        ):
            self.verify(self.rows(None))

    def test_unknown_aggregate_value_fails_closed(self) -> None:
        for value in ("", "Install", "maybe"):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(
                    acceptance.AcceptanceError, "no valid aggregate value"
                ),
            ):
                self.verify(self.rows(value))

    def test_manifest_without_installed_rows_fails(self) -> None:
        rows = [row(".config/skipped-unit", "file-symlink", "skip")]

        with self.assertRaisesRegex(acceptance.AcceptanceError, "no row"):
            self.verify(rows)

    def test_real_manifest_header_is_read_from_tsv(self) -> None:
        manifest = self.home / "dedicated.tsv"
        manifest.write_text(
            "target\tfuture_owner\ttarget_shape\taggregate\n"
            "installed-file\tfixture-owner\tgenerated-file\tinstall\n"
            ".config/skipped-unit\tfixture-owner\tfile-symlink\tskip\n",
            encoding="utf-8",
        )

        targets = self.verify(acceptance.read_manifest(manifest))

        self.assertEqual(targets, {self.home / "installed-file"})

    def mac_only_rows(self, platforms: str) -> list[dict[str, str]]:
        rows = self.rows()
        rows.append(row(".mac-only", "file-symlink", "install"))
        rows[-1]["platforms"] = platforms
        return rows

    def test_an_install_row_for_another_platform_must_be_absent(self) -> None:
        for platform_name in ("linux", "wsl"):
            with self.subTest(platform=platform_name):
                self.assertNotIn(
                    self.home / ".mac-only",
                    self.verify(self.mac_only_rows("macos"), platform_name),
                )
                (self.home / ".mac-only").write_text("fixture\n", encoding="utf-8")
                with self.assertRaisesRegex(acceptance.AcceptanceError, "skips"):
                    self.verify(self.mac_only_rows("macos"), platform_name)
                (self.home / ".mac-only").unlink()

    def test_an_install_row_for_this_platform_is_required(self) -> None:
        for platforms in ("macos", "macos,linux", "all", ""):
            with (
                self.subTest(platforms=platforms),
                self.assertRaisesRegex(
                    acceptance.AcceptanceError,
                    r"cannot inspect managed target .*/\.mac-only:",
                ),
            ):
                self.verify(self.mac_only_rows(platforms), "macos")

    def test_a_skip_row_stays_skipped_on_its_own_platform(self) -> None:
        rows = self.rows()
        rows[2]["platforms"] = "linux"
        (self.home / ".config/skipped-unit").write_text("fixture\n", encoding="utf-8")

        with self.assertRaisesRegex(acceptance.AcceptanceError, "skips"):
            self.verify(rows, "linux")

    def test_an_invalid_platforms_value_fails_closed(self) -> None:
        for value in ("linux,macos", "macos,macos", "windows", "macos,", "All"):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(
                    acceptance.AcceptanceError, "no valid platforms value: .mac-only"
                ),
            ):
                self.verify(self.mac_only_rows(value), "macos")

    def test_the_platforms_column_is_read_from_tsv(self) -> None:
        manifest = self.home / "dedicated.tsv"
        manifest.write_text(
            "target\tfuture_owner\ttarget_shape\taggregate\tplatforms\n"
            "installed-file\tfixture-owner\tgenerated-file\tinstall\tall\n"
            ".mac-only\tfixture-owner\tfile-symlink\tinstall\tmacos\n",
            encoding="utf-8",
        )

        self.assertEqual(
            self.verify(acceptance.read_manifest(manifest), "wsl"),
            {self.home / "installed-file"},
        )

    def test_install_rows_only_for_other_platforms_must_all_be_absent(self) -> None:
        rows = [row(".mac-only", "file-symlink", "install")]
        rows[0]["platforms"] = "macos"

        self.assertEqual(self.verify(rows, "linux"), set())
        (self.home / ".mac-only").write_text("fixture\n", encoding="utf-8")
        with self.assertRaisesRegex(acceptance.AcceptanceError, "skips"):
            self.verify(rows, "linux")

    def test_current_platform_maps_each_host(self) -> None:
        # (system, release, /proc/version) -> (manifest platform, case label)
        hosts = {
            ("Darwin", "25.0.0", ""): ("macos", "macos"),
            ("Linux", "6.8.0-45-generic", "Linux version 6.8.0-45-generic"): (
                "linux",
                "linux",
            ),
            ("Linux", "6.6.0-microsoft-standard-WSL2", ""): ("wsl", "wsl2"),
            ("Linux", "6.6.0-custom", "Linux version 6.6.0-custom (WSL build)"): (
                "wsl",
                "wsl2",
            ),
            ("Linux", "6.6.0-custom", "Linux version 6.6.0 (Microsoft@build)"): (
                "wsl",
                "wsl2",
            ),
        }
        for (system, release, version), (name, label) in hosts.items():
            with (
                self.subTest(system=system, release=release, version=version),
                mock.patch.object(acceptance.platform, "system", return_value=system),
                mock.patch.object(acceptance.platform, "release", return_value=release),
                mock.patch.object(acceptance, "kernel_version", return_value=version),
            ):
                self.assertEqual(acceptance.current_platform(), name)
                self.assertTrue(
                    acceptance.case_label(None, True).startswith(f"{label}/")
                )

    def test_current_platform_refuses_an_unknown_host(self) -> None:
        with (
            mock.patch.object(acceptance.platform, "system", return_value="Plan9"),
            self.assertRaisesRegex(acceptance.AcceptanceError, "Plan9"),
        ):
            acceptance.current_platform()


class FixtureFilesTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)

    def write(self, relative: str) -> Path:
        target = self.home / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("fixture\n", encoding="utf-8")
        return target

    def test_reported_files_are_returned(self) -> None:
        marker = self.write(".config/fixture/marker")

        self.assertEqual(
            acceptance.fixture_files(self.home, ".config/fixture/marker\n"), {marker}
        )

    def test_no_files_and_no_output_pass(self) -> None:
        (self.home / ".config").mkdir()

        self.assertEqual(acceptance.fixture_files(self.home, ""), set())

    def test_an_unreported_file_fails(self) -> None:
        self.write(".config/fixture/marker")
        self.write(".config/fixture/unreported")

        with self.assertRaisesRegex(acceptance.AcceptanceError, "did not report"):
            acceptance.fixture_files(self.home, ".config/fixture/marker\n")

    def test_an_unreported_link_fails(self) -> None:
        self.write("marker")
        (self.home / "link").symlink_to(self.home / "marker")

        with self.assertRaisesRegex(acceptance.AcceptanceError, "did not report"):
            acceptance.fixture_files(self.home, "marker\n")

    def test_an_unreadable_directory_fails(self) -> None:
        self.write("marker")
        hidden = self.home / "hidden"
        hidden.mkdir()
        (hidden / "unreported").write_text("fixture\n", encoding="utf-8")
        hidden.chmod(0)
        self.addCleanup(hidden.chmod, 0o700)
        if os.access(hidden, os.R_OK):
            self.skipTest("this user can read a mode-0 directory")

        with self.assertRaisesRegex(acceptance.AcceptanceError, "cannot read"):
            acceptance.fixture_files(self.home, "marker\n")

    def test_a_reported_path_that_is_not_a_created_file_fails(self) -> None:
        self.write("marker")
        (self.home / "link").symlink_to(self.home / "marker")
        for printed in ("missing\n", "link\n", "../marker\n", "/etc/hosts\n", "\n"):
            with (
                self.subTest(printed=printed),
                self.assertRaisesRegex(acceptance.AcceptanceError, "not a file"),
            ):
                acceptance.fixture_files(self.home, printed)


class CompanionCaseTests(unittest.TestCase):
    def test_valid_cases_are_returned_in_order(self) -> None:
        self.assertEqual(acceptance.parse_cases("beta\nalpha\n"), ["beta", "alpha"])

    def test_malformed_case_lists_fail(self) -> None:
        for listed in (
            "",
            "\n",
            "alpha\nalpha\n",
            "Alpha\n",
            "a b\n",
            "alpha\n\nbeta\n",
        ):
            with (
                self.subTest(listed=listed),
                self.assertRaisesRegex(acceptance.AcceptanceError, "malformed"),
            ):
                acceptance.parse_cases(listed)

    def test_the_fixture_logs_its_tool_calls_apart_from_setup(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        home = root / "home"
        home.mkdir()
        setup_log = root / "tool-invocations.jsonl"
        fixture_log = root / "fixture-tool-invocations.jsonl"
        environment = {"SETUP_ACCEPTANCE_TOOL_LOG": str(setup_log)}
        seen: list[dict[str, str] | None] = []

        def answer(
            arguments: list[str],
            *,
            cwd: Path | None = None,
            env: dict[str, str] | None = None,
            label: str,
            expose_output: bool = False,
        ) -> subprocess.CompletedProcess[str]:
            seen.append(env)
            return subprocess.CompletedProcess(arguments, 0, "", "")

        with mock.patch.object(acceptance, "run", side_effect=answer):
            created = acceptance.companion_fixture(
                root, "alpha", home, environment, fixture_log
            )

        self.assertEqual(created, set())
        self.assertEqual(len(seen), 1)
        fixture_environment = seen[0]
        if fixture_environment is None:
            self.fail("the fixture ran without an explicit environment")
        self.assertEqual(
            fixture_environment["SETUP_ACCEPTANCE_TOOL_LOG"], str(fixture_log)
        )
        self.assertEqual(environment["SETUP_ACCEPTANCE_TOOL_LOG"], str(setup_log))
        self.assertTrue(fixture_log.is_file())

    def test_empty_native_tool_list_is_allowed(self) -> None:
        self.assertEqual(
            acceptance.parse_names("", "acceptance-native-tools", allow_empty=True), []
        )
        self.assertEqual(
            acceptance.parse_names(
                "tool-b\ntool-a\n", "acceptance-native-tools", allow_empty=True
            ),
            ["tool-b", "tool-a"],
        )

    def test_malformed_native_tool_lists_fail(self) -> None:
        for listed in ("\n", "tool\ntool\n", "Tool\n", "a b\n", "../x\n"):
            with (
                self.subTest(listed=listed),
                self.assertRaisesRegex(
                    acceptance.AcceptanceError,
                    "acceptance-native-tools output is malformed",
                ),
            ):
                acceptance.parse_names(
                    listed, "acceptance-native-tools", allow_empty=True
                )

    def test_the_matrix_runs_public_only_then_each_companion_case(self) -> None:
        public, private = Path("/public"), Path("/private")
        calls: list[
            tuple[
                Path | None, str | None, tuple[str, ...], tuple[str, ...] | None, bool
            ]
        ] = []

        def record(
            _public: Path,
            companion: Path | None,
            *,
            case: str | None,
            native_tools: tuple[str, ...] | list[str] = (),
            stub_tools: tuple[str, ...] | list[str] | None = None,
            public_first: bool = False,
        ) -> None:
            calls.append(
                (
                    companion,
                    case,
                    tuple(native_tools),
                    None if stub_tools is None else tuple(stub_tools),
                    public_first,
                )
            )

        with (
            mock.patch.object(acceptance, "run_case", side_effect=record),
            mock.patch.object(
                acceptance, "companion_cases", return_value=["a", "b"]
            ) as companion_cases,
            mock.patch.object(
                acceptance, "companion_native_tools", return_value=["tool-x"]
            ),
        ):
            acceptance.run_matrix(public, private)

        companion_cases.assert_called_once_with(private, ["tool-x"])

        self.assertEqual(
            calls,
            [
                (None, None, (), ("tool-x",), False),
                (private, "a", ("tool-x",), None, False),
                (private, "b", ("tool-x",), None, False),
                (private, "a", ("tool-x",), None, True),
            ],
        )

    def test_without_the_companion_only_the_public_case_runs(self) -> None:
        with (
            mock.patch.object(acceptance, "run_case") as run_case,
            mock.patch.object(acceptance, "companion_cases") as companion_cases,
            mock.patch.object(acceptance, "companion_native_tools") as native_tools,
        ):
            acceptance.run_matrix(Path("/public"), None)

        run_case.assert_called_once_with(Path("/public"), None, case=None)
        companion_cases.assert_not_called()
        native_tools.assert_not_called()

    def test_discovery_asks_a_fresh_checkout_not_the_source(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        source = Path(temporary.name) / "source"
        source.mkdir()
        (source / "justfile").write_text("acceptance-cases:\n", encoding="utf-8")
        (source / ".gitignore").write_text("ignored\n", encoding="utf-8")
        environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("GIT_")
        }
        for arguments in (
            ["git", "init", "--quiet"],
            ["git", "add", "--all"],
            [
                "git",
                "-c",
                "user.name=fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "commit",
                "--quiet",
                "-m",
                "fixture",
            ],
        ):
            subprocess.run(arguments, cwd=source, env=environment, check=True)
        (source / "ignored").write_text("local\n", encoding="utf-8")
        seen: list[Path] = []

        def answer(
            arguments: list[str],
            *,
            cwd: Path | None = None,
            env: dict[str, str] | None = None,
            label: str,
            expose_output: bool = False,
        ) -> subprocess.CompletedProcess[str]:
            if arguments[0] == "just":
                if cwd is None:
                    self.fail("discovery ran just without a working directory")
                seen.append(cwd)
                if env is None:
                    self.fail("discovery ran just without an explicit environment")
                fake_bin = Path(env["PATH"].split(os.pathsep)[0])
                self.assertTrue((fake_bin / "tool-z").is_symlink())
                self.assertFalse((cwd / "ignored").exists())
                self.assertEqual(Path(arguments[2]), cwd / "justfile")
                (cwd / "written").write_text("x\n", encoding="utf-8")
                return subprocess.CompletedProcess(arguments, 0, "default\n", "")
            return real_run(
                arguments, cwd=cwd, env=env, label=label, expose_output=expose_output
            )

        # A Git hook exports these; discovery must not follow them.
        caller_index = Path(temporary.name) / "caller-index"
        caller_index.write_bytes(b"caller index\n")
        hook_environment = {
            "GIT_INDEX_FILE": str(caller_index),
            "GIT_DIR": str(source / ".git"),
            "GIT_WORK_TREE": str(source),
        }
        real_run = acceptance.run
        with (
            mock.patch.dict(os.environ, hook_environment),
            mock.patch.object(acceptance, "run", side_effect=answer),
        ):
            self.assertEqual(
                acceptance.companion_cases(source, ["tool-z"]), ["default"]
            )

        self.assertEqual(caller_index.read_bytes(), b"caller index\n")
        self.assertEqual(
            subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=source,
                env=environment,
                check=True,
                capture_output=True,
                text=True,
            ).stdout,
            "",
        )

        self.assertEqual(len(seen), 1)
        self.assertNotEqual(seen[0].resolve(), source.resolve())
        self.assertFalse((source / "written").exists())


class NativeToolTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.log = self.root / "tool-invocations.jsonl"

    def write_log(self, extra: list[tuple[str, list[str]]]) -> None:
        records = (
            [
                ("mise", arguments)
                for arguments in (
                    ["install", "--locked"],
                    ["env", "-s", "bash"],
                    ["which", "python3"],
                )
            ]
            * 2
            + [("roborev", ["install-hook"])] * 2
            + extra
        )
        self.log.write_text(
            "".join(
                json.dumps({"command": command, "arguments": arguments}) + "\n"
                for command, arguments in records
            ),
            encoding="utf-8",
        )

    def verify(self, *, companion: bool, native_tools: tuple[str, ...]) -> None:
        with mock.patch.object(acceptance.platform, "system", return_value="Linux"):
            acceptance.verify_provisioning_calls(
                self.log,
                runs=2,
                companion_mise=False,
                companion=companion,
                native_tools=native_tools,
            )

    def test_each_pass_must_check_every_native_tool(self) -> None:
        version = {"arguments": ["--version"]}
        acceptance.verify_native_pass(
            [{"command": "tool-a", **version}, {"command": "tool-b", **version}],
            ("tool-a", "tool-b"),
        )
        acceptance.verify_native_pass(
            [{"command": "tool-a", **version}] * 2, ("tool-a",)
        )
        for records in (
            [{"command": "tool-a", **version}] * 2,
            [
                {"command": "tool-a", **version},
                {"command": "tool-a", "arguments": ["update"]},
                {"command": "tool-b", **version},
            ],
            [],
        ):
            with (
                self.subTest(records=records),
                self.assertRaisesRegex(acceptance.AcceptanceError, "native tool"),
            ):
                acceptance.verify_native_pass(records, ("tool-a", "tool-b"))

    def test_no_native_tools_needs_no_calls(self) -> None:
        acceptance.verify_native_pass([], ())

    def test_a_tool_outside_the_list_fails(self) -> None:
        self.write_log([("tool-a", ["--version"])] * 2)
        with self.assertRaisesRegex(acceptance.AcceptanceError, "did not expect"):
            self.verify(companion=False, native_tools=())

    def test_a_native_call_outside_a_pass_must_be_a_version_check(self) -> None:
        self.write_log([("tool-a", ["--version"])] * 2 + [("tool-a", ["update"])])
        with self.assertRaisesRegex(
            acceptance.AcceptanceError, "more than its version"
        ):
            self.verify(companion=True, native_tools=("tool-a",))

    def test_the_public_case_stubs_companion_tools_it_does_not_permit(self) -> None:
        # The public-only case stubs the companion's tools with none permitted,
        # so a call to one reaches the log and is refused, not a real binary.
        fake_bin = self.root / "fake-bin"
        fake_bin.mkdir()
        acceptance.write_fake_tools(fake_bin, self.log, ["tool-a"])
        self.assertTrue((fake_bin / "tool-a").is_symlink())
        self.write_log([("tool-a", ["--version"])])
        with self.assertRaisesRegex(acceptance.AcceptanceError, "did not expect"):
            self.verify(companion=False, native_tools=())

    def test_native_tools_without_the_companion_fail(self) -> None:
        self.write_log([])
        with self.assertRaisesRegex(acceptance.AcceptanceError, "private companion"):
            self.verify(companion=False, native_tools=("tool-a",))

    def test_the_stubs_cover_the_listed_tools(self) -> None:
        fake_bin = self.root / "fake-bin"
        fake_bin.mkdir()
        acceptance.write_fake_tools(fake_bin, self.log, ["tool-a"])
        self.assertEqual(
            sorted(path.name for path in fake_bin.iterdir() if path.is_symlink()),
            sorted([*acceptance.BASE_FAKE_TOOLS, "tool-a"]),
        )

    def test_a_native_tool_may_not_shadow_a_harness_tool(self) -> None:
        for name in ("mise", "just", "git", "acceptance-tool", "uname", "mktemp", "rm"):
            fake_bin = self.root / f"fake-bin-{name}"
            fake_bin.mkdir()
            with (
                self.subTest(name=name),
                self.assertRaisesRegex(acceptance.AcceptanceError, "overlap"),
            ):
                acceptance.write_fake_tools(fake_bin, self.log, [name])

    def test_a_stub_failure_withholds_the_name(self) -> None:
        fake_bin = self.root / "fake-bin"
        fake_bin.mkdir()
        name = "x" * 300
        with self.assertRaises(acceptance.AcceptanceError) as raised:
            acceptance.write_fake_tools(fake_bin, self.log, [name])

        self.assertIn("details withheld", str(raised.exception))
        self.assertNotIn(name, str(raised.exception))
        self.assertIsNone(raised.exception.__cause__)


class CollectStateTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.missing = Path(temporary.name) / "private-marker"

    def test_a_public_failure_names_the_target(self) -> None:
        with self.assertRaisesRegex(acceptance.AcceptanceError, "private-marker"):
            acceptance.collect_state({self.missing}, withhold=False)

    def test_a_companion_failure_withholds_the_target(self) -> None:
        with self.assertRaises(acceptance.AcceptanceError) as raised:
            acceptance.collect_state({self.missing}, withhold=True)

        self.assertIn("details withheld", str(raised.exception))
        self.assertNotIn("private-marker", str(raised.exception))
        self.assertIsNone(raised.exception.__cause__)

    def test_a_link_that_vanishes_mid_check_is_withheld_only_with_companion(
        self,
    ) -> None:
        self.missing.symlink_to("elsewhere")
        vanished = FileNotFoundError(2, "No such file", str(self.missing))
        with mock.patch.object(acceptance.os, "readlink", side_effect=vanished):
            with self.assertRaisesRegex(OSError, "private-marker"):
                acceptance.collect_state({self.missing}, withhold=False)
            with self.assertRaises(acceptance.AcceptanceError) as raised:
                acceptance.collect_state({self.missing}, withhold=True)

        self.assertNotIn("private-marker", str(raised.exception))


class PrivateTargetTests(unittest.TestCase):
    """Pin that a failed companion target check never names the target."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.home = root / "home"
        self.private = root / "private"
        for directory in (".claude", ".ssh"):
            (self.home / directory).mkdir(parents=True, mode=0o700)
        (self.private / "home").mkdir(parents=True)
        (self.private / "docs").mkdir()
        (self.private / "docs/chezmoi-private-targets.tsv").write_text(
            "target\tdisposition\tchezmoi_source\tmode\n"
            "private-chezmoi\tmigrate\tprivate-source\t0600\n",
            encoding="utf-8",
        )
        (self.private / "docs/chezmoi-dedicated-targets.tsv").write_text(
            "target\ttarget_shape\taggregate\tplatforms\n"
            "private-dedicated\tgenerated-file\tinstall\tall\n"
            "private-skipped\tgenerated-file\tskip\tall\n",
            encoding="utf-8",
        )
        self.chezmoi = self.home / "private-chezmoi"
        self.dedicated = self.home / "private-dedicated"
        for path in (
            self.private / "home/private-source",
            self.chezmoi,
            self.dedicated,
        ):
            path.write_text("fixture\n", encoding="utf-8")
            path.chmod(0o600)

    def verify(self) -> set[Path]:
        # The companion's own live checks need its justfile; only the target
        # checks that follow them are under test.
        with mock.patch.object(acceptance, "run"):
            return acceptance.verify_private_targets(self.private, self.home, {})

    def assert_withheld(self, summary: str) -> None:
        with self.assertRaises(acceptance.AcceptanceError) as raised:
            self.verify()

        self.assertEqual(str(raised.exception), f"{summary}; details withheld")
        self.assertIsNone(raised.exception.__cause__)
        self.assertTrue(raised.exception.__suppress_context__)

    def test_intact_targets_are_returned(self) -> None:
        self.assertEqual(self.verify(), {self.chezmoi, self.dedicated})

    def test_a_failed_chezmoi_target_is_withheld(self) -> None:
        breakages = {
            "wrong bytes": lambda: self.chezmoi.write_text("x\n", encoding="utf-8"),
            "wrong mode": lambda: self.chezmoi.chmod(0o644),
            "missing": self.chezmoi.unlink,
        }
        for name, breakage in breakages.items():
            with self.subTest(name):
                self.chezmoi.write_text("fixture\n", encoding="utf-8")
                self.chezmoi.chmod(0o600)
                self.verify()
                breakage()
                self.assert_withheld("a companion chezmoi target failed its check")

    def test_a_missing_dedicated_target_is_withheld(self) -> None:
        self.dedicated.unlink()

        self.assert_withheld("a companion dedicated target failed its check")

    def test_a_present_skipped_dedicated_target_is_withheld(self) -> None:
        (self.home / "private-skipped").write_text("fixture\n", encoding="utf-8")

        self.assert_withheld("a companion dedicated target failed its check")


class MiseGlobalTests(unittest.TestCase):
    """Pin the global mise config setup may leave: the companion's, or none."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.home = root / "home"
        self.config = self.home / ".config/mise/config.toml"
        self.config.parent.mkdir(parents=True)
        self.elsewhere = root / "private-config.toml"
        self.private = root / "private"

    def test_a_usable_companion_config_is_owned(self) -> None:
        source = self.private / "config/mise"
        (source / ".mise").mkdir(parents=True)
        for name in ("mise.lock", "config.toml"):
            (source / name).write_text("", encoding="utf-8")
        for name in acceptance.MISE_GLOBAL_NAMES:
            (self.config.parent / name).symlink_to(source / name)

        self.assertTrue(
            acceptance.verify_mise_global(self.home, {self.config}, self.private)
        )

        # A takeover that moved only some of the links is not one.
        self.elsewhere.write_text("", encoding="utf-8")
        for name in acceptance.MISE_GLOBAL_NAMES:
            with self.subTest(name=name):
                link = self.config.parent / name
                link.unlink()
                link.symlink_to(self.elsewhere)
                with self.assertRaisesRegex(acceptance.AcceptanceError, "own copy"):
                    acceptance.verify_mise_global(
                        self.home, {self.config}, self.private
                    )
                link.unlink()
                link.symlink_to(source / name)

    def test_a_public_only_setup_must_link_every_entry(self) -> None:
        public = self.elsewhere.parent / "public"
        source = public / "config/mise"
        (source / ".mise").mkdir(parents=True)
        for name in ("mise.lock", "config.toml"):
            (source / name).write_text("", encoding="utf-8")
        links = {self.config.parent / name for name in acceptance.MISE_GLOBAL_NAMES}
        for link in links - {self.config}:
            link.symlink_to(source / link.name)

        with self.assertRaisesRegex(acceptance.AcceptanceError, "did not link"):
            acceptance.verify_public_mise_links(public, self.home)

        # A link that resolves elsewhere is no better than a missing one.
        self.elsewhere.write_text("", encoding="utf-8")
        self.config.symlink_to(self.elsewhere)
        with self.assertRaisesRegex(acceptance.AcceptanceError, "did not link"):
            acceptance.verify_public_mise_links(public, self.home)

        self.config.unlink()
        self.config.symlink_to(source / "config.toml")
        self.assertEqual(acceptance.verify_public_mise_links(public, self.home), links)

    def test_no_global_config_is_not_owned(self) -> None:
        self.assertFalse(acceptance.verify_mise_global(self.home, set(), self.private))

    def test_a_dangling_companion_config_fails(self) -> None:
        self.config.symlink_to(self.elsewhere)
        with self.assertRaisesRegex(acceptance.AcceptanceError, "unusable") as raised:
            acceptance.verify_mise_global(self.home, {self.config}, self.private)

        self.assertNotIn(str(self.home), str(raised.exception))

    def test_an_unowned_config_fails(self) -> None:
        # What the removed fallback used to leave: a link setup does not own.
        self.elsewhere.write_text("[tools]\n", encoding="utf-8")
        self.config.symlink_to(self.elsewhere)
        with self.assertRaisesRegex(acceptance.AcceptanceError, "does not own"):
            acceptance.verify_mise_global(self.home, set(), self.private)

    def test_an_unowned_dangling_link_fails(self) -> None:
        self.config.symlink_to(self.elsewhere)
        with self.assertRaisesRegex(acceptance.AcceptanceError, "does not own"):
            acceptance.verify_mise_global(self.home, set(), self.private)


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
