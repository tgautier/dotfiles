from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from typing import TypedDict
from unittest import mock

from python_launcher import PYTHON_SHEBANG

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "bin/chezmoi-cutover"
LOADER = importlib.machinery.SourceFileLoader("chezmoi_cutover_tests", str(SCRIPT_PATH))
# typeshed's LoaderProtocol still requires load_module, which Python 3.15
# removed from SourceFileLoader; spec_from_loader itself never calls it.
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)  # ty: ignore[invalid-argument-type]
if SPEC is None:
    raise RuntimeError("could not load chezmoi operator module")
CUTOVER = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = CUTOVER
LOADER.exec_module(CUTOVER)


class ChezmoiRecord(TypedDict):
    """One fake chezmoi invocation, as the fixture logs it."""

    arguments: list[str]
    cwd: str
    environment: dict[str, str | None]
    operation: str


class ChezmoiCutoverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.public = self.root / "public"
        self.private = self.root / "private"
        self.home = self.root / "home"
        self.cache = self.root / "cache"
        self.state = self.root / "state"
        self.log = self.root / "invocations.jsonl"
        self.applied = self.root / "applied"
        self.parity_log = self.root / "parity.json"
        self.just_log = self.root / "just.json"
        self.descendant_pid = self.root / "descendant.pid"
        self.output_pid = self.root / "output.pid"
        self.fake_chezmoi = self.root / "fake-chezmoi"
        self.fake_parity = self.root / "fake-parity"
        self.fake_just = self.root / "fake-just"
        self.home.mkdir()
        self._make_repository(self.public, private=False)
        self.script = self.public / "bin/chezmoi-cutover"
        self.fake_chezmoi.write_text(
            PYTHON_SHEBANG
            + textwrap.dedent(
                """\
                import json
                import os
                from pathlib import Path
                import sys

                arguments = sys.argv[1:]
                operation = "apply" if "apply" in arguments else (
                    "diff" if "diff" in arguments else "status"
                )
                record = {
                    "arguments": arguments,
                    "cwd": str(Path.cwd()),
                    "environment": {
                        name: os.environ.get(name)
                        for name in (
                            "CHEZMOI_CONFIG_FILE",
                            "DOTFILES_DIR",
                            "GIT_DIR",
                            "HOME",
                            "NO_COLOR",
                            "PYTHONPATH",
                            "TERM",
                        )
                    },
                    "operation": operation,
                }
                with Path(os.environ["FAKE_CHEZMOI_LOG"]).open(
                    "a", encoding="utf-8"
                ) as handle:
                    handle.write(json.dumps(record, sort_keys=True) + "\\n")
                source = Path.cwd().name
                applied = Path(os.environ["FAKE_CHEZMOI_APPLIED"])
                marker = applied / source
                mutating_apply = operation == "apply" and "--dry-run" not in arguments
                if mutating_apply and os.environ.get(
                    "FAKE_CHEZMOI_FAIL_APPLY_CWD"
                ) == source:
                    raise SystemExit(29)
                if mutating_apply:
                    applied.mkdir(exist_ok=True)
                    marker.touch()
                    (Path(os.environ["HOME"]) / "unexpected-mutation").touch()
                elif not marker.exists():
                    print(f"fixture {source} {operation}")
                if os.environ.get("FAKE_CHEZMOI_FAIL_CWD") == Path.cwd().name:
                    raise SystemExit(23)
                """
            ),
            encoding="utf-8",
        )
        self.fake_chezmoi.chmod(0o700)
        self.fake_parity.write_text(
            PYTHON_SHEBANG
            + textwrap.dedent(
                """\
                import json
                import os
                from pathlib import Path
                import shutil
                import sys

                Path(os.environ["FAKE_PARITY_LOG"]).write_text(
                    json.dumps(
                        {
                            "arguments": sys.argv[1:],
                            "chezmoi": str(Path(shutil.which("chezmoi")).resolve()),
                            "private": os.environ.get("DOTFILES_PRIVATE_DIR"),
                            "public": os.environ.get("DOTFILES_DIR"),
                            "python": os.environ.get("DOTFILES_PYTHON"),
                        },
                        sort_keys=True,
                    ),
                    encoding="utf-8",
                )
                if os.environ.get("FAKE_PARITY_FAIL") == "1":
                    print("private fixture detail", file=sys.stderr)
                    raise SystemExit(41)
                """
            ),
            encoding="utf-8",
        )
        self.fake_parity.chmod(0o700)
        self.fake_just.write_text(
            PYTHON_SHEBANG
            + textwrap.dedent(
                """\
                import json
                import os
                from pathlib import Path
                import sys

                Path(os.environ["FAKE_JUST_LOG"]).write_text(
                    json.dumps(
                        {
                            "arguments": sys.argv[1:],
                            "cwd": str(Path.cwd()),
                            "home": os.environ.get("HOME"),
                            "private": os.environ.get("DOTFILES_PRIVATE_DIR"),
                            "public": os.environ.get("DOTFILES_DIR"),
                        },
                        sort_keys=True,
                    ),
                    encoding="utf-8",
                )
                if os.environ.get("FAKE_JUST_FAIL") == "1":
                    print("private fixture detail", file=sys.stderr)
                    raise SystemExit(43)
                """
            ),
            encoding="utf-8",
        )
        self.fake_just.chmod(0o700)

    def _make_repository(self, root: Path, *, private: bool) -> None:
        (root / "home").mkdir(parents=True)
        (root / ".chezmoiroot").write_text("home\n", encoding="utf-8")
        (root / "home/dot_fixture").write_text("fixture\n", encoding="utf-8")
        if private:
            (root / "chezmoi-private.toml").write_text(
                "umask = 63\n",
                encoding="utf-8",
            )
        else:
            (root / "chezmoi.toml").write_text(
                "umask = 18\n",
                encoding="utf-8",
            )
            (root / "bin").mkdir()
            operator = root / "bin/chezmoi-cutover"
            operator.write_bytes(SCRIPT_PATH.read_bytes())
            operator.chmod(0o700)
            bridge = root / "tests/private_chezmoi_bridge.py"
            bridge.parent.mkdir()
            bridge.write_text("# fixture bridge\n", encoding="utf-8")
            manifest = root / "docs/chezmoi-targets.tsv"
            manifest.parent.mkdir()
            manifest.write_text("fixture\n", encoding="utf-8")
            checker = root / "tests/check-chezmoi-targets"
            checker.write_text("# fixture checker\n", encoding="utf-8")
        if private:
            (root / "justfile").write_text(
                "dedicated-targets-install:\n    @true\n",
                encoding="utf-8",
            )
            docs = root / "docs"
            docs.mkdir()
            (docs / "chezmoi-private-targets.tsv").write_text(
                "fixture\n", encoding="utf-8"
            )
            (docs / "chezmoi-dedicated-targets.tsv").write_text(
                "fixture\n", encoding="utf-8"
            )
            package = root / "shared/chezmoi"
            package.mkdir(parents=True)
            (package / "__init__.py").write_text("", encoding="utf-8")

    def _run(
        self,
        operation: str,
        *,
        private: bool = False,
        extra_environment: dict[str, str] | None = None,
        extra_arguments: list[str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if private and not self.private.exists():
            self._make_repository(self.private, private=True)
        environment = os.environ.copy()
        environment.update(
            {
                "FAKE_CHEZMOI_LOG": str(self.log),
                "FAKE_CHEZMOI_APPLIED": str(self.applied),
                "FAKE_PARITY_LOG": str(self.parity_log),
                "FAKE_JUST_LOG": str(self.just_log),
                "FAKE_DESCENDANT_PID": str(self.descendant_pid),
                "CHEZMOI_CONFIG_FILE": str(self.root / "foreign-config"),
                "DOTFILES_DIR": str(self.root / "foreign-public"),
                "DOTFILES_PYTHON": str(self.root / "foreign-interpreter"),
                "GIT_DIR": str(self.root / "foreign-git-dir"),
                "PYTHONPATH": str(self.root / "foreign-python"),
            }
        )
        if extra_environment:
            environment.update(extra_environment)
        arguments = [
            sys.executable,
            str(self.script),
            operation,
            "--home",
            str(self.home),
            "--public-dir",
            str(self.public),
            "--private-dir",
            str(self.private),
            "--cache-dir",
            str(self.cache),
            "--state-dir",
            str(self.state),
            "--chezmoi",
            str(self.fake_chezmoi),
            "--just",
            str(self.fake_just),
            "--parity-check",
            str(self.fake_parity),
        ]
        if extra_arguments:
            arguments.extend(extra_arguments)
        return subprocess.run(
            arguments,
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )

    def _records(self) -> list[ChezmoiRecord]:
        if not self.log.exists():
            return []
        records: list[ChezmoiRecord] = []
        for line in self.log.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            # Pin the fixture's shape so the typed view cannot drift from it.
            self.assertEqual(
                set(record), {"arguments", "cwd", "environment", "operation"}
            )
            records.append(record)
        return records

    def test_link_public_only_runs_parity_and_applies(self) -> None:
        completed = self._run("link")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("all owners are idempotent", completed.stderr)
        self.assertFalse(self.just_log.exists())
        parity = json.loads(self.parity_log.read_text(encoding="utf-8"))
        self.assertEqual(
            parity["arguments"],
            [
                str(self.public.resolve()),
                str(self.public.resolve() / "docs/chezmoi-targets.tsv"),
            ],
        )
        self.assertEqual(parity["chezmoi"], str(self.fake_chezmoi.resolve()))
        self.assertEqual(parity["private"], str(CUTOVER.lexical_absolute(self.private)))
        self.assertEqual(parity["public"], str(self.public.resolve()))
        # The operator was started with sys.executable, and the checker must
        # get that interpreter rather than the inherited foreign value.
        self.assertEqual(parity["python"], sys.executable)
        applies = [
            record
            for record in self._records()
            if record["operation"] == "apply" and "--dry-run" not in record["arguments"]
        ]
        self.assertEqual(len(applies), 2)
        for record in applies:
            include_index = record["arguments"].index("--include")
            self.assertEqual(
                record["arguments"][include_index + 1], "files,dirs,symlinks"
            )
            self.assertIn("--error-on-conflict", record["arguments"])

    def test_link_with_private_runs_dedicated_owner_before_two_source_apply(
        self,
    ) -> None:
        completed = self._run("link", private=True)

        self.assertEqual(completed.returncode, 0, completed.stderr)
        invocation = json.loads(self.just_log.read_text(encoding="utf-8"))
        self.assertEqual(invocation["cwd"], str(self.private.resolve()))
        self.assertEqual(invocation["home"], str(self.home.resolve()))
        self.assertEqual(
            invocation["private"], str(CUTOVER.lexical_absolute(self.private))
        )
        self.assertEqual(invocation["public"], str(self.public.resolve()))
        self.assertEqual(
            invocation["arguments"],
            [
                "--no-dotenv",
                "--justfile",
                str(CUTOVER.lexical_absolute(self.private) / "justfile"),
                "--working-directory",
                str(CUTOVER.lexical_absolute(self.private)),
                "dedicated-targets-install",
            ],
        )
        applies = [
            record
            for record in self._records()
            if record["operation"] == "apply" and "--dry-run" not in record["arguments"]
        ]
        self.assertEqual(
            [record["cwd"] for record in applies],
            [
                str(self.public.resolve()),
                str(self.private.resolve()),
                str(self.public.resolve()),
                str(self.private.resolve()),
            ],
        )

    def test_link_preflight_failure_starts_no_owner_mutation(self) -> None:
        completed = self._run(
            "link",
            private=True,
            extra_environment={"FAKE_PARITY_FAIL": "1"},
        )

        self.assertEqual(completed.returncode, 1)
        self.assertIn(
            "parity check failed with status 41; output withheld", completed.stderr
        )
        self.assertNotIn("private fixture detail", completed.stderr)
        self.assertFalse(self.just_log.exists())
        self.assertEqual(self._records(), [])

    def test_link_private_owner_failure_withholds_output_and_stops_before_chezmoi(
        self,
    ) -> None:
        completed = self._run(
            "link",
            private=True,
            extra_environment={"FAKE_JUST_FAIL": "1"},
        )

        self.assertEqual(completed.returncode, 1)
        self.assertIn(
            "private dedicated target installers failed with status 43; output withheld",
            completed.stderr,
        )
        self.assertNotIn("private fixture detail", completed.stderr)
        self.assertEqual(self._records(), [])

    def test_link_apply_failure_stops_without_silent_recovery(self) -> None:
        completed = self._run(
            "link",
            private=True,
            extra_environment={"FAKE_CHEZMOI_FAIL_APPLY_CWD": self.private.name},
        )

        self.assertEqual(completed.returncode, 1)
        self.assertIn(
            "private chezmoi safe-apply failed with status 29", completed.stderr
        )
        self.assertTrue(self.just_log.exists())

    def test_public_apply_failure_prints_conflicting_paths(self) -> None:
        completed = self._run(
            "link",
            extra_environment={"FAKE_CHEZMOI_FAIL_APPLY_CWD": self.public.name},
        )

        self.assertEqual(completed.returncode, 1)
        self.assertIn(
            "public chezmoi safe-apply failed with status 29", completed.stderr
        )
        self.assertIn("conflicting paths:", completed.stderr)

    def test_private_apply_failure_withholds_conflict_diagnostics(self) -> None:
        completed = self._run(
            "link",
            private=True,
            extra_environment={"FAKE_CHEZMOI_FAIL_APPLY_CWD": self.private.name},
        )

        self.assertEqual(completed.returncode, 1)
        self.assertIn(
            "private chezmoi safe-apply failed with status 29", completed.stderr
        )
        self.assertNotIn("conflicting paths:", completed.stderr)

    def _descendant_launcher(self, *, wait: bool) -> Path:
        launcher = self.root / f"descendant-launcher-{wait}"
        final_action = "time.sleep(60)" if wait else "raise SystemExit(0)"
        launcher.write_text(
            PYTHON_SHEBANG
            + textwrap.dedent(
                f"""\
                import os
                from pathlib import Path
                import subprocess
                import sys
                import time

                child = subprocess.Popen(
                    [
                        sys.executable,
                        "-c",
                        "import signal, time; "
                        "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                        "time.sleep(60)",
                    ]
                )
                Path(os.environ["FAKE_DESCENDANT_PID"]).write_text(
                    str(child.pid), encoding="utf-8"
                )
                {final_action}
                """
            ),
            encoding="utf-8",
        )
        launcher.chmod(0o700)
        return launcher

    def _assert_process_gone(self, process_id: int) -> None:
        deadline = time.monotonic() + 1
        while True:
            try:
                os.kill(process_id, 0)
            except ProcessLookupError:
                return
            if time.monotonic() >= deadline:
                self.fail(f"descendant process {process_id} survived group cleanup")
            time.sleep(0.01)

    def _output_launcher(self) -> Path:
        launcher = self.root / "output-launcher"
        launcher.write_text(
            PYTHON_SHEBANG
            + textwrap.dedent(
                """\
                import os
                from pathlib import Path
                import sys
                import time

                Path(os.environ["FAKE_OUTPUT_PID"]).write_text(
                    str(os.getpid()), encoding="utf-8"
                )
                sys.stdout.buffer.write(b"x" * 2048)
                sys.stdout.buffer.flush()
                time.sleep(60)
                """
            ),
            encoding="utf-8",
        )
        launcher.chmod(0o700)
        return launcher

    def test_public_status_uses_explicit_isolated_state(self) -> None:
        completed = self._run("status")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        records = self._records()
        self.assertEqual(len(records), 1)
        arguments = records[0]["arguments"]
        config_index = arguments.index("--config")
        self.assertEqual(
            arguments[config_index + 1],
            str((self.public / "chezmoi.toml").resolve()),
        )
        self.assertIn("--source", arguments)
        self.assertIn(str(self.public.resolve()), arguments)
        self.assertIn("--destination", arguments)
        self.assertIn(str(self.home.resolve()), arguments)
        self.assertIn(str(self.cache / "public"), arguments)
        self.assertIn(str(self.state / "public.boltdb"), arguments)
        self.assertEqual(
            arguments[-4:],
            ["status", "--include", "files,dirs,symlinks", "--path-style=relative"],
        )
        self.assertIn("==> public chezmoi status", completed.stderr)
        self.assertIn("fixture public status", completed.stdout)
        self.assertFalse((self.home / "unexpected-mutation").exists())
        self.assertEqual(stat.S_IMODE(self.cache.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.state.stat().st_mode), 0o700)

    def test_private_diff_runs_after_public_with_its_tracked_config(self) -> None:
        completed = self._run("diff", private=True)

        self.assertEqual(completed.returncode, 0, completed.stderr)
        records = self._records()
        self.assertEqual(
            [record["cwd"] for record in records],
            [str(self.public.resolve()), str(self.private.resolve())],
        )
        public_arguments = records[0]["arguments"]
        public_config_index = public_arguments.index("--config")
        self.assertEqual(
            public_arguments[public_config_index + 1],
            str((self.public / "chezmoi.toml").resolve()),
        )
        private_arguments = records[1]["arguments"]
        config_index = private_arguments.index("--config")
        self.assertEqual(
            private_arguments[config_index + 1],
            str((self.private / "chezmoi-private.toml").resolve()),
        )
        self.assertEqual(
            private_arguments[-4:],
            ["diff", "--include", "files,dirs,symlinks", "--recursive"],
        )
        self.assertIn("==> private chezmoi diff", completed.stderr)

    def test_dry_run_never_invokes_mutating_apply(self) -> None:
        completed = self._run("dry-run", private=True)

        self.assertEqual(completed.returncode, 0, completed.stderr)
        records = self._records()
        self.assertEqual(len(records), 2)
        for record in records:
            arguments = record["arguments"]
            self.assertEqual(
                arguments[-5:],
                ["apply", "--include", "files,dirs,symlinks", "--dry-run", "--verbose"],
            )
        self.assertFalse((self.home / "unexpected-mutation").exists())

    def test_environment_cannot_replace_config_home_or_git_context(self) -> None:
        completed = self._run("status")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        environment = self._records()[0]["environment"]
        self.assertIsNone(environment["CHEZMOI_CONFIG_FILE"])
        self.assertIsNone(environment["DOTFILES_DIR"])
        self.assertIsNone(environment["GIT_DIR"])
        self.assertIsNone(environment["PYTHONPATH"])
        self.assertEqual(environment["HOME"], str(self.home.resolve()))
        self.assertEqual(environment["NO_COLOR"], "1")
        self.assertEqual(environment["TERM"], "dumb")

    def test_private_failure_stops_with_the_exact_source_label(self) -> None:
        completed = self._run(
            "status",
            private=True,
            extra_environment={"FAKE_CHEZMOI_FAIL_CWD": self.private.name},
        )

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(len(self._records()), 2)
        self.assertIn("private chezmoi status failed with status 23", completed.stderr)
        self.assertIn("fixture private status", completed.stdout)

    def test_missing_chezmoi_executable_fails_before_invocation(self) -> None:
        completed = self._run(
            "status",
            extra_arguments=["--chezmoi", str(self.root / "missing-chezmoi")],
        )

        self.assertEqual(completed.returncode, 1)
        self.assertIn("chezmoi is not installed or is not executable", completed.stderr)
        self.assertEqual(self._records(), [])

    def _multi_call_link(self) -> Path:
        """Return a `chezmoi` symlink to a binary that dispatches on its name."""

        multi_call = self.root / "multi-call"
        multi_call.write_text(
            PYTHON_SHEBANG
            + textwrap.dedent(
                f"""\
                import os
                import sys

                if os.path.basename(sys.argv[0]) != "chezmoi":
                    print("usage: multi-call [TOOL]", file=sys.stderr)
                    raise SystemExit(2)
                os.execv({str(self.fake_chezmoi)!r}, [{str(self.fake_chezmoi)!r}, *sys.argv[1:]])
                """
            ),
            encoding="utf-8",
        )
        multi_call.chmod(0o700)
        shims = self.root / "shims"
        shims.mkdir()
        link = shims / "chezmoi"
        link.symlink_to(multi_call)
        return link

    def test_executable_symlink_keeps_its_name(self) -> None:
        link = self._multi_call_link()

        resolved = CUTOVER.resolve_executable(str(link), label="chezmoi")

        self.assertEqual(resolved, link.parent.resolve() / "chezmoi")
        self.assertTrue(resolved.is_symlink())

    def test_link_runs_a_multi_call_shim_by_its_name(self) -> None:
        link = self._multi_call_link()

        completed = self._run("link", extra_arguments=["--chezmoi", str(link)])

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertNotIn("usage: multi-call", completed.stderr)
        self.assertTrue(
            any(record["operation"] == "apply" for record in self._records())
        )

    def test_invalid_existing_private_path_fails_instead_of_skipping(self) -> None:
        self.private.write_text("not a checkout\n", encoding="utf-8")

        completed = self._run("status")

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(self._records(), [])
        self.assertIn(
            "private repository must be a non-symlink directory", completed.stderr
        )

    def test_symlinked_repository_is_rejected_before_execution(self) -> None:
        real_public = self.root / "real-public"
        self.public.rename(real_public)
        self.public.symlink_to(real_public, target_is_directory=True)

        completed = self._run("status")

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(self._records(), [])
        self.assertIn(
            "public repository must be a non-symlink directory", completed.stderr
        )

    def test_source_root_marker_must_be_exact(self) -> None:
        (self.public / ".chezmoiroot").write_text("other\n", encoding="utf-8")

        completed = self._run("status")

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(self._records(), [])
        self.assertIn("must contain exactly 'home'", completed.stderr)

    def test_existing_runtime_directory_must_be_owner_only(self) -> None:
        self.state.mkdir(mode=0o755)
        self.state.chmod(0o755)

        completed = self._run("status")

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(self._records(), [])
        self.assertIn(
            "must not be accessible by group or other users", completed.stderr
        )

    def test_relative_runtime_override_is_rejected(self) -> None:
        completed = self._run(
            "status",
            extra_arguments=["--state-dir", "relative-state"],
        )

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(self._records(), [])
        self.assertIn("state directory must be an absolute path", completed.stderr)

    def test_empty_home_path_is_rejected_before_it_becomes_the_checkout(self) -> None:
        completed = self._run("status", extra_arguments=["--home", ""])

        self.assertEqual(completed.returncode, 2)
        self.assertIn("path must not be empty", completed.stderr)
        self.assertEqual(self._records(), [])

    def test_chezmoi_timeout_is_reported_distinctly(self) -> None:
        source = CUTOVER.require_source(
            self.public,
            label="public",
            config=Path("chezmoi.toml"),
        )
        with (
            mock.patch.object(
                CUTOVER,
                "capture_bounded_process",
                side_effect=CUTOVER.CutoverError(
                    "public chezmoi status exceeded 120 seconds"
                ),
            ),
            self.assertRaisesRegex(CUTOVER.CutoverError, "exceeded 120 seconds"),
        ):
            CUTOVER.capture_operation(
                "status",
                executable=self.fake_chezmoi,
                source=source,
                home=self.home,
                cache_root=self.cache,
                state_root=self.state,
                show_output=False,
            )

    def test_process_timeout_kills_sigterm_ignoring_descendant(self) -> None:
        launcher = self._descendant_launcher(wait=True)
        environment = os.environ.copy()
        environment["FAKE_DESCENDANT_PID"] = str(self.descendant_pid)
        started = time.monotonic()

        with self.assertRaisesRegex(CUTOVER.CutoverError, "exceeded 1.0 seconds"):
            CUTOVER.run_bounded_process(
                [str(launcher)],
                cwd=self.root,
                environment=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=1.0,
                label="descendant timeout fixture",
            )

        self.assertLess(time.monotonic() - started, 3)
        descendant = int(self.descendant_pid.read_text(encoding="utf-8"))
        self._assert_process_gone(descendant)

    def test_completed_process_cleans_remaining_descendant(self) -> None:
        launcher = self._descendant_launcher(wait=False)
        environment = os.environ.copy()
        environment["FAKE_DESCENDANT_PID"] = str(self.descendant_pid)

        returncode = CUTOVER.run_bounded_process(
            [str(launcher)],
            cwd=self.root,
            environment=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2,
            label="completed descendant fixture",
        )

        self.assertEqual(returncode, 0)
        descendant = int(self.descendant_pid.read_text(encoding="utf-8"))
        self._assert_process_gone(descendant)

    def test_output_limit_terminates_process_immediately(self) -> None:
        launcher = self._output_launcher()
        environment = os.environ.copy()
        environment["FAKE_OUTPUT_PID"] = str(self.output_pid)
        started = time.monotonic()

        with (
            mock.patch.object(CUTOVER, "MAX_COMMAND_OUTPUT_BYTES", 1024),
            self.assertRaisesRegex(
                CUTOVER.CutoverError, "output exceeds the safety limit"
            ),
        ):
            CUTOVER.capture_bounded_process(
                [str(launcher)],
                cwd=self.root,
                environment=environment,
                stderr=subprocess.STDOUT,
                timeout=10,
                label="output limit fixture",
            )

        self.assertLess(time.monotonic() - started, 3)
        process_id = int(self.output_pid.read_text(encoding="utf-8"))
        self._assert_process_gone(process_id)

    def test_chezmoi_output_limit_error_is_preserved(self) -> None:
        source = CUTOVER.require_source(
            self.public,
            label="public",
            config=Path("chezmoi.toml"),
        )

        with (
            mock.patch.object(
                CUTOVER,
                "capture_bounded_process",
                side_effect=CUTOVER.CutoverError(
                    "public chezmoi status output exceeds the safety limit"
                ),
            ),
            self.assertRaisesRegex(
                CUTOVER.CutoverError, "output exceeds the safety limit"
            ),
        ):
            CUTOVER.capture_operation(
                "status",
                executable=self.fake_chezmoi,
                source=source,
                home=self.home,
                cache_root=self.cache,
                state_root=self.state,
                show_output=False,
            )

    def _conflict_diagnostics(
        self,
        stderr: io.TextIOBase,
        *,
        result: tuple[int, bytes] | None = None,
        error: Exception | None = None,
    ) -> None:
        source = CUTOVER.require_source(
            self.public,
            label="public",
            config=Path("chezmoi.toml"),
        )
        with (
            mock.patch.object(
                CUTOVER,
                "capture_bounded_process",
                return_value=result,
                side_effect=error,
            ),
            mock.patch.object(sys, "stderr", stderr),
        ):
            CUTOVER._print_conflict_diagnostics(
                executable=self.fake_chezmoi,
                source=source,
                home=self.home,
                cache_root=self.cache,
                state_root=self.state,
            )

    @staticmethod
    def _byte_stream() -> tuple[io.TextIOWrapper, io.BytesIO]:
        # Not line-buffered, so the heading's ordering depends on the flush.
        buffer = io.BytesIO()
        return io.TextIOWrapper(buffer, encoding="utf-8"), buffer

    @staticmethod
    def _written(stream: io.TextIOWrapper, buffer: io.BytesIO) -> str:
        stream.flush()
        return buffer.getvalue().decode("utf-8")

    def test_conflict_diagnostics_print_the_status_list(self) -> None:
        stderr, buffer = self._byte_stream()

        self._conflict_diagnostics(stderr, result=(0, b"MM .zshrc\n"))

        self.assertEqual(
            self._written(stderr, buffer), "conflicting paths:\nMM .zshrc\n"
        )

    def test_failed_status_is_reported_instead_of_its_output(self) -> None:
        for output in (b"", b"chezmoi: some error\n"):
            with self.subTest(output=output):
                stderr, buffer = self._byte_stream()

                self._conflict_diagnostics(stderr, result=(7, output))

                self.assertEqual(
                    self._written(stderr, buffer),
                    "chezmoi-cutover: could not list conflicting paths: "
                    "chezmoi status exited with status 7\n",
                )

    def test_raised_diagnostic_failure_is_reported_not_raised(self) -> None:
        stderr, buffer = self._byte_stream()

        self._conflict_diagnostics(
            stderr, error=CUTOVER.CutoverError("status fixture failure")
        )

        self.assertEqual(
            self._written(stderr, buffer),
            "chezmoi-cutover: could not list conflicting paths: "
            "status fixture failure\n",
        )

    def test_broken_stderr_cannot_replace_the_apply_error(self) -> None:
        class BrokenStream(io.TextIOWrapper):
            def write(self, text: str) -> int:
                raise BrokenPipeError("stderr closed")

        cases: list[tuple[str, tuple[int, bytes] | None, Exception | None]] = [
            ("listed", (0, b"MM .zshrc\n"), None),
            ("failed status", (7, b""), None),
            ("raised", None, CUTOVER.CutoverError("status fixture failure")),
        ]
        for name, result, error in cases:
            with self.subTest(name):
                # Returning at all is the assertion: nothing may escape.
                self._conflict_diagnostics(
                    BrokenStream(io.BytesIO(), encoding="utf-8"),
                    result=result,
                    error=error,
                )

    def test_committed_signal_is_recorded_without_ambiguous_failure(self) -> None:
        with CUTOVER.recoverable_termination_signals() as termination:
            CUTOVER.mark_operation_committed(termination)
            os.kill(os.getpid(), signal.SIGTERM)
            self.assertEqual(termination.signum, signal.SIGTERM)
            self.assertTrue(termination.committed)

    def test_committed_handlers_remain_installed_until_process_exit(self) -> None:
        previous = {
            signum: signal.getsignal(signum)
            for signum in CUTOVER.HANDLED_TERMINATION_SIGNALS
        }
        termination = None
        try:
            with CUTOVER.recoverable_termination_signals(
                retain_committed_handlers=True
            ) as termination:
                CUTOVER.mark_operation_committed(termination)

            os.kill(os.getpid(), signal.SIGTERM)
            self.assertEqual(termination.signum, signal.SIGTERM)
            self.assertTrue(termination.committed)
        finally:
            previous_mask = signal.pthread_sigmask(
                signal.SIG_BLOCK,
                set(CUTOVER.HANDLED_TERMINATION_SIGNALS),
            )
            try:
                for signum, handler in previous.items():
                    signal.signal(signum, handler)
            finally:
                signal.pthread_sigmask(signal.SIG_SETMASK, previous_mask)

    def test_shared_state_lock_rejects_a_concurrent_operator(self) -> None:
        state = CUTOVER.ensure_private_directory(self.state, label="fixture state")
        with CUTOVER.operator_lock(state):
            completed = self._run("status")

        self.assertEqual(completed.returncode, 1)
        self.assertIn(
            "another chezmoi operator command is already running", completed.stderr
        )
        self.assertEqual(self._records(), [])


class DroppedSourceTests(unittest.TestCase):
    """Pin that the public apply leaves a target alone once its source is gone.

    Moving a target to the private companion relies on this: this
    repository drops its source first, because the companion's ownership check
    refuses a target both claim, and the companion then adopts the file. The
    next `just link` must neither remove the file nor refuse it as a conflict,
    in between or after the companion rewrites it. The
    real chezmoi runs with the operator's own safe-apply arguments, and the
    source entry is a symlink into the checkout, as in `home/`. Those arguments
    include only files, dirs and symlinks, which also keeps chezmoi's remove
    entries, such as a `.chezmoiremove` file, from taking the target.
    """

    def setUp(self) -> None:
        self.executable = self._pinned_chezmoi()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.repository = root / "public"
        self.home = root / "home"
        self.cache = root / "cache"
        self.state = root / "state"
        for directory in (self.repository / "home", self.home, self.cache, self.state):
            directory.mkdir(parents=True)
        (self.repository / ".chezmoiroot").write_text("home\n", encoding="utf-8")
        config = self.repository / "chezmoi.toml"
        config.write_text("umask = 18\n", encoding="utf-8")
        self.content = self.repository / "fixturerc"
        self.content.write_text("public\n", encoding="utf-8")
        self.entry = self.repository / "home/dot_fixturerc"
        self.entry.symlink_to("../fixturerc")
        self.source = CUTOVER.SourceState(
            label="public", root=self.repository / "home", config=config
        )
        self.target = self.home / ".fixturerc"

    def _pinned_chezmoi(self) -> Path:
        """Return a chezmoi binary that still runs under the fixture's HOME.

        The operator's own resolution keeps a mise shim's name, since the shim
        is a link to `mise` that dispatches on it. Under the fixture's HOME the
        shim would no longer find this repository's pin, so a shim is resolved
        to its install here, through `mise which` with the tracked config and
        from `/`, as the hooks resolve their tools.
        """

        try:
            found = CUTOVER.resolve_executable("chezmoi", label="chezmoi")
        except CUTOVER.CutoverError as exc:
            self.fail(f"{exc}; run the suite through just")
        if not found.is_symlink():
            return found
        mise = Path(os.path.realpath(found))
        if mise.name != "mise":
            return found
        config = SCRIPT_PATH.parents[1] / "config/mise/config.toml"
        completed = subprocess.run(
            [str(mise), "which", "chezmoi"],
            cwd="/",
            env={**os.environ, "MISE_GLOBAL_CONFIG_FILE": str(config)},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        resolved = Path(completed.stdout.strip())
        self.assertTrue(resolved.is_absolute(), completed.stdout)
        self.assertTrue(resolved.is_file(), completed.stdout)
        self.assertFalse(resolved.is_symlink(), completed.stdout)
        return resolved

    def _safe_apply(self) -> subprocess.CompletedProcess[str]:
        arguments = CUTOVER.command_arguments(
            self.executable,
            self.source,
            home=self.home,
            cache_root=self.cache,
            state_root=self.state,
            operation="safe-apply",
        )
        environment = {
            "HOME": str(self.home),
            "PATH": os.environ.get("PATH", ""),
            "TMPDIR": tempfile.gettempdir(),
        }
        return subprocess.run(
            arguments,
            cwd=self.repository,
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def _assert_applied(self, completed: subprocess.CompletedProcess[str]) -> None:
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def _drop_source(self) -> None:
        self.entry.unlink()
        self.content.unlink()

    def test_first_apply_deploys_a_regular_file(self) -> None:
        self._assert_applied(self._safe_apply())

        self.assertFalse(self.target.is_symlink())
        self.assertEqual(self.target.read_text(encoding="utf-8"), "public\n")

    def test_dropping_the_source_leaves_the_deployed_file(self) -> None:
        self._assert_applied(self._safe_apply())
        self._drop_source()

        self._assert_applied(self._safe_apply())

        self.assertFalse(self.target.is_symlink())
        self.assertEqual(self.target.read_text(encoding="utf-8"), "public\n")

    def test_dropping_the_source_leaves_the_companions_copy(self) -> None:
        self._assert_applied(self._safe_apply())
        self.target.write_text("private\n", encoding="utf-8")
        self._drop_source()

        self._assert_applied(self._safe_apply())

        self.assertEqual(self.target.read_text(encoding="utf-8"), "private\n")

    def test_a_changed_target_with_its_source_present_is_refused(self) -> None:
        # The control that makes the companion test load-bearing: while the
        # source is still here, safe-apply refuses the changed file and keeps it.
        # chezmoi reports the conflict only through exit status 1 and prints
        # nothing, so the refusal is tied to the file by putting it back: the
        # same apply then succeeds.
        self._assert_applied(self._safe_apply())
        self.target.write_text("private\n", encoding="utf-8")

        completed = self._safe_apply()

        self.assertEqual(completed.returncode, 1, completed.stderr)
        self.assertEqual((completed.stdout, completed.stderr), ("", ""))
        self.assertEqual(self.target.read_text(encoding="utf-8"), "private\n")
        self.target.write_text("public\n", encoding="utf-8")
        self._assert_applied(self._safe_apply())


class CheckoutDefaultTests(unittest.TestCase):
    """Pin that an empty checkout variable means its default, as in the Justfile."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.repository = SCRIPT_PATH.parent.parent
        self.private_default = self.home / "Workspace/tgautier/dotfiles-private"

    def parse(self, environment: dict[str, str]) -> tuple[Path, Path]:
        with mock.patch.dict(os.environ, {"HOME": str(self.home), **environment}):
            arguments = CUTOVER.parse_args(["status"])
        return arguments.public_dir, arguments.private_dir

    def test_empty_values_use_the_defaults(self) -> None:
        public, private = self.parse({"DOTFILES_DIR": "", "DOTFILES_PRIVATE_DIR": ""})
        self.assertEqual(public, self.repository)
        self.assertEqual(private, self.private_default)

    def test_unset_values_use_the_defaults(self) -> None:
        with mock.patch.dict(os.environ):
            os.environ.pop("DOTFILES_DIR", None)
            os.environ.pop("DOTFILES_PRIVATE_DIR", None)
            public, private = self.parse({})
        self.assertEqual(public, self.repository)
        self.assertEqual(private, self.private_default)

    def test_set_values_and_flags_take_precedence(self) -> None:
        public, private = self.parse(
            {"DOTFILES_DIR": "/srv/public", "DOTFILES_PRIVATE_DIR": "/srv/private"}
        )
        self.assertEqual(public, Path("/srv/public"))
        self.assertEqual(private, Path("/srv/private"))
        with mock.patch.dict(os.environ, {"DOTFILES_DIR": "", "HOME": str(self.home)}):
            arguments = CUTOVER.parse_args(
                ["status", "--public-dir", "/opt/a", "--private-dir", "/opt/b"]
            )
        self.assertEqual(arguments.public_dir, Path("/opt/a"))
        self.assertEqual(arguments.private_dir, Path("/opt/b"))


class StripExternalMutationsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name)

    def test_docker_block_at_start_is_stripped(self) -> None:
        zprofile = self.home / ".zprofile"
        zprofile.write_text(
            "# The following lines were added by Docker Desktop.\n"
            'export PATH="$PATH:/Users/me/.docker/bin"\n'
            "# End of Docker Desktop section.\n"
            "\n"
            "# Login shell initialization\n"
            "echo hello\n",
            encoding="utf-8",
        )
        CUTOVER.strip_external_mutations(self.home)
        self.assertEqual(
            zprofile.read_text(encoding="utf-8"),
            "# Login shell initialization\necho hello\n",
        )

    def test_docker_block_in_middle_is_stripped(self) -> None:
        zprofile = self.home / ".zprofile"
        zprofile.write_text(
            "# first line\n"
            "# The following lines were added by Docker Desktop.\n"
            'export PATH="$PATH:/Users/me/.docker/bin"\n'
            "# End of Docker Desktop section.\n"
            "# last line\n",
            encoding="utf-8",
        )
        CUTOVER.strip_external_mutations(self.home)
        self.assertEqual(
            zprofile.read_text(encoding="utf-8"),
            "# first line\n# last line\n",
        )

    def test_file_without_docker_block_is_unchanged(self) -> None:
        zprofile = self.home / ".zprofile"
        original = "# Login shell initialization\necho hello\n"
        zprofile.write_text(original, encoding="utf-8")
        CUTOVER.strip_external_mutations(self.home)
        self.assertEqual(zprofile.read_text(encoding="utf-8"), original)

    def test_missing_file_is_skipped(self) -> None:
        CUTOVER.strip_external_mutations(self.home)
        self.assertFalse((self.home / ".zprofile").exists())

    def test_multiple_docker_blocks_are_all_stripped(self) -> None:
        zprofile = self.home / ".zprofile"
        zprofile.write_text(
            "# The following lines were added by Docker Desktop.\n"
            'export PATH="$PATH:/Users/me/.docker/bin"\n'
            "# End of Docker Desktop section.\n"
            "\n"
            "real content\n"
            "# The following lines were added by Docker Desktop.\n"
            "source /some/docker/thing\n"
            "# End of Docker Desktop section.\n",
            encoding="utf-8",
        )
        CUTOVER.strip_external_mutations(self.home)
        self.assertEqual(
            zprofile.read_text(encoding="utf-8"),
            "real content\n",
        )


if __name__ == "__main__":
    unittest.main()
