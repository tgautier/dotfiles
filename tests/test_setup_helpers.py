from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from python_launcher import PYTHON_SHEBANG

REPOSITORY = Path(__file__).resolve().parents[1]


def path_without_mise(path: str) -> str:
    """Drop every PATH entry that holds a mise, so a fixture can decide where
    mise lives without the machine's own copy answering instead."""

    kept = [
        entry for entry in path.split(os.pathsep) if not (Path(entry) / "mise").exists()
    ]
    return os.pathsep.join(kept)


def move_mise_off_path(
    environment: dict[str, str], fake_bin: Path, home: Path | None
) -> None:
    """Take the mise stub out of the fixture PATH. With a home, reinstall it as
    that home's ~/.local/bin/mise, where the mise.run installer puts it."""

    stub = fake_bin / "mise"
    if home is not None:
        local_bin = home / ".local" / "bin"
        local_bin.mkdir(parents=True)
        stub.rename(local_bin / "mise")
    else:
        stub.unlink()
    environment["PATH"] = path_without_mise(environment["PATH"])
    if shutil.which("mise", path=environment["PATH"]) is not None:
        raise AssertionError("a mise is still on the fixture PATH")


TRACKED_ROBOREV_LINE = 'ROBOREV="/opt/homebrew/bin/roborev"'
MACHINE_ROBOREV_LINE = 'ROBOREV="/home/user/.local/share/mise/shims/roborev"'


class RoborevInstallHookTests(unittest.TestCase):
    """Pin how setup keeps the tracked pre-push clean around roborev."""

    @classmethod
    def setUpClass(cls) -> None:
        just = Path(os.environ.get("JUST", ""))
        if not just.is_absolute() or not os.access(just, os.X_OK):
            raise RuntimeError(
                "JUST must name the running just executable; run `just test-setup-helpers`"
            )
        cls.just = just

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.repo = root / "repo"
        self.fake_bin = root / "bin"
        self.calls = root / "roborev-calls"
        self.fake_bin.mkdir()
        self.environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("GIT_") and key not in {"BASH_ENV", "ENV"}
        }
        self.environment.update(
            {
                "HOME": str(root),
                "PATH": f"{self.fake_bin}{os.pathsep}{self.environment['PATH']}",
                "FAKE_ROBOREV_CALLS": str(self.calls),
                "FAKE_ROBOREV_MODE": "none",
            }
        )

        # The fixture tracks the real pre-push so the test sees roborev's block
        # exactly as this repository ships it.
        hook = subprocess.run(
            ["git", "show", "HEAD:.githooks/pre-push"],
            cwd=REPOSITORY,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        self.assertIn(TRACKED_ROBOREV_LINE, hook.splitlines())
        self.hook = self.repo / ".githooks/pre-push"
        self.hook.parent.mkdir(parents=True)
        self.hook.write_text(hook, encoding="utf-8")
        self.hook.chmod(0o755)
        for arguments in (
            ["git", "init", "--quiet"],
            ["git", "add", ".githooks/pre-push"],
            [
                "git",
                "-c",
                "user.name=Fixture",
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
            subprocess.run(arguments, cwd=self.repo, env=self.environment, check=True)
        self.tracked = self.hook.read_text(encoding="utf-8")

        # Stand-in for `roborev install-hook`: "path" swaps the baked binary
        # line the way Linux installs do, "block" also bumps the block version.
        fake = self.fake_bin / "roborev"
        fake.write_text(
            PYTHON_SHEBANG
            + textwrap.dedent(
                f"""\
                import os
                from pathlib import Path
                import sys

                with open(os.environ["FAKE_ROBOREV_CALLS"], "a", encoding="utf-8") as calls:
                    calls.write(os.getcwd() + " " + " ".join(sys.argv[1:]) + "\\n")
                mode = os.environ["FAKE_ROBOREV_MODE"]
                hook = Path(".githooks/pre-push")
                text = hook.read_text(encoding="utf-8")
                if mode in ("path", "block"):
                    text = text.replace({TRACKED_ROBOREV_LINE!r}, {MACHINE_ROBOREV_LINE!r})
                if mode == "block":
                    text = text.replace("pre-push hook v3", "pre-push hook v4")
                hook.write_text(text, encoding="utf-8")
                """
            ),
            encoding="utf-8",
        )
        fake.chmod(0o700)

    def run_helper(self, mode: str) -> subprocess.CompletedProcess[str]:
        environment = dict(self.environment, FAKE_ROBOREV_MODE=mode)
        return subprocess.run(
            [str(self.just), "_roborev-install-hook", str(self.repo)],
            cwd=REPOSITORY,
            env=environment,
            check=False,
            capture_output=True,
            text=True,
        )

    def status(self) -> str:
        return subprocess.run(
            ["git", "status", "--porcelain=v1"],
            cwd=self.repo,
            env=self.environment,
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    def assert_installer_ran_once_in_repo(self) -> None:
        calls = self.calls.read_text(encoding="utf-8").splitlines()
        self.assertEqual(calls, [f"{self.repo.resolve()} install-hook"])

    def test_path_only_rewrite_is_restored(self) -> None:
        completed = self.run_helper("path")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assert_installer_ran_once_in_repo()
        self.assertEqual(self.status(), "")
        self.assertEqual(self.hook.read_text(encoding="utf-8"), self.tracked)
        self.assertIn("Kept the tracked roborev path", completed.stdout)

    def test_unchanged_hook_stays_clean_and_quiet(self) -> None:
        completed = self.run_helper("none")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assert_installer_ran_once_in_repo()
        self.assertEqual(self.status(), "")
        self.assertNotIn("Kept the tracked roborev path", completed.stdout)
        self.assertEqual(completed.stderr, "")

    def test_block_upgrade_is_left_for_review(self) -> None:
        completed = self.run_helper("block")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("beyond its binary path", completed.stderr)
        hook = self.hook.read_text(encoding="utf-8")
        self.assertIn("pre-push hook v4", hook)
        self.assertIn(MACHINE_ROBOREV_LINE, hook.splitlines())

    def test_existing_local_edit_is_never_discarded(self) -> None:
        with self.hook.open("a", encoding="utf-8") as handle:
            handle.write("# local edit\n")

        completed = self.run_helper("path")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("left as is", completed.stderr)
        lines = self.hook.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[-1], "# local edit")
        self.assertIn(MACHINE_ROBOREV_LINE, lines)


class UpdateBrewSudoTests(unittest.TestCase):
    """Pin the sudo pre-authentication at the start of update-brew."""

    @classmethod
    def setUpClass(cls) -> None:
        just = Path(os.environ.get("JUST", ""))
        if not just.is_absolute() or not os.access(just, os.X_OK):
            raise RuntimeError(
                "JUST must name the running just executable; run `just test-setup-helpers`"
            )
        cls.just = just

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        fake_bin = root / "bin"
        fake_bin.mkdir()
        self.root = root
        self.fake_bin = fake_bin
        self.calls = root / "calls"
        self.calls.touch()
        stubs = {
            "uname": 'printf "%s\\n" "$FAKE_UNAME"\n',
            "sudo": 'printf "sudo %s\\n" "$*" >> "$FAKE_CALLS"\nexit "$FAKE_SUDO_STATUS"\n',
            "brew": 'printf "brew %s\\n" "$*" >> "$FAKE_CALLS"\n',
            # Logs where it ran and which config it was given, so the test can
            # pin the checkout-scoped install like setup's.
            "mise": (
                'printf "mise %s %s %s\\n" "$*" "$PWD" '
                '"${MISE_GLOBAL_CONFIG_FILE-unset}" >> "$FAKE_CALLS"\n'
                'exit "$FAKE_MISE_STATUS"\n'
            ),
        }
        for name, body in stubs.items():
            stub = fake_bin / name
            stub.write_text("#!/bin/sh\n" + body, encoding="utf-8")
            stub.chmod(0o755)
        self.environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("GIT_") and key not in {"BASH_ENV", "ENV"}
        }
        self.environment.update(
            {
                "HOME": str(root),
                "PATH": f"{fake_bin}{os.pathsep}{self.environment['PATH']}",
                "FAKE_CALLS": str(self.calls),
                "MISE_GLOBAL_CONFIG_FILE": str(root / "deployed-config.toml"),
            }
        )

    def run_recipe(
        self, uname: str, sudo_status: int, mise_status: int = 0
    ) -> subprocess.CompletedProcess[str]:
        environment = dict(
            self.environment,
            FAKE_UNAME=uname,
            FAKE_SUDO_STATUS=str(sudo_status),
            FAKE_MISE_STATUS=str(mise_status),
        )
        return subprocess.run(
            [str(self.just), "--justfile", str(REPOSITORY / "Justfile"), "update-brew"],
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def calls_made(self) -> list[str]:
        return self.calls.read_text(encoding="utf-8").splitlines()

    def test_macos_without_sudo_stops_before_brew(self) -> None:
        completed = self.run_recipe("Darwin", 1)

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("sudo authentication failed", completed.stderr)
        self.assertEqual(self.calls_made(), ["sudo -v"])

    def test_macos_with_sudo_authenticates_before_brew_update(self) -> None:
        completed = self.run_recipe("Darwin", 0)

        self.assertEqual(completed.returncode, 0, completed.stderr)
        calls = self.calls_made()
        self.assertEqual(calls[:2], ["sudo -v", "brew update"])
        self.assertIn("brew upgrade", calls)

    def test_macos_installs_mise_tools_before_bundle_cleanup(self) -> None:
        completed = self.run_recipe("Darwin", 0)

        self.assertEqual(completed.returncode, 0, completed.stderr)
        calls = self.calls_made()
        config = REPOSITORY.resolve() / "config" / "mise" / "config.toml"
        install = f"mise install --locked / {config}"
        cleanup = next(c for c in calls if c.startswith("brew bundle cleanup"))
        self.assertEqual(calls.count(install), 1, calls)
        self.assertLess(calls.index("brew upgrade"), calls.index(install))
        self.assertLess(calls.index(install), calls.index(cleanup))

    def test_failed_mise_install_keeps_homebrew_copies(self) -> None:
        completed = self.run_recipe("Darwin", 0, mise_status=1)

        self.assertNotEqual(completed.returncode, 0)
        calls = self.calls_made()
        self.assertTrue(any(c.startswith("mise install --locked") for c in calls))
        self.assertFalse(any(c.startswith("brew bundle cleanup") for c in calls), calls)

    def test_mise_only_in_local_bin_still_installs_before_cleanup(self) -> None:
        # A non-login shell lacks ~/.local/bin, where mise.run installs mise.
        move_mise_off_path(self.environment, self.fake_bin, self.root)

        completed = self.run_recipe("Darwin", 0)

        self.assertEqual(completed.returncode, 0, completed.stderr)
        calls = self.calls_made()
        install = next(c for c in calls if c.startswith("mise install --locked"))
        cleanup = next(c for c in calls if c.startswith("brew bundle cleanup"))
        self.assertLess(calls.index(install), calls.index(cleanup))

    def test_mise_lookup_makes_a_relative_path_entry_absolute(self) -> None:
        # zshenv puts ./bin first on PATH, and callers run the result after
        # cd /, so the lookup must print an absolute path to the same file.
        move_mise_off_path(self.environment, self.fake_bin, None)
        relative_bin = self.root / "relative-bin"
        relative_bin.mkdir()
        stub = relative_bin / "mise"
        stub.write_text("#!/bin/sh\n", encoding="utf-8")
        stub.chmod(0o755)
        entry = os.path.relpath(relative_bin, REPOSITORY)
        self.assertFalse(Path(entry).is_absolute())
        self.environment["PATH"] = f"{entry}{os.pathsep}{self.environment['PATH']}"

        completed = subprocess.run(
            [str(self.just), "--justfile", str(REPOSITORY / "Justfile"), "_mise-bin"],
            env=self.environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        printed = completed.stdout.strip()
        self.assertTrue(Path(printed).is_absolute(), printed)
        self.assertEqual(Path(printed).resolve(), stub.resolve())

    def test_missing_mise_stops_before_homebrew_changes_anything(self) -> None:
        move_mise_off_path(self.environment, self.fake_bin, None)

        completed = self.run_recipe("Darwin", 0)

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn(
            "mise not found on PATH or at ~/.local/bin/mise", completed.stderr
        )
        self.assertEqual(self.calls_made(), ["sudo -v"])

    def test_linux_skips_homebrew_entirely(self) -> None:
        # Linux and WSL have no Homebrew: neither sudo nor brew runs.
        completed = self.run_recipe("Linux", 1)

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("Homebrew is macOS-only", completed.stdout)
        self.assertEqual(self.calls_made(), [])


def readme_base_packages() -> list[str]:
    """Read the step 3 list straight from README.md, independently of the
    parser the recipes use, so a parser regression cannot pass by agreeing
    with itself."""

    lines = (REPOSITORY / "README.md").read_text(encoding="utf-8").splitlines()
    step = next(
        index for index, line in enumerate(lines) if "Install essential tools" in line
    )
    start = next(
        index
        for index, line in enumerate(lines)
        if index > step and line.strip().startswith("sudo apt install -y ")
    )
    command = ""
    for line in lines[start:]:
        command += " " + line.strip().removesuffix("\\")
        if not line.rstrip().endswith("\\"):
            break
    return command.split()[4:]


class LinuxAptBaseTests(unittest.TestCase):
    """Pin how the README's step 3 apt list reaches a machine."""

    @classmethod
    def setUpClass(cls) -> None:
        just = Path(os.environ.get("JUST", ""))
        if not just.is_absolute() or not os.access(just, os.X_OK):
            raise RuntimeError(
                "JUST must name the running just executable; run `just test-setup-helpers`"
            )
        cls.just = just
        cls.expected = readme_base_packages()
        if len(cls.expected) < 10 or "rustup" not in cls.expected:
            raise RuntimeError(f"README step 3 list looks wrong: {cls.expected}")

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        fake_bin = root / "bin"
        fake_bin.mkdir()
        self.calls = root / "calls"
        self.calls.touch()
        # sudo logs each argument in brackets, so a package list passed as one
        # argument logs as one bracket and fails the per-package expectation.
        stubs = {
            "uname": '#!/bin/sh\nprintf "%s\\n" "$FAKE_UNAME"\n',
            "sudo": "#!/bin/sh\n{ printf sudo; printf ' [%s]' \"$@\"; printf '\\n'; } >> \"$FAKE_CALLS\"\n",
            # Only `command -v apt-get` reaches it (a Mac has none); sudo is
            # stubbed, so a direct call would be a recipe bug and is logged.
            "apt-get": "#!/bin/sh\n{ printf apt-get; printf ' [%s]' \"$@\"; printf '\\n'; } >> \"$FAKE_CALLS\"\n",
            # dpkg-query -W -f=FORMAT PACKAGE renders FORMAT once per installed
            # architecture, the way dpkg-query does, so a format without a
            # separator concatenates the statuses. Unknown packages exit 1, a
            # removed one keeps its config files, a multi-arch one is removed
            # for one architecture and installed for the other, and everything
            # else is installed. FAKE_BROKEN_DB fails as dpkg does on an
            # unreadable database, with exit 2.
            "dpkg-query": PYTHON_SHEBANG
            + textwrap.dedent(
                """\
                import os
                import sys

                args = sys.argv[1:]
                formats = [arg.removeprefix("-f=") for arg in args if arg.startswith("-f=")]
                if args[:1] != ["-W"] or len(formats) != 1:
                    sys.exit(f"dpkg-query stub: unexpected arguments {args}")
                package = args[-1]
                if os.environ.get("FAKE_BROKEN_DB"):
                    sys.stderr.write("dpkg-query: error: cannot read the package database\\n")
                    sys.exit(2)


                def listed(name):
                    return package in os.environ.get(name, "").split()


                if listed("FAKE_UNKNOWN"):
                    sys.exit(1)
                if listed("FAKE_REMOVED"):
                    statuses = ["config-files"]
                elif listed("FAKE_MULTIARCH"):
                    statuses = ["config-files", "installed"]
                else:
                    statuses = ["installed"]
                for status in statuses:
                    rendered = formats[0].replace("${db:Status-Status}", status)
                    sys.stdout.write(rendered.replace("\\\\n", "\\n"))
                """
            ),
        }
        for name, body in stubs.items():
            stub = fake_bin / name
            stub.write_text(body, encoding="utf-8")
            stub.chmod(0o755)
        self.environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("GIT_") and key not in {"BASH_ENV", "ENV"}
        }
        self.environment.update(
            {
                "HOME": str(root),
                "PATH": f"{fake_bin}{os.pathsep}{self.environment['PATH']}",
                "FAKE_CALLS": str(self.calls),
                "FAKE_UNKNOWN": "",
                "FAKE_REMOVED": "",
                "FAKE_MULTIARCH": "",
                "FAKE_BROKEN_DB": "",
            }
        )

    def run_recipe(
        self, recipe: str, uname: str, **extra: str
    ) -> subprocess.CompletedProcess[str]:
        environment = dict(self.environment, FAKE_UNAME=uname, **extra)
        return subprocess.run(
            [str(self.just), "--justfile", str(REPOSITORY / "Justfile"), recipe],
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def calls_made(self) -> list[str]:
        return self.calls.read_text(encoding="utf-8").splitlines()

    @staticmethod
    def call(*args: str) -> str:
        return "sudo" + "".join(f" [{arg}]" for arg in args)

    def test_linux_installs_the_readme_list(self) -> None:
        completed = self.run_recipe("linux-apt-base", "Linux")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            self.calls_made(),
            [
                self.call("apt-get", "update"),
                self.call("apt-get", "install", "-y", *self.expected),
            ],
        )

    def test_off_linux_refuses_without_running_apt(self) -> None:
        completed = self.run_recipe("linux-apt-base", "Darwin")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("needs Linux with apt", completed.stderr)
        self.assertEqual(self.calls_made(), [])

    def test_missing_reports_unknown_and_removed_packages_in_readme_order(self) -> None:
        unknown, removed = self.expected[-1], self.expected[1]
        completed = self.run_recipe(
            "_linux-apt-base-missing",
            "Linux",
            FAKE_UNKNOWN=unknown,
            FAKE_REMOVED=removed,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.splitlines(), [removed, unknown])

    def test_missing_prints_nothing_when_all_are_installed(self) -> None:
        # One multi-arch package is installed for only one architecture.
        completed = self.run_recipe(
            "_linux-apt-base-missing", "Linux", FAKE_MULTIARCH=self.expected[2]
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout, "")

    def test_update_apt_installs_the_base_list_before_upgrading(self) -> None:
        completed = self.run_recipe("update-apt", "Linux")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            self.calls_made(),
            [
                self.call("apt-get", "update"),
                self.call("apt-get", "install", "-y", *self.expected),
                self.call("apt-get", "upgrade", "-y"),
            ],
        )

    def test_update_apt_does_nothing_off_linux(self) -> None:
        completed = self.run_recipe("update-apt", "Darwin")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(self.calls_made(), [])

    def test_warn_names_missing_packages_and_the_recipe_without_sudo(self) -> None:
        unknown, removed = self.expected[-1], self.expected[1]
        completed = self.run_recipe(
            "_linux-apt-base-warn", "Linux", FAKE_UNKNOWN=unknown, FAKE_REMOVED=removed
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout, "")
        self.assertEqual(
            completed.stderr.strip(),
            "setup: missing README step 3 apt packages (install with 'just linux-apt-base'): "
            f"{removed} {unknown}",
        )
        self.assertEqual(self.calls_made(), [])

    def test_missing_fails_on_a_package_database_error(self) -> None:
        completed = self.run_recipe(
            "_linux-apt-base-missing", "Linux", FAKE_BROKEN_DB="1"
        )

        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(completed.stdout, "")
        self.assertIn(
            f"dpkg-query failed for {self.expected[0]} (exit 2)", completed.stderr
        )
        self.assertIn("cannot read the package database", completed.stderr)

    def test_warn_reports_an_unchecked_list_without_failing_setup(self) -> None:
        completed = self.run_recipe("_linux-apt-base-warn", "Linux", FAKE_BROKEN_DB="1")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn(
            "could not check the README step 3 apt packages", completed.stderr
        )
        self.assertNotIn("missing README step 3 apt packages", completed.stderr)
        self.assertEqual(self.calls_made(), [])

    def test_warn_is_silent_when_all_are_installed(self) -> None:
        completed = self.run_recipe("_linux-apt-base-warn", "Linux")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual((completed.stdout, completed.stderr), ("", ""))
        self.assertEqual(self.calls_made(), [])

    def test_linux_system_checks_ubuntu_before_any_apt_change(self) -> None:
        # linux-git's Ubuntu check is the aggregate's only host gate, so it must
        # run before linux-apt-base or any other apt-changing dependency.
        dumped = subprocess.run(
            [
                str(self.just),
                "--justfile",
                str(REPOSITORY / "Justfile"),
                "--dump",
                "--dump-format",
                "json",
            ],
            env=self.environment,
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        ).stdout
        dependencies = [
            dependency["recipe"]
            for dependency in json.loads(dumped)["recipes"]["linux-system"][
                "dependencies"
            ]
        ]

        self.assertEqual(dependencies[0], "linux-git")
        self.assertIn("linux-apt-base", dependencies[1:])

    def test_setup_runs_the_warning_on_linux_only(self) -> None:
        # setup itself installs packages and deploys files, so pin its wiring
        # through the dry-run body: the warning runs under a Linux guard, and
        # through the running just, since it comes before mise puts just on PATH.
        justfile = REPOSITORY / "Justfile"
        dry_run = subprocess.run(
            [str(self.just), "--justfile", str(justfile), "--dry-run", "setup"],
            env=self.environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        ).stderr
        # just's quote() always single-quotes; the dry run drops the recipe indent.
        self.assertIn(
            'if [[ "$(uname -s)" == Linux ]]; then\n'
            f"    '{self.just}' --justfile '{justfile}' _linux-apt-base-warn\nfi",
            dry_run,
        )


def justfile_python_files() -> list[str]:
    """Read the python_files list from the Justfile assignment."""

    prefix = "python_files := "
    for line in (REPOSITORY / "Justfile").read_text(encoding="utf-8").splitlines():
        if line.startswith(prefix):
            return line[len(prefix) :].strip('"').split()
    raise AssertionError("the Justfile has no python_files assignment")


class PrivateLinuxRecipeTests(unittest.TestCase):
    """Pin when linux-app and linux-apt act on the private companion, and the wiring."""

    PRIVATE_RECIPE = (
        "linux-app-install *args:\n"
        '    printf \'install [%s]\\n\' "{{args}}" >> "$APP_LOG"\n'
        '    exit "${APP_STATUS:-0}"\n'
    )

    @classmethod
    def setUpClass(cls) -> None:
        just = Path(os.environ.get("JUST", ""))
        if not just.is_absolute() or not os.access(just, os.X_OK):
            raise RuntimeError(
                "JUST must name the running just executable; run `just test-setup-helpers`"
            )
        real_grep = shutil.which("grep")
        if real_grep is None:
            raise RuntimeError("grep not found on PATH")
        cls.just = just
        cls.real_grep = real_grep

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        fake_bin = root / "bin"
        fake_bin.mkdir()
        self.private = root / "private"
        self.log = root / "app.log"
        self.proc_version = root / "proc-version"
        self.proc_version.write_text("Linux version 7.0.0-generic\n", encoding="utf-8")
        stubs = {
            "uname": '#!/bin/sh\nprintf "%s\\n" "$FAKE_UNAME"\n',
            "sudo": '#!/bin/sh\nprintf "sudo %s\\n" "$*" >> "$APP_LOG"\n',
            "apt-get": "#!/bin/sh\nexit 0\n",
            # Reads a fixture in place of /proc/version, so the WSL branch is
            # reachable on any host; every other grep call is passed through.
            "grep": (
                "#!/usr/bin/env bash\n"
                "args=()\n"
                'for arg in "$@"; do\n'
                "    [[ $arg == /proc/version ]] && arg=$FAKE_PROC_VERSION\n"
                '    args+=("$arg")\n'
                "done\n"
                'exec "$REAL_GREP" "${args[@]}"\n'
            ),
        }
        for name, body in stubs.items():
            stub = fake_bin / name
            stub.write_text(body, encoding="utf-8")
            stub.chmod(0o755)
        self.environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("GIT_") and key not in {"BASH_ENV", "ENV"}
        }
        self.environment.update(
            {
                "HOME": str(root),
                "PATH": f"{fake_bin}{os.pathsep}{self.environment['PATH']}",
                "DOTFILES_PRIVATE_DIR": str(self.private),
                "REAL_GREP": self.real_grep,
                "FAKE_PROC_VERSION": str(self.proc_version),
                "FAKE_UNAME": "Linux",
                "APP_LOG": str(self.log),
            }
        )

    def write_private_justfile(self, content: str) -> None:
        self.private.mkdir(exist_ok=True)
        (self.private / "justfile").write_text(content, encoding="utf-8")

    def run_linux_app(self, **environment: str) -> subprocess.CompletedProcess[str]:
        return self.run_recipe("linux-app", **environment)

    def run_recipe(
        self, recipe: str, **environment: str
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(self.just), "--justfile", str(REPOSITORY / "Justfile"), recipe],
            env=dict(self.environment, **environment),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def calls(self) -> list[str]:
        if not self.log.exists():
            return []
        return self.log.read_text(encoding="utf-8").splitlines()

    def test_present_recipe_runs_once_with_no_argument(self) -> None:
        self.write_private_justfile(self.PRIVATE_RECIPE)
        completed = self.run_linux_app()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(self.calls(), ["install []"])

    def test_failing_recipe_fails_the_public_recipe(self) -> None:
        self.write_private_justfile(self.PRIVATE_RECIPE)
        completed = self.run_linux_app(APP_STATUS="3")
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(self.calls(), ["install []"])

    def test_absent_checkout_skips_with_a_message(self) -> None:
        completed = self.run_linux_app()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("no private companion justfile", completed.stdout)
        self.assertEqual(self.calls(), [])

    def test_justfile_without_the_recipe_skips_with_a_message(self) -> None:
        self.write_private_justfile("linux-app-install-extra:\n    true\n")
        completed = self.run_linux_app()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("has no linux-app-install recipe", completed.stdout)
        self.assertEqual(self.calls(), [])

    def test_unreadable_private_justfile_fails_instead_of_skipping(self) -> None:
        self.write_private_justfile("linux-app-install:\n    true\n  broken(\n")
        completed = self.run_linux_app()
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("cannot list the recipes", completed.stderr)
        self.assertEqual(self.calls(), [])

    def make_private_unsearchable(self) -> None:
        if os.geteuid() == 0:
            self.skipTest("root can search a directory without the search bit")
        self.private.chmod(0)
        self.addCleanup(self.private.chmod, 0o755)

    def test_unsearchable_checkout_fails_instead_of_skipping(self) -> None:
        self.write_private_justfile(self.PRIVATE_RECIPE)
        self.make_private_unsearchable()
        completed = self.run_linux_app()
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("cannot read the private companion justfile", completed.stderr)
        self.assertEqual(self.calls(), [])

    def test_checkout_under_a_regular_file_fails_instead_of_skipping(self) -> None:
        blocker = self.private.parent / "blocker"
        blocker.write_text("", encoding="utf-8")
        completed = self.run_linux_app(DOTFILES_PRIVATE_DIR=str(blocker / "private"))
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("cannot read the private companion justfile", completed.stderr)

    def test_dangling_checkout_symlink_fails_instead_of_skipping(self) -> None:
        self.private.symlink_to(self.private.parent / "nowhere")
        completed = self.run_linux_app()
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("cannot read the private companion justfile", completed.stderr)

    def test_checkout_under_missing_directories_skips(self) -> None:
        deep = self.private.parent / "missing" / "deeper" / "private"
        completed = self.run_linux_app(DOTFILES_PRIVATE_DIR=str(deep))
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("no private companion justfile", completed.stdout)

    def test_linux_apt_installs_a_present_list(self) -> None:
        (self.private / "apt").mkdir(parents=True)
        (self.private / "apt" / "packages.linux").write_text(
            "# comment\npkg-one\n", encoding="utf-8"
        )
        completed = self.run_recipe("linux-apt")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            self.calls(), ["sudo apt-get update", "sudo apt-get install -y pkg-one"]
        )

    def test_linux_apt_skips_an_absent_checkout(self) -> None:
        completed = self.run_recipe("linux-apt")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("nothing to install", completed.stdout)
        self.assertEqual(self.calls(), [])

    def test_linux_apt_fails_on_an_unsearchable_checkout(self) -> None:
        (self.private / "apt").mkdir(parents=True)
        (self.private / "apt" / "packages.linux").write_text(
            "pkg-one\n", encoding="utf-8"
        )
        self.make_private_unsearchable()
        completed = self.run_recipe("linux-apt")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("cannot read the private apt list", completed.stderr)
        self.assertEqual(self.calls(), [])

    def test_wsl_does_nothing(self) -> None:
        self.write_private_justfile(self.PRIVATE_RECIPE)
        self.proc_version.write_text(
            "Linux version 6.6.0-microsoft-standard-WSL2\n", encoding="utf-8"
        )
        completed = self.run_linux_app()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(self.calls(), [])

    def test_macos_does_nothing(self) -> None:
        self.write_private_justfile(self.PRIVATE_RECIPE)
        completed = self.run_linux_app(FAKE_UNAME="Darwin")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(self.calls(), [])

    def test_linux_system_and_update_run_it_after_their_apt_steps(self) -> None:
        dumped = subprocess.run(
            [
                str(self.just),
                "--justfile",
                str(REPOSITORY / "Justfile"),
                "--dump",
                "--dump-format",
                "json",
            ],
            env=self.environment,
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        ).stdout
        recipes = json.loads(dumped)["recipes"]

        def dependencies(name: str) -> list[str]:
            return [
                dependency["recipe"] for dependency in recipes[name]["dependencies"]
            ]

        self.assertEqual(dependencies("linux-system")[-2:], ["linux-apt", "linux-app"])
        self.assertEqual(dependencies("update")[:2], ["update-apt", "linux-app"])


class MiseAndPythonGateTests(unittest.TestCase):
    """Pin the mise-lock convergence check and lint-python's file list."""

    @classmethod
    def setUpClass(cls) -> None:
        just = Path(os.environ.get("JUST", ""))
        if not just.is_absolute() or not os.access(just, os.X_OK):
            raise RuntimeError(
                "JUST must name the running just executable; run `just test-setup-helpers`"
            )
        cls.just = just

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        fake_bin = root / "bin"
        fake_bin.mkdir()
        self.root = root
        self.fake_bin = fake_bin
        self.calls = root / "calls"
        self.calls.touch()
        self.configs = root / "configs"
        self.configs.touch()
        self.locked = root / "locked"
        self.locked.touch()
        stubs = {
            # The dry run answers with FAKE_PENDING; FAKE_LOCK_STATUS fails the
            # writing pass; `which python3` answers with FAKE_PYTHON. Each call also records its working directory,
            # the config mise was given, and the MISE_LOCKED it saw.
            "mise": textwrap.dedent(
                """\
                printf 'mise %s\\n' "$*" >> "$FAKE_CALLS"
                printf '%s %s\\n' "$PWD" "${MISE_GLOBAL_CONFIG_FILE-unset}" >> "$FAKE_CONFIGS"
                printf '%s\\n' "${MISE_LOCKED-unset}" >> "$FAKE_LOCKED"
                case "$*" in
                    *--dry-run*) printf '%s\\n' "$FAKE_PENDING" ;;
                    "which python3")
                        # _python must clear the variable that overrides the pin.
                        [ -z "${MISE_PYTHON_VERSION+set}" ] || exit 9
                        printf '%s\\n' "$FAKE_PYTHON" ;;
                    *) exit "$FAKE_LOCK_STATUS" ;;
                esac
                """
            ),
            "ruff": 'printf "ruff %s\\n" "$*" >> "$FAKE_CALLS"\n',
            "ty": 'printf "ty %s\\n" "$*" >> "$FAKE_CALLS"\n',
        }
        for name, body in stubs.items():
            stub = fake_bin / name
            stub.write_text("#!/bin/sh\n" + body, encoding="utf-8")
            stub.chmod(0o755)
        self.environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("GIT_")
            and key not in {"BASH_ENV", "ENV", "MISE_LOCKED"}
        }
        # update-mise ends with _mise-global-fallback, which links into HOME
        # from DOTFILES_DIR: keep both inside the fixture, never the real HOME.
        self.home = root / "home"
        self.home.mkdir()
        self.checkout = root / "public"
        (self.checkout / "config" / "mise" / ".mise").mkdir(parents=True)
        for name in ("config.toml", "mise.lock"):
            (self.checkout / "config" / "mise" / name).write_text("", encoding="utf-8")
        self.environment.update(
            {
                "HOME": str(self.home),
                "DOTFILES_DIR": str(self.checkout),
                "PATH": f"{fake_bin}{os.pathsep}{self.environment['PATH']}",
                "FAKE_CALLS": str(self.calls),
                "FAKE_CONFIGS": str(self.configs),
                "FAKE_LOCKED": str(self.locked),
                "MISE_GLOBAL_CONFIG_FILE": str(root / "deployed-config.toml"),
                "FAKE_PENDING": "[]",
                "FAKE_LOCK_STATUS": "0",
                "FAKE_PYTHON": sys.executable,
            }
        )

    def run_just(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(self.just), "--justfile", str(REPOSITORY / "Justfile"), *arguments],
            env=self.environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=120,
        )

    def calls_made(self) -> list[str]:
        return self.calls.read_text(encoding="utf-8").splitlines()

    def test_mise_lock_passes_when_a_second_pass_changes_nothing(self) -> None:
        completed = self.run_just("mise-lock")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            self.calls_made(),
            ["mise lock --global", "mise lock --global --dry-run --json"],
        )
        # Both passes lock this checkout's config from /, not an inherited
        # deployed one.
        scoped = f"/ {REPOSITORY.resolve() / 'config' / 'mise' / 'config.toml'}"
        self.assertEqual(
            self.configs.read_text(encoding="utf-8").splitlines(), [scoped, scoped]
        )

    def test_mise_lock_fails_and_shows_pending_changes(self) -> None:
        self.environment["FAKE_PENDING"] = '[{"tool": "ruff"}]'

        completed = self.run_just("mise-lock")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn('[{"tool": "ruff"}]', completed.stderr)

    def test_mise_lock_stops_when_locking_fails(self) -> None:
        self.environment["FAKE_LOCK_STATUS"] = "3"

        completed = self.run_just("mise-lock")

        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(self.calls_made(), ["mise lock --global"])

    def test_update_mise_excludes_the_deliberate_pins_then_locks(self) -> None:
        completed = self.run_just("update-mise")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        # Exact calls, so an extra or missing exclude fails the test.
        self.assertEqual(
            self.calls_made(),
            [
                "mise self-update --yes",
                "mise outdated",
                "mise upgrade --bump --exclude github:kenn-io/roborev --exclude ruff --exclude ty",
                "mise lock --global",
                "mise lock --global --dry-run --json",
            ],
        )
        # Everything after the binary update reads this checkout's config from
        # /, where the deployed config cannot load as a project config.
        scoped = f"/ {REPOSITORY.resolve() / 'config' / 'mise' / 'config.toml'}"
        self.assertEqual(
            self.configs.read_text(encoding="utf-8").splitlines()[1:], [scoped] * 4
        )
        # The config locks installs to the lock, so outdated and upgrade must
        # lift locked mode or they report everything up to date. The lock
        # refresh that follows must not inherit that override.
        self.assertEqual(
            self.locked.read_text(encoding="utf-8").splitlines(),
            ["unset", "0", "0", "unset", "unset"],
        )
        # The update then repairs the global mise links, as setup does.
        source = (self.checkout / "config" / "mise").resolve()
        for name in ("config.toml", "mise.lock", ".mise"):
            with self.subTest(name=name):
                link = self.home / ".config" / "mise" / name
                self.assertEqual(link.readlink(), source / name)

    def test_update_mise_finds_mise_in_local_bin_off_path(self) -> None:
        self.environment["HOME"] = str(self.root)
        move_mise_off_path(self.environment, self.fake_bin, self.root)

        completed = self.run_just("update-mise")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        # The same five calls as on PATH, including mise-lock's two passes.
        self.assertEqual(len(self.calls_made()), 5, self.calls_made())
        self.assertEqual(self.calls_made()[-1], "mise lock --global --dry-run --json")

    def test_update_mise_without_mise_names_the_remedy(self) -> None:
        self.environment["HOME"] = str(self.root)
        move_mise_off_path(self.environment, self.fake_bin, None)

        completed = self.run_just("update-mise")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("run 'just setup' to install it", completed.stderr)
        self.assertEqual(self.calls_made(), [])

    def test_lint_python_formats_lints_and_type_checks_every_listed_file(self) -> None:
        listed = " ".join(justfile_python_files())

        completed = self.run_just("lint-python")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            self.calls_made(),
            [
                "mise which python3",
                "mise which python3",
                f"ruff format --check {listed}",
                f"ruff check {listed}",
                f"ty check --python-platform linux {listed}",
                f"ty check --python-platform darwin {listed}",
            ],
        )
        # Both lookups read the tracked config from /, not the deployed one.
        tracked = REPOSITORY / "config/mise/config.toml"
        self.assertEqual(
            self.configs.read_text(encoding="utf-8").splitlines(),
            [f"/ {tracked}"] * 2,
        )

    def test_lint_python_ignores_a_python_version_override(self) -> None:
        self.environment["MISE_PYTHON_VERSION"] = "3.12"

        completed = self.run_just("lint-python")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(self.calls_made()[:2], ["mise which python3"] * 2)

    def test_lint_python_stops_when_the_pinned_python_is_missing(self) -> None:
        self.environment["FAKE_PYTHON"] = ""

        completed = self.run_just("lint-python")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("is not installed; run 'just setup'", completed.stderr)
        self.assertEqual(self.calls_made(), ["mise which python3"])

    def test_lint_python_fails_when_a_tracked_script_is_not_listed(self) -> None:
        # bin/chezmoi-cutover has no .py suffix, so only its shebang marks it.
        listed = [
            name for name in justfile_python_files() if name != "bin/chezmoi-cutover"
        ]

        completed = self.run_just(f"python_files={' '.join(listed)}", "lint-python")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("> bin/chezmoi-cutover", completed.stderr)
        self.assertEqual(self.calls_made(), [])

    def test_lint_python_fails_when_a_listed_file_is_not_python(self) -> None:
        listed = [*justfile_python_files(), "bin/op-ssh-sign"]

        completed = self.run_just(f"python_files={' '.join(listed)}", "lint-python")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("< bin/op-ssh-sign", completed.stderr)
        self.assertEqual(self.calls_made(), [])


class MiseGlobalFallbackTests(unittest.TestCase):
    """Pin setup's link to the tracked mise config where a machine has none."""

    NAMES = ("config.toml", "mise.lock", ".mise")

    @classmethod
    def setUpClass(cls) -> None:
        just = Path(os.environ.get("JUST", ""))
        if not just.is_absolute() or not os.access(just, os.X_OK):
            raise RuntimeError(
                "JUST must name the running just executable; run `just test-setup-helpers`"
            )
        cls.just = just

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.home = root / "home"
        self.home.mkdir()
        # A checkout other than this repository, as DOTFILES_DIR selects it,
        # so the links must follow the configured checkout, not the Justfile.
        self.source = root / "public" / "config" / "mise"
        (self.source / ".mise").mkdir(parents=True)
        (self.source / "config.toml").write_text("[tools]\n", encoding="utf-8")
        (self.source / "mise.lock").write_text("", encoding="utf-8")
        self.assertNotEqual(self.source, REPOSITORY / "config" / "mise")
        self.target = self.home / ".config" / "mise"

    def run_fallback(self) -> subprocess.CompletedProcess[str]:
        environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("GIT_")
        }
        environment["HOME"] = str(self.home)
        environment["DOTFILES_DIR"] = str(self.source.parent.parent)
        return subprocess.run(
            [
                str(self.just),
                "--justfile",
                str(REPOSITORY / "Justfile"),
                "_mise-global-fallback",
            ],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

    def assert_linked(self) -> None:
        for name in self.NAMES:
            with self.subTest(name=name):
                link = self.target / name
                self.assertTrue(link.is_symlink())
                self.assertEqual(link.readlink(), self.source / name)

    def test_links_all_three_into_the_configured_checkout(self) -> None:
        result = self.run_fallback()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_linked()

    def test_second_run_changes_nothing(self) -> None:
        self.assertEqual(self.run_fallback().returncode, 0)
        result = self.run_fallback()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assert_linked()

    def test_existing_config_is_left_alone(self) -> None:
        self.target.mkdir(parents=True)
        for label, make in (
            ("regular file", lambda path: path.write_text("x\n", encoding="utf-8")),
            ("dangling link", lambda path: path.symlink_to(self.home / "absent")),
        ):
            with self.subTest(label):
                config = self.target / "config.toml"
                make(config)
                result = self.run_fallback()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse((self.target / "mise.lock").exists())
                self.assertFalse((self.target / "mise.lock").is_symlink())
                config.unlink()

    def test_config_link_elsewhere_is_left_alone(self) -> None:
        other = self.home / "other" / "config.toml"
        other.parent.mkdir()
        other.write_text("[tools]\n", encoding="utf-8")
        self.target.mkdir(parents=True)
        (self.target / "config.toml").symlink_to(other)
        result = self.run_fallback()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        for name in ("mise.lock", ".mise"):
            with self.subTest(name=name):
                self.assertFalse((self.target / name).is_symlink())
                self.assertFalse((self.target / name).exists())

    def test_config_link_alone_gets_its_lock_and_sidecar(self) -> None:
        # A machine set up before the lock and sidecar were linked: with
        # locked = true, mise refuses every global tool until both exist.
        self.target.mkdir(parents=True)
        (self.target / "config.toml").symlink_to(self.source / "config.toml")
        result = self.run_fallback()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("linked mise.lock .mise in", result.stdout)
        self.assert_linked()

    def test_config_link_through_another_path_counts(self) -> None:
        # The link may spell the checkout through a symlinked folder, or a
        # second name for it, rather than the physical path setup compares.
        alias = self.source.parent.parent.parent / "alias"
        alias.symlink_to(self.source.parent.parent)
        self.target.mkdir(parents=True)
        config = self.target / "config.toml"
        config.symlink_to(alias / "config" / "mise" / "config.toml")
        result = self.run_fallback()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(config.readlink(), alias / "config" / "mise" / "config.toml")
        for name in ("mise.lock", ".mise"):
            with self.subTest(name=name):
                self.assertEqual((self.target / name).readlink(), self.source / name)

    def test_foreign_lock_behind_a_config_link_is_refused(self) -> None:
        self.target.mkdir(parents=True)
        (self.target / "config.toml").symlink_to(self.source / "config.toml")
        (self.target / "mise.lock").write_text("", encoding="utf-8")
        result = self.run_fallback()
        self.assertEqual(result.returncode, 1)
        self.assertIn("move it aside", result.stderr)
        self.assertFalse((self.target / "mise.lock").is_symlink())
        self.assertFalse((self.target / ".mise").is_symlink())

    def test_interrupted_run_completes(self) -> None:
        self.target.mkdir(parents=True)
        for name in ("mise.lock", ".mise"):
            (self.target / name).symlink_to(self.source / name)
        result = self.run_fallback()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_linked()

    def assert_no_new_links(self) -> None:
        for name in self.NAMES:
            with self.subTest(unlinked=name):
                self.assertFalse((self.target / name).is_symlink())

    def test_foreign_entry_without_config_is_refused_before_any_link(self) -> None:
        # The sidecar case matters most: it is checked after the lock, so a
        # loop that links as it goes would leave a lock link behind.
        for name, make in (
            ("mise.lock", lambda path: path.write_text("", encoding="utf-8")),
            (".mise", lambda path: path.mkdir()),
        ):
            with self.subTest(name):
                self.target.mkdir(parents=True)
                make(self.target / name)
                result = self.run_fallback()
                self.assertEqual(result.returncode, 1)
                self.assertIn("move it aside", result.stderr)
                self.assert_no_new_links()
                shutil.rmtree(self.target)

    def test_incomplete_checkout_is_refused_before_any_link(self) -> None:
        for name in self.NAMES:
            with self.subTest(name):
                moved = self.source.parent / f"moved-{name}"
                (self.source / name).rename(moved)
                result = self.run_fallback()
                self.assertEqual(result.returncode, 1)
                self.assertIn("check DOTFILES_DIR", result.stderr)
                self.assert_no_new_links()
                moved.rename(self.source / name)


def readme_script_tables() -> list[list[str]]:
    """Return the first-column names of each table in the README's scripts section."""

    lines = (REPOSITORY / "README.md").read_text(encoding="utf-8").splitlines()
    start = lines.index("## Scripts (`bin/`)")
    end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("## "))
    tables: list[list[str]] = []
    rows: list[str] = []
    for line in [*lines[start + 1 : end], ""]:
        if line.startswith("|"):
            rows.append(line)
            continue
        if rows:
            # Skip the header and separator rows.
            tables.append([row.split("|")[1].strip().strip("`") for row in rows[2:]])
            rows = []
    return tables


class ContainerGateTreeTests(unittest.TestCase):
    """Pin that the container-test gates decide from the staged tree, the tree
    the pre-commit hook is about to commit, and hand that tree to the test."""

    STUB = textwrap.dedent(
        """\
        #!/usr/bin/env bash
        set -euo pipefail
        case "$#:${1:-}" in
            2:--apt-packages)
                if grep '^broken' "$2" >/dev/null; then exit 3; fi
                grep '^apt ' "$2" || true
                ;;
            2:--rev)
                here=$(dirname "$0")
                git -C "$here/.." rev-parse --verify --quiet "$2^{tree}" >/dev/null
                marker=$(cat "$here/marker")
                printf '%s %s %s\\n' "$(basename "$0")" "$2" "$marker" >>"$GATE_LOG"
                ;;
            *) printf '%s unexpected %s\\n' "$(basename "$0")" "$*" >>"$GATE_LOG" ;;
        esac
        """
    )

    @classmethod
    def setUpClass(cls) -> None:
        just = Path(os.environ.get("JUST", ""))
        if not just.is_absolute() or not os.access(just, os.X_OK):
            raise RuntimeError(
                "JUST must name the running just executable; run `just test-setup-helpers`"
            )
        cls.just = just

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.repo = root / "repo"
        (self.repo / "tests").mkdir(parents=True)
        self.log = root / "gate.log"
        self.tmp = root / "tmp"
        self.tmp.mkdir()
        self.environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("GIT_")
        }
        self.environment.update(
            HOME=str(root),
            TMPDIR=str(self.tmp),
            GATE_LOG=str(self.log),
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
        )
        (self.repo / "zshenv").write_text("base\n", encoding="utf-8")
        (self.repo / "README.md").write_text("apt curl\n", encoding="utf-8")
        for name in ("run-mise-linux.sh", "run-zsh-linux.sh"):
            (self.repo / "tests" / name).write_text(self.STUB, encoding="utf-8")
        (self.repo / "tests" / "marker").write_text("base\n", encoding="utf-8")
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "base")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        toplevel = self.git("rev-parse", "--show-toplevel")
        self.assertEqual(Path(toplevel), self.repo)

    def git(self, *arguments: str) -> str:
        completed = subprocess.run(
            [
                "git",
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "-c",
                "commit.gpgsign=false",
                *arguments,
            ],
            cwd=self.repo,
            env=self.environment,
            capture_output=True,
            text=True,
            check=True,
        )
        return completed.stdout.strip()

    def stage_only(self, name: str, staged: str) -> None:
        """Stage new content for a file, then put its working copy back."""

        path = self.repo / name
        original = path.read_text(encoding="utf-8")
        path.write_text(staged, encoding="utf-8")
        self.git("add", name)
        path.write_text(original, encoding="utf-8")

    def run_gate(self, recipe: str) -> subprocess.CompletedProcess[str]:
        completed = subprocess.run(
            [
                str(self.just),
                "--justfile",
                str(REPOSITORY / "Justfile"),
                "--working-directory",
                str(self.repo),
                recipe,
            ],
            env=self.environment,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(list(self.tmp.iterdir()), [], "the gate left temporary files")
        return completed

    def runs(self) -> list[str]:
        if not self.log.exists():
            return []
        return self.log.read_text(encoding="utf-8").splitlines()

    def test_unchanged_tree_skips_both_tests(self) -> None:
        for recipe in ("test-mise-linux-if-changed", "test-zsh-linux-if-changed"):
            with self.subTest(recipe=recipe):
                completed = self.run_gate(recipe)
                self.assertEqual(completed.returncode, 0, completed.stderr)
                self.assertIn("skipped", completed.stdout)
        self.assertEqual(self.runs(), [])

    def test_staged_only_change_runs_both_tests_on_the_staged_tree(self) -> None:
        self.stage_only("zshenv", "staged\n")
        tree = self.git("write-tree")
        self.assertNotEqual(tree, self.git("rev-parse", "HEAD^{tree}"))
        for recipe in ("test-mise-linux-if-changed", "test-zsh-linux-if-changed"):
            with self.subTest(recipe=recipe):
                completed = self.run_gate(recipe)
                self.assertEqual(completed.returncode, 0, completed.stderr)
                self.assertIn("running because", completed.stdout)
        self.assertEqual(
            self.runs(),
            [f"run-mise-linux.sh {tree} base", f"run-zsh-linux.sh {tree} base"],
        )

    def test_unstaged_only_change_skips_both_tests(self) -> None:
        (self.repo / "zshenv").write_text("unstaged\n", encoding="utf-8")
        for recipe in ("test-mise-linux-if-changed", "test-zsh-linux-if-changed"):
            with self.subTest(recipe=recipe):
                completed = self.run_gate(recipe)
                self.assertEqual(completed.returncode, 0, completed.stderr)
                self.assertIn("skipped", completed.stdout)
        self.assertEqual(self.runs(), [])

    def test_staged_only_apt_change_runs_the_mise_test(self) -> None:
        self.stage_only("README.md", "apt curl wget\n")
        tree = self.git("write-tree")
        completed = self.run_gate("test-mise-linux-if-changed")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("README apt prerequisites changed", completed.stdout)
        self.assertEqual(self.runs(), [f"run-mise-linux.sh {tree} base"])

    def test_without_a_merge_base_both_tests_run_on_the_staged_tree(self) -> None:
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        self.stage_only("zshenv", "staged\n")
        tree = self.git("write-tree")
        for recipe in ("test-mise-linux-if-changed", "test-zsh-linux-if-changed"):
            with self.subTest(recipe=recipe):
                completed = self.run_gate(recipe)
                self.assertEqual(completed.returncode, 0, completed.stderr)
                self.assertIn("no merge base", completed.stdout)
        self.assertEqual(
            self.runs(),
            [f"run-mise-linux.sh {tree} base", f"run-zsh-linux.sh {tree} base"],
        )

    def test_staged_harness_reaches_the_test_not_the_working_copy(self) -> None:
        self.stage_only("zshenv", "staged\n")
        self.stage_only("tests/marker", "staged\n")
        tree = self.git("write-tree")
        for recipe in ("test-mise-linux-if-changed", "test-zsh-linux-if-changed"):
            with self.subTest(recipe=recipe):
                completed = self.run_gate(recipe)
                self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            self.runs(),
            [f"run-mise-linux.sh {tree} staged", f"run-zsh-linux.sh {tree} staged"],
        )

    def test_staged_harness_deletion_is_not_replaced_by_the_working_copy(self) -> None:
        self.stage_only("zshenv", "staged\n")
        self.git("rm", "-q", "--cached", "tests/marker")
        self.assertTrue((self.repo / "tests" / "marker").is_file())
        for recipe in ("test-mise-linux-if-changed", "test-zsh-linux-if-changed"):
            with self.subTest(recipe=recipe):
                completed = self.run_gate(recipe)
                self.assertNotEqual(completed.returncode, 0, completed.stdout)
        self.assertEqual(self.runs(), [])

    def test_apt_parser_failure_fails_the_mise_gate(self) -> None:
        self.stage_only("README.md", "broken\n")
        completed = self.run_gate("test-mise-linux-if-changed")
        self.assertNotEqual(completed.returncode, 0, completed.stdout)
        self.assertNotIn("skipped", completed.stdout)
        self.assertEqual(self.runs(), [])

    def test_unstaged_parser_edit_cannot_change_the_decision(self) -> None:
        self.stage_only("README.md", "apt curl wget\n")
        tree = self.git("write-tree")
        (self.repo / "tests" / "run-mise-linux.sh").write_text(
            "#!/usr/bin/env bash\nexit 0\n", encoding="utf-8"
        )
        completed = self.run_gate("test-mise-linux-if-changed")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("README apt prerequisites changed", completed.stdout)
        self.assertEqual(self.runs(), [f"run-mise-linux.sh {tree} base"])

    def test_unstaged_only_apt_change_skips_the_mise_test(self) -> None:
        (self.repo / "README.md").write_text("apt curl wget\n", encoding="utf-8")
        completed = self.run_gate("test-mise-linux-if-changed")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("skipped", completed.stdout)
        self.assertEqual(self.runs(), [])


class ReadmeScriptTablesTests(unittest.TestCase):
    """Pin the README script tables to the scripts chezmoi deploys and the rest of bin/."""

    @staticmethod
    def tracked(*paths: str) -> list[str]:
        completed = subprocess.run(
            ["git", "-C", str(REPOSITORY), "ls-files", "-z", "--", *paths],
            capture_output=True,
            check=True,
        )
        return [name for name in completed.stdout.decode().split("\0") if name]

    def test_tables_list_deployed_and_repository_scripts(self) -> None:
        deployed = sorted(
            "/".join(
                part.removeprefix("executable_")
                for part in Path(name).relative_to("home/private_dot_bin").parts
            )
            for name in self.tracked("home/private_dot_bin")
        )
        scripts = sorted(
            str(Path(name).relative_to("bin")) for name in self.tracked("bin")
        )
        # Guard against an empty listing passing by agreement with an empty table.
        self.assertIn("op-ssh-sign", deployed)
        self.assertIn("chezmoi-cutover", scripts)
        self.assertTrue(set(deployed) <= set(scripts), deployed)
        tables = readme_script_tables()
        self.assertEqual(len(tables), 2, tables)
        self.assertEqual(sorted(tables[0]), deployed)
        self.assertEqual(sorted(tables[1]), sorted(set(scripts) - set(deployed)))


class GitconfigLocalIncludeTests(unittest.TestCase):
    """Pin the optional per-machine git config the tracked one includes."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.local = self.home / ".gitconfig.local"

    def git_config(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("GIT_")
        }
        environment.update(
            HOME=str(self.home),
            GIT_CONFIG_GLOBAL=str(REPOSITORY / "gitconfig"),
            GIT_CONFIG_NOSYSTEM="1",
        )
        return subprocess.run(
            ["git", "config", "--global", "--includes", *arguments],
            cwd=self.home,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_a_missing_local_file_changes_nothing(self) -> None:
        self.assertFalse(self.local.exists())
        result = self.git_config("--get", "pull.rebase")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "true\n")

    def test_the_local_file_overrides_tracked_values(self) -> None:
        self.local.write_text("[pull]\n\trebase = false\n", encoding="utf-8")
        result = self.git_config("--get", "pull.rebase")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "false\n")

    def test_the_local_file_adds_aliases(self) -> None:
        self.local.write_text("[alias]\n\tlocal-probe = status\n", encoding="utf-8")
        result = self.git_config("--get", "alias.local-probe")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "status\n")


class RepositoryIgnoreTests(unittest.TestCase):
    """The repository's own .gitignore keeps Python bytecode out of commits."""

    def setUp(self) -> None:
        # Judge the tracked .gitignore alone: a throwaway repository holding a
        # copy of it, with no global, system, or info/exclude patterns that a
        # developer's machine could add. Hooks export GIT_DIR and
        # GIT_INDEX_FILE, so every inherited GIT_* setting is dropped first.
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.repo = Path(scratch.name)
        self.environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("GIT_")
        }
        self.environment["GIT_CONFIG_GLOBAL"] = os.devnull
        self.environment["GIT_CONFIG_NOSYSTEM"] = "1"
        subprocess.run(
            ["git", "init", "--quiet", "--template=", str(self.repo)],
            env=self.environment,
            check=True,
        )
        git_dir = subprocess.run(
            ["git", "rev-parse", "--absolute-git-dir"],
            cwd=self.repo,
            env=self.environment,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        self.assertEqual(Path(git_dir).resolve(), (self.repo / ".git").resolve())
        self.assertFalse((self.repo / ".git" / "info" / "exclude").exists())
        shutil.copyfile(REPOSITORY / ".gitignore", self.repo / ".gitignore")

    def ignored(self, path: str) -> bool:
        result = subprocess.run(
            [
                "git",
                "-c",
                f"core.excludesFile={os.devnull}",
                "check-ignore",
                "--no-index",
                "--quiet",
                path,
            ],
            cwd=self.repo,
            env=self.environment,
            check=False,
        )
        if result.returncode not in (0, 1):
            self.fail(f"git check-ignore failed for {path}: exit {result.returncode}")
        return result.returncode == 0

    def test_bytecode_caches_are_ignored_at_any_depth(self) -> None:
        for path in (
            "__pycache__/module.cpython-315.pyc",
            "tests/__pycache__/test_setup_helpers.cpython-315.pyc",
            "bin/nested/__pycache__/helper.cpython-315.pyc",
        ):
            with self.subTest(path=path):
                self.assertTrue(self.ignored(path))

    def test_python_sources_stay_tracked(self) -> None:
        for path in ("tests/test_setup_helpers.py", "tests/mise_python_pin.py"):
            with self.subTest(path=path):
                self.assertFalse(self.ignored(path))


if __name__ == "__main__":
    unittest.main()
