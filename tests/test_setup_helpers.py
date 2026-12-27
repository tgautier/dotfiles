from __future__ import annotations

import json
import os
import pty
import shlex
import shutil
import socket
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


# A private companion whose mise recipes log to FAKE_CALLS, so a test can order
# them against the public recipe's own calls, and fail on PRIVATE_MISE_STATUS.
PRIVATE_MISE_RECIPES = (
    "mise-install:\n"
    "    @printf 'private mise-install\\n' >> \"$FAKE_CALLS\"\n"
    '    @exit "${PRIVATE_MISE_STATUS:-0}"\n'
    "mise-update:\n"
    "    @printf 'private mise-update\\n' >> \"$FAKE_CALLS\"\n"
    '    @exit "${PRIVATE_MISE_STATUS:-0}"\n'
)


def own_mise_privately(
    environment: dict[str, str],
    home: Path,
    private: Path,
    recipes: str = PRIVATE_MISE_RECIPES,
) -> None:
    """Give the global mise config in home to a private companion at private,
    as its installer leaves it: config.toml links to its config/mise copy."""

    (private / "config" / "mise").mkdir(parents=True)
    (private / "config" / "mise" / "config.toml").write_text("", encoding="utf-8")
    (private / "justfile").write_text(recipes, encoding="utf-8")
    directory = home / ".config" / "mise"
    directory.mkdir(parents=True)
    (directory / "config.toml").symlink_to(private / "config" / "mise" / "config.toml")
    environment["DOTFILES_PRIVATE_DIR"] = str(private)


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
        # line the way Linux installs do, "block" also changes the block version,
        # whatever version is tracked.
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
                    text = text.replace("pre-push hook v", "pre-push hook v9")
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
        self.assertIn("pre-push hook v9", hook)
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


class MacAppTests(unittest.TestCase):
    """Pin how mac-app hands the Mac apps to the private companion."""

    # A companion whose app recipes log to FAKE_CALLS.
    PRIVATE_APP_RECIPES = (
        "mac-app-install:\n"
        "    @printf 'private mac-app-install\\n' >> \"$FAKE_CALLS\"\n"
        "mac-app-update:\n"
        "    @printf 'private mac-app-update\\n' >> \"$FAKE_CALLS\"\n"
        "mac-app-default-editor:\n"
        "    @printf 'private mac-app-default-editor\\n' >> \"$FAKE_CALLS\"\n"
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
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        fake_bin = root / "bin"
        fake_bin.mkdir()
        stub = fake_bin / "uname"
        stub.write_text('#!/bin/sh\nprintf "%s\\n" "$FAKE_UNAME"\n', encoding="utf-8")
        stub.chmod(0o755)
        self.private = root / "private"
        self.calls = root / "calls"
        self.calls.touch()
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
                "DOTFILES_PRIVATE_DIR": str(self.private),
            }
        )

    def write_private_justfile(self, recipes: str) -> None:
        self.private.mkdir()
        (self.private / "justfile").write_text(recipes, encoding="utf-8")

    def run_recipe(
        self, uname: str, action: str, environment: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                str(self.just),
                "--justfile",
                str(REPOSITORY / "Justfile"),
                "mac-app",
                action,
            ],
            env=dict(environment or self.environment, FAKE_UNAME=uname),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def calls_made(self) -> list[str]:
        return self.calls.read_text(encoding="utf-8").splitlines()

    def test_macos_runs_the_matching_private_recipe(self) -> None:
        self.write_private_justfile(self.PRIVATE_APP_RECIPES)

        for action in ("install", "update", "default-editor"):
            with self.subTest(action=action):
                self.calls.write_text("", encoding="utf-8")

                completed = self.run_recipe("Darwin", action)

                self.assertEqual(completed.returncode, 0, completed.stderr)
                self.assertEqual(self.calls_made(), [f"private mac-app-{action}"])

    def test_linux_skips_before_the_companion(self) -> None:
        # The private recipes exit 1 off macOS, so the wrapper must skip itself.
        self.write_private_justfile(self.PRIVATE_APP_RECIPES)

        completed = self.run_recipe("Linux", "update")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(self.calls_made(), [])

    def test_macos_without_the_companion_skips(self) -> None:
        for action, what in (
            ("install", "the Mac apps"),
            ("update", "the Mac apps"),
            ("default-editor", "the default editor associations"),
        ):
            with self.subTest(action=action):
                completed = self.run_recipe("Darwin", action)

                self.assertEqual(completed.returncode, 0, completed.stderr)
                self.assertIn(f"skipping {what}", completed.stdout)

    def test_companion_checkout_without_a_justfile_fails(self) -> None:
        self.private.mkdir()

        completed = self.run_recipe("Darwin", "install")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("has no justfile", completed.stderr)

    def test_dangling_companion_link_fails_with_or_without_a_slash(self) -> None:
        self.private.symlink_to(self.private.parent / "moved-away")
        for suffix in ("", "/"):
            with self.subTest(suffix=suffix):
                environment = dict(
                    self.environment, DOTFILES_PRIVATE_DIR=f"{self.private}{suffix}"
                )
                completed = self.run_recipe("Darwin", "install", environment)

                self.assertNotEqual(completed.returncode, 0, completed.stdout)
                self.assertNotIn("skipping", completed.stdout)

    def test_companion_without_the_recipe_fails(self) -> None:
        self.write_private_justfile("other:\n    @true\n")

        completed = self.run_recipe("Darwin", "update")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("has no mac-app-update recipe", completed.stderr)

    def test_unknown_action_fails_before_the_companion(self) -> None:
        self.write_private_justfile(self.PRIVATE_APP_RECIPES)

        completed = self.run_recipe("Darwin", "upgrade")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("must be install, update or default-editor", completed.stderr)
        self.assertEqual(self.calls_made(), [])

    def test_update_runs_the_mac_apps_before_only_the_native_tools(self) -> None:
        # The private update ends with the lagging-app report, which lists only
        # what every earlier step left behind; only `native update`, which
        # touches no Homebrew app, follows it, so a vendor outage that fails
        # the tool update cannot stop the Mac apps.
        listing = subprocess.run(
            [
                str(self.just),
                "--justfile",
                str(REPOSITORY / "Justfile"),
                "--show",
                "update",
            ],
            env=self.environment,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        ).stdout
        dependencies = listing.strip().splitlines()[-1].split(":", 1)[1].split()
        self.assertEqual(
            dependencies[-4:], ["(mac-app", '"update")', "(native", '"update")']
        )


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


class Mac1PasswordTests(unittest.TestCase):
    """Pin mac-1password: macOS only, Homebrew required, install only what is missing."""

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
        self.fake_bin = root / "bin"
        self.fake_bin.mkdir()
        self.calls = root / "calls"
        self.calls.touch()
        self.stubs = {
            "uname": 'printf "%s\\n" "$FAKE_UNAME"\n',
            # `brew list --cask NAME` succeeds only for a name in FAKE_INSTALLED.
            "brew": (
                'printf "brew %s\\n" "$*" >> "$FAKE_CALLS"\n'
                'if [ "$1" = list ]; then\n'
                '    case " $FAKE_INSTALLED " in *" $3 "*) exit 0 ;; esac\n'
                "    exit 1\n"
                "fi\n"
            ),
            "op": 'printf "op %s\\n" "$*" >> "$FAKE_CALLS"\n',
        }
        for name, body in self.stubs.items():
            self.write_stub(name, body)
        self.environment = {
            "HOME": str(root),
            # No inherited PATH: a real brew on the host must not satisfy the
            # missing-Homebrew case.
            "PATH": f"{self.fake_bin}{os.pathsep}/usr/bin{os.pathsep}/bin",
            "FAKE_CALLS": str(self.calls),
        }

    def write_stub(self, name: str, body: str) -> None:
        stub = self.fake_bin / name
        stub.write_text("#!/bin/sh\n" + body, encoding="utf-8")
        stub.chmod(0o755)

    def run_recipe(
        self, uname: str, installed: str = ""
    ) -> subprocess.CompletedProcess[str]:
        environment = dict(self.environment, FAKE_UNAME=uname, FAKE_INSTALLED=installed)
        return subprocess.run(
            [
                str(self.just),
                "--justfile",
                str(REPOSITORY / "Justfile"),
                "mac-1password",
            ],
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def calls_made(self) -> list[str]:
        return self.calls.read_text(encoding="utf-8").splitlines()

    def test_refuses_outside_macos_before_brew(self) -> None:
        completed = self.run_recipe("Linux")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("runs only on macOS", completed.stderr)
        self.assertEqual(self.calls_made(), [])

    def test_refuses_without_homebrew(self) -> None:
        (self.fake_bin / "brew").unlink()

        completed = self.run_recipe("Darwin")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn(
            "Homebrew is not installed; run bin/bootstrap-macos", completed.stderr
        )
        self.assertEqual(self.calls_made(), [])

    def test_installs_only_the_missing_casks_then_checks_op(self) -> None:
        completed = self.run_recipe("Darwin", installed="1password")

        self.assertEqual(
            self.calls_made(),
            [
                "brew list --cask 1password",
                "brew list --cask 1password-cli",
                "brew install --cask 1password-cli",
                "op --version",
            ],
        )
        # The final check reads the real signer path: a host without
        # 1Password.app gets the refusal naming it, a Mac with it passes.
        signer = Path("/Applications/1Password.app/Contents/MacOS/op-ssh-sign")
        if os.access(signer, os.X_OK):
            self.assertEqual(completed.returncode, 0, completed.stderr)
        else:
            self.assertNotEqual(completed.returncode, 0)
            self.assertIn(f"{signer} is missing after the install", completed.stderr)

    def test_installs_nothing_when_both_casks_are_present(self) -> None:
        self.run_recipe("Darwin", installed="1password 1password-cli")

        self.assertEqual(
            self.calls_made(),
            [
                "brew list --cask 1password",
                "brew list --cask 1password-cli",
                "op --version",
            ],
        )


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
        if len(cls.expected) < 5 or "build-essential" not in cls.expected:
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
            self.calls(),
            [
                "sudo apt-get update",
                "sudo DEBIAN_FRONTEND=noninteractive apt-get install -y pkg-one",
            ],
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

    def test_wsl_runs_the_recipe_too(self) -> None:
        self.write_private_justfile(self.PRIVATE_RECIPE)
        self.proc_version.write_text(
            "Linux version 6.6.0-microsoft-standard-WSL2\n", encoding="utf-8"
        )
        completed = self.run_linux_app()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(self.calls(), ["install []"])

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
            # writing pass; FAKE_INSTALL_STATUS fails the locked install;
            # `which python3` answers with FAKE_PYTHON. Each call also records
            # its working directory, the config mise was given, and the
            # MISE_LOCKED it saw.
            "mise": textwrap.dedent(
                """\
                printf 'mise %s\\n' "$*" >> "$FAKE_CALLS"
                printf '%s %s\\n' "$PWD" "${MISE_GLOBAL_CONFIG_FILE-unset}" >> "$FAKE_CONFIGS"
                printf '%s\\n' "${MISE_LOCKED-unset}" >> "$FAKE_LOCKED"
                case "$*" in
                    *--dry-run*) printf '%s\\n' "$FAKE_PENDING" ;;
                    "install --locked") exit "$FAKE_INSTALL_STATUS" ;;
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
        # update-mise reads the global config owner from HOME and DOTFILES_DIR:
        # keep both inside the fixture, never the real HOME.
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
                "FAKE_INSTALL_STATUS": "0",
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

    def test_update_mise_installs_locked_then_bumps_and_locks(self) -> None:
        completed = self.run_just("update-mise")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        # Exact calls, so an extra or missing exclude fails the test. The
        # locked install comes before the upgrade: a pin the lock already
        # holds must be installed from its entry, not by the unlocked upgrade,
        # which would rewrite that entry.
        self.assertEqual(
            self.calls_made(),
            [
                "mise self-update --yes",
                "mise install --locked",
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
            self.configs.read_text(encoding="utf-8").splitlines()[1:], [scoped] * 5
        )
        # The config locks installs to the lock, so outdated and upgrade must
        # lift locked mode or they report everything up to date. The install
        # before them and the lock refresh after them must not carry that
        # override.
        self.assertEqual(
            self.locked.read_text(encoding="utf-8").splitlines(),
            ["unset", "unset", "0", "0", "unset", "unset"],
        )
        # With no global config, the update says so and creates none.
        self.assertIn("no machine-wide mise tools were updated", completed.stderr)
        self.assertIn("just setup", completed.stderr)
        self.assertFalse((self.home / ".config" / "mise").exists())

    def test_update_mise_finds_mise_in_local_bin_off_path(self) -> None:
        self.environment["HOME"] = str(self.root)
        move_mise_off_path(self.environment, self.fake_bin, self.root)

        completed = self.run_just("update-mise")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        # The same six calls as on PATH, including mise-lock's two passes.
        self.assertEqual(len(self.calls_made()), 6, self.calls_made())
        self.assertEqual(self.calls_made()[-1], "mise lock --global --dry-run --json")

    def test_update_mise_stops_before_the_upgrade_when_the_locked_install_fails(
        self,
    ) -> None:
        self.environment["FAKE_INSTALL_STATUS"] = "7"

        completed = self.run_just("update-mise")

        # mise's own status reaches the caller, with the pointer to the recipe
        # that owns the lockfile, and nothing is bumped or locked.
        self.assertEqual(completed.returncode, 7, completed.stderr)
        self.assertIn("update-mise: the locked install failed", completed.stderr)
        self.assertIn("run 'just mise-lock'", completed.stderr)
        self.assertEqual(
            self.calls_made(), ["mise self-update --yes", "mise install --locked"]
        )

    def test_update_mise_without_mise_names_the_remedy(self) -> None:
        self.environment["HOME"] = str(self.root)
        move_mise_off_path(self.environment, self.fake_bin, None)

        completed = self.run_just("update-mise")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("run 'just setup' to install it", completed.stderr)
        self.assertEqual(self.calls_made(), [])

    def test_update_mise_hands_a_private_global_config_to_its_owner(self) -> None:
        private = self.root / "private"
        own_mise_privately(self.environment, self.home, private)

        completed = self.run_just("update-mise")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        # This checkout's pins move first, then the private recipe updates the
        # pins a new shell reads.
        self.assertEqual(
            self.calls_made(),
            [
                "mise self-update --yes",
                "mise install --locked",
                "mise outdated",
                "mise upgrade --bump --exclude github:kenn-io/roborev --exclude ruff --exclude ty",
                "mise lock --global",
                "mise lock --global --dry-run --json",
                "private mise-update",
            ],
        )
        # Nothing adds links into this checkout beside the private config link.
        directory = self.home / ".config" / "mise"
        self.assertEqual(sorted(p.name for p in directory.iterdir()), ["config.toml"])
        self.assertEqual(
            (directory / "config.toml").readlink(),
            private / "config" / "mise" / "config.toml",
        )

    def test_update_mise_fails_when_the_owner_lacks_mise_update(self) -> None:
        own_mise_privately(
            self.environment,
            self.home,
            self.root / "private",
            recipes="mise-install:\n    true\n",
        )

        completed = self.run_just("update-mise")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("has no mise-update recipe", completed.stderr)
        self.assertEqual(self.calls_made()[-1], "mise lock --global --dry-run --json")

    def test_update_mise_reports_a_failing_private_update(self) -> None:
        own_mise_privately(self.environment, self.home, self.root / "private")
        self.environment["PRIVATE_MISE_STATUS"] = "1"

        completed = self.run_just("update-mise")

        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(self.calls_made()[-1], "private mise-update")

    def test_update_mise_stops_on_a_dangling_global_config(self) -> None:
        directory = self.home / ".config" / "mise"
        directory.mkdir(parents=True)
        (directory / "config.toml").symlink_to(self.root / "gone" / "config.toml")

        completed = self.run_just("update-mise")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("is a dangling link", completed.stderr)
        self.assertEqual(self.calls_made(), [])

    def test_update_mise_stops_on_a_dangling_global_config_directory(self) -> None:
        # ~/.config/mise links to a moved checkout: config.toml under it is not
        # a link, so only the directory shows the dangling state.
        directory = self.home / ".config" / "mise"
        directory.parent.mkdir(parents=True)
        directory.symlink_to(self.root / "gone" / "config" / "mise")

        completed = self.run_just("update-mise")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn(f"{directory} is a dangling link", completed.stderr)
        self.assertEqual(self.calls_made(), [])

    def test_update_mise_refuses_a_global_config_linked_into_the_checkout(
        self,
    ) -> None:
        directory = self.home / ".config" / "mise"
        directory.mkdir(parents=True)
        source = self.checkout / "config" / "mise" / "config.toml"
        (directory / "config.toml").symlink_to(source)

        private = self.root / "companion"
        private.mkdir()
        self.environment["DOTFILES_PRIVATE_DIR"] = str(private)

        completed = self.run_just("update-mise")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("links into this checkout", completed.stderr)
        self.assertIn("run just link with the private companion", completed.stderr)
        self.assertEqual(self.calls_made(), [])
        self.assertEqual((directory / "config.toml").readlink(), source)

    def test_update_mise_updates_a_public_only_machine(self) -> None:
        directory = self.home / ".config" / "mise"
        directory.mkdir(parents=True)
        source = self.checkout / "config" / "mise" / "config.toml"
        (directory / "config.toml").symlink_to(source)
        self.environment["DOTFILES_PRIVATE_DIR"] = str(self.root / "absent")

        completed = self.run_just("update-mise")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("mise self-update --yes", self.calls_made())
        # The recipe runs from this repository, not the deployed fixture, so
        # the deployed pins did not move and the message must say so.
        self.assertIn("only this checkout's pins were updated", completed.stderr)
        self.assertIn(str(source), completed.stderr)
        self.assertEqual((directory / "config.toml").readlink(), source)

        self.environment["DOTFILES_DIR"] = str(REPOSITORY)
        (directory / "config.toml").unlink()
        (directory / "config.toml").symlink_to(
            REPOSITORY / "config" / "mise" / "config.toml"
        )
        completed = self.run_just("update-mise")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("uses the mise tools this checkout pins", completed.stdout)

    def test_deployed_pins_are_installed_when_another_checkout_runs_setup(self) -> None:
        completed = self.run_just("_mise-deployed-install")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(self.calls_made(), ["mise install --locked"])
        # The recipe names the deployed config by its physical directory, which
        # on macOS differs from the temporary directory's /var path.
        deployed = (self.checkout / "config" / "mise").resolve() / "config.toml"
        self.assertEqual(
            self.configs.read_text(encoding="utf-8").splitlines(), [f"/ {deployed}"]
        )

    def test_a_relative_public_checkout_reaches_mise_as_an_absolute_path(self) -> None:
        # just runs a recipe from the directory of its justfile.
        self.environment["DOTFILES_DIR"] = os.path.relpath(self.checkout, REPOSITORY)

        completed = self.run_just("_mise-deployed-install")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        deployed = self.checkout.resolve() / "config" / "mise" / "config.toml"
        self.assertEqual(
            self.configs.read_text(encoding="utf-8").splitlines(), [f"/ {deployed}"]
        )

    def test_deployed_pins_are_not_installed_twice(self) -> None:
        self.environment["DOTFILES_DIR"] = str(REPOSITORY)

        completed = self.run_just("_mise-deployed-install")

        self.assertEqual(completed.returncode, 0, completed.stderr)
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


class MiseGlobalOwnerTests(unittest.TestCase):
    """Pin who _mise-global-owner says owns ~/.config/mise/config.toml."""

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
        self.root = Path(temporary.name).resolve()
        self.home = self.root / "home"
        self.home.mkdir()
        # A checkout other than this repository, as DOTFILES_DIR selects it,
        # so the refusal must follow the configured checkout, not the Justfile.
        self.public = self.root / "public" / "config" / "mise"
        self.public.mkdir(parents=True)
        (self.public / "config.toml").write_text("[tools]\n", encoding="utf-8")
        self.assertNotEqual(self.public, REPOSITORY / "config" / "mise")
        self.target = self.home / ".config" / "mise"
        self.environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("GIT_")
        }
        self.environment["HOME"] = str(self.home)
        self.environment["DOTFILES_DIR"] = str(self.root / "public")
        self.environment["DOTFILES_PRIVATE_DIR"] = str(self.root / "absent-private")

    def owner(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                str(self.just),
                "--justfile",
                str(REPOSITORY / "Justfile"),
                "_mise-global-owner",
            ],
            env=self.environment,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    def link_config(self, source: Path) -> None:
        self.target.mkdir(parents=True)
        (self.target / "config.toml").symlink_to(source)

    def test_absent_config_has_no_owner(self) -> None:
        completed = self.owner()

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout, "none\n")
        self.assertFalse(self.target.exists())

    def test_a_config_someone_else_provides_has_no_owner(self) -> None:
        self.target.mkdir(parents=True)
        (self.target / "config.toml").write_text("[tools]\n", encoding="utf-8")

        completed = self.owner()

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout, "none\n")

    def test_a_link_into_the_private_copy_is_owned_privately(self) -> None:
        own_mise_privately(self.environment, self.home, self.root / "private")

        completed = self.owner()

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout, "private\n")

    def test_a_public_link_without_the_companion_is_owned_publicly(self) -> None:
        self.link_config(self.public / "config.toml")

        completed = self.owner()

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout, "public\n")

    def test_a_public_link_beside_the_companion_is_refused(self) -> None:
        (self.root / "absent-private").mkdir()
        self.link_config(self.public / "config.toml")

        completed = self.owner()

        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(completed.stdout, "")
        self.assertIn("links into this checkout", completed.stderr)
        self.assertIn("remove the links in ~/.config/mise", completed.stderr)

    def test_a_link_into_another_running_checkout_is_refused(self) -> None:
        # A linked worktree runs the recipe but is not the deployed checkout,
        # and its files go away with it.
        self.link_config(REPOSITORY / "config" / "mise" / "config.toml")

        completed = self.owner()

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("links into this checkout", completed.stderr)

    def test_a_directory_link_beside_the_companion_is_refused(self) -> None:
        (self.root / "absent-private").mkdir()
        # ~/.config/mise itself is the link, so config.toml is a regular file
        # in the linked directory: the check must not require a file link.
        self.target.parent.mkdir(parents=True)
        self.target.symlink_to(self.public)
        self.assertFalse((self.target / "config.toml").is_symlink())

        completed = self.owner()

        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(completed.stdout, "")
        self.assertIn("links into this checkout", completed.stderr)
        self.assertIn("remove the ~/.config/mise link", completed.stderr)
        self.assertNotIn("the links in ~/.config/mise", completed.stderr)

    def test_a_directory_link_into_the_private_copy_is_owned_privately(self) -> None:
        private = self.root / "private" / "config" / "mise"
        private.mkdir(parents=True)
        (private / "config.toml").write_text("[tools]\n", encoding="utf-8")
        self.environment["DOTFILES_PRIVATE_DIR"] = str(self.root / "private")
        self.target.parent.mkdir(parents=True)
        self.target.symlink_to(private)

        completed = self.owner()

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout, "private\n")

    def test_a_public_link_by_another_path_is_owned_publicly(self) -> None:
        # The same file through a directory symlink, as a ~/Workspace link to
        # ~/workspace spells it: the check compares files, not path strings.
        alias = self.root / "alias"
        alias.symlink_to(self.root / "public")
        self.link_config(alias / "config" / "mise" / "config.toml")

        completed = self.owner()

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout, "public\n")

    def test_a_dangling_link_is_refused(self) -> None:
        self.link_config(self.root / "gone" / "config.toml")

        completed = self.owner()

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("is a dangling link", completed.stderr)

    def test_a_dangling_directory_link_is_refused(self) -> None:
        for linked in (self.target, self.target.parent):
            with self.subTest(linked=linked.name):
                shutil.rmtree(self.home / ".config", ignore_errors=True)
                (self.home / ".config").unlink(missing_ok=True)
                linked.parent.mkdir(parents=True, exist_ok=True)
                linked.symlink_to(self.root / "gone" / linked.name)

                completed = self.owner()

                self.assertNotEqual(completed.returncode, 0)
                self.assertEqual(completed.stdout, "")
                self.assertIn(f"{linked} is a dangling link", completed.stderr)


class MiseGlobalLinkTests(unittest.TestCase):
    """Pin how setup gives a public-only machine the config a new shell reads."""

    NAMES = ("mise.lock", ".mise", "config.toml")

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
        self.root = Path(temporary.name).resolve()
        self.home = self.root / "home"
        self.home.mkdir()
        self.public = self.fill(self.root / "public" / "config" / "mise")
        self.private = self.root / "private"
        self.target = self.home / ".config" / "mise"
        self.environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("GIT_")
        }
        self.environment["HOME"] = str(self.home)
        self.environment["DOTFILES_DIR"] = str(self.root / "public")
        self.environment["DOTFILES_PRIVATE_DIR"] = str(self.private)

    @staticmethod
    def fill(directory: Path) -> Path:
        (directory / ".mise").mkdir(parents=True)
        for name in ("mise.lock", "config.toml"):
            (directory / name).write_text("", encoding="utf-8")
        return directory

    def run_recipe(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(self.just), "--justfile", str(REPOSITORY / "Justfile"), *arguments],
            env=self.environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    def link(self, action: str) -> subprocess.CompletedProcess[str]:
        return self.run_recipe("_mise-global-link", action)

    def test_install_links_every_entry_and_a_rerun_changes_nothing(self) -> None:
        completed = self.link("install")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            {name: str((self.target / name).readlink()) for name in self.NAMES},
            {name: str(self.public / name) for name in self.NAMES},
        )
        before = {name: (self.target / name).lstat().st_ino for name in self.NAMES}

        completed = self.link("install")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout, "")
        self.assertEqual(
            {name: (self.target / name).lstat().st_ino for name in self.NAMES}, before
        )
        self.assertEqual(self.run_recipe("_mise-global-owner").stdout, "public\n")

    def test_install_completes_an_interrupted_run(self) -> None:
        self.target.mkdir(parents=True)
        (self.target / "mise.lock").symlink_to(self.public / "mise.lock")

        completed = self.link("install")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue(
            (self.target / "config.toml").samefile(self.public / "config.toml")
        )

    def test_check_creates_nothing(self) -> None:
        completed = self.link("check")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertFalse((self.home / ".config").exists())

    def test_a_hand_made_config_is_refused_and_kept(self) -> None:
        # What `mise use -g` writes. With the companion, its installer would
        # refuse it later, with its output withheld.
        self.target.mkdir(parents=True)
        config = self.target / "config.toml"
        config.write_text('[tools]\njust = "1"\n', encoding="utf-8")
        for companion in (False, True):
            if companion:
                self.fill(self.private / "config" / "mise")
            for action in ("check", "install"):
                with self.subTest(companion=companion, action=action):
                    completed = self.link(action)

                    self.assertNotEqual(completed.returncode, 0)
                    self.assertIn(f"mv {config} {config}.bak\n", completed.stderr)
                    self.assertEqual(
                        config.read_text(encoding="utf-8"), '[tools]\njust = "1"\n'
                    )
                    self.assertEqual(list(self.target.iterdir()), [config])

    def test_the_remedy_never_names_a_taken_path(self) -> None:
        # mv would nest a second .mise inside the .mise.bak of the first try.
        entry = self.target / ".mise"
        entry.mkdir(parents=True)
        (self.target / ".mise.bak").mkdir()

        completed = self.link("check")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn(f"mv {entry} {entry}.bak.bak\n", completed.stderr)

    def test_a_link_to_an_unrelated_config_is_refused(self) -> None:
        other = self.root / "other.toml"
        other.write_text("", encoding="utf-8")
        self.target.mkdir(parents=True)
        (self.target / "config.toml").symlink_to(other)

        completed = self.link("check")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("Move it aside", completed.stderr)

    def test_dangling_links_are_refused(self) -> None:
        self.target.mkdir(parents=True)
        (self.target / "config.toml").symlink_to(self.root / "gone")
        self.assertNotEqual(self.link("check").returncode, 0)

        shutil.rmtree(self.target)
        self.target.symlink_to(self.root / "gone")
        completed = self.link("install")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("is a dangling link", completed.stderr)

    def test_the_companion_keeps_its_links_and_links_its_own(self) -> None:
        private = self.fill(self.private / "config" / "mise")

        completed = self.link("install")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertFalse(self.target.exists())

        # Its own links pass, and so do public ones its installer takes over.
        for source in (private, self.public):
            with self.subTest(source=source):
                self.link_all(source)
                self.assertEqual(self.link("check").returncode, 0)

        # It takes over a dangling link only when that names the public copy.
        self.link_all(self.root / "moved")
        completed = self.link("check")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("Move it aside", completed.stderr)

        shutil.rmtree(self.public)
        self.link_all(self.public)
        self.assertEqual(self.link("check").returncode, 0)

    def link_all(self, source: Path) -> None:
        shutil.rmtree(self.target, ignore_errors=True)
        self.target.mkdir(parents=True)
        for name in self.NAMES:
            (self.target / name).symlink_to(source / name)

    def test_links_from_before_the_public_checkout_moved_are_replaced(self) -> None:
        former = self.root / "former" / "public"
        self.link_all(former / "config" / "mise")
        self.assertEqual(self.link("check").returncode, 0)
        self.assertEqual(
            (self.target / "config.toml").readlink(),
            former / "config" / "mise" / "config.toml",
        )

        completed = self.link("install")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        for name in self.NAMES:
            self.assertEqual((self.target / name).readlink(), self.public / name)

    def interpose(self, command: str, script: str) -> None:
        """Run `script` in place of `command`, whose real path is in $real."""
        real = shutil.which(command, path=os.environ["PATH"])
        if real is None:
            self.fail(f"{command} is not on PATH")
        directory = self.root / "interposed"
        directory.mkdir(exist_ok=True)
        wrapper = directory / command
        wrapper.write_text(
            f"#!/bin/sh\nreal={shlex.quote(real)}\n{script}\n", encoding="utf-8"
        )
        wrapper.chmod(0o755)
        self.environment["PATH"] = f"{directory}:{self.environment['PATH']}"

    def test_a_config_that_replaces_a_moved_link_is_kept(self) -> None:
        self.target.mkdir(parents=True)
        for name in self.NAMES:
            (self.target / name).symlink_to(
                self.root / "former" / "public" / "config" / "mise" / name
            )
        self.interpose("mv", 'rm "$1"; echo keep >"$1"; exec "$real" "$@"')

        completed = self.link("install")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("changed while setup replaced it", completed.stderr)
        kept = list(self.target.glob(".moved-link.*/mise.lock"))
        self.assertEqual(
            [entry.read_text(encoding="utf-8") for entry in kept], ["keep\n"]
        )

    def test_a_config_that_appears_during_install_is_kept(self) -> None:
        self.interpose(
            "mkdir", '"$real" "$@"; echo keep >"$HOME/.config/mise/mise.lock"'
        )

        completed = self.link("install")

        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(
            (self.target / "mise.lock").read_text(encoding="utf-8"), "keep\n"
        )

    def test_a_link_that_appears_during_install_stays_in_place(self) -> None:
        for name in ("mise.lock", ".mise"):
            for stale in (False, True):
                with self.subTest(name=name, stale=stale):
                    self.link_all(self.root / "former" / "public" / "config" / "mise")
                    entry = self.target / name
                    if not stale:
                        entry.unlink()
                    repaired = self.public / name
                    # Setup runs mkdir between its scan and the first link.
                    self.interpose(
                        "mkdir",
                        f'"$real" "$@"; ln -sfn {shlex.quote(str(repaired))} '
                        f"{shlex.quote(str(entry))}",
                    )

                    self.assertNotEqual(self.link("install").returncode, 0)

                    self.assertEqual(entry.readlink(), repaired)
                    self.assertEqual(list(self.target.glob(".moved-link.*")), [])
                    self.assertEqual(list(repaired.parent.glob("*/.mise")), [])

    def test_a_link_text_ending_in_a_newline_is_refused(self) -> None:
        self.target.mkdir(parents=True)
        entry = self.target / "mise.lock"
        entry.symlink_to(f"{self.root}/former/public/config/mise/mise.lock\n")

        completed = self.link("install")

        self.assertNotEqual(completed.returncode, 0)
        self.assertTrue(entry.is_symlink())

        # The same for a link to the public copy that the companion takes over.
        self.fill(self.private / "config" / "mise")
        shutil.rmtree(self.public)
        for ending, accepted in (("", True), ("\n", False)):
            with self.subTest(ending=ending):
                entry.unlink()
                entry.symlink_to(f"{self.public}/mise.lock{ending}")
                self.assertEqual(self.link("check").returncode == 0, accepted)

    def test_a_dangling_parent_ending_in_a_newline_is_refused(self) -> None:
        # Losing the newline would skip the link and call the checkout gone.
        (self.root / "former\n").symlink_to("unmounted")
        self.link_all(self.root / "former\n" / "public" / "config" / "mise")

        completed = self.link("install")

        self.assertNotEqual(completed.returncode, 0)
        self.assertTrue((self.target / "config.toml").is_symlink())
        self.assertFalse((self.target / "config.toml").exists())

    def test_the_companion_replaces_its_own_moved_links(self) -> None:
        self.fill(self.private / "config" / "mise")
        former = self.root / "former"
        self.link_all(former / "private" / "config" / "mise")
        completed = self.link("check")
        self.assertEqual(completed.returncode, 0, completed.stderr)

        # Its installer refuses one the public checkout left.
        self.link_all(former / "public" / "config" / "mise")
        self.assertNotEqual(self.link("check").returncode, 0)

    def test_a_broken_link_that_no_move_explains_is_refused(self) -> None:
        former = self.root / "former" / "public"
        for source in (
            self.root / "former" / "other" / "config" / "mise",
            former / "nested" / "config" / "mise",
            self.root / "x" / ".." / "former" / "public" / "config" / "mise",
        ):
            with self.subTest(source=source):
                self.link_all(source)
                self.assertNotEqual(self.link("install").returncode, 0)
                self.assertTrue((self.target / "config.toml").is_symlink())
                self.assertFalse((self.target / "config.toml").exists())

        # A checkout still at the old path owns its links, even broken ones.
        former.mkdir(parents=True)
        self.link_all(former / "config" / "mise")
        self.assertNotEqual(self.link("install").returncode, 0)

        # Nor does a path that cannot be told apart from an unreadable one.
        former.rmdir()
        former.parent.rmdir()
        former.parent.write_text("", encoding="utf-8")
        self.assertNotEqual(self.link("install").returncode, 0)
        former.parent.unlink()
        former.parent.symlink_to(self.root / "unmounted")
        self.assertNotEqual(self.link("install").returncode, 0)

    def test_a_parent_that_is_not_a_directory_is_refused(self) -> None:
        plain = self.root / "plain"
        plain.write_text("", encoding="utf-8")
        for path in (self.home / ".config", self.target):
            for linked in (False, True):
                with self.subTest(path=path, linked=linked):
                    shutil.rmtree(self.home)
                    path.parent.mkdir(parents=True)
                    if linked:
                        path.symlink_to(plain)
                    else:
                        path.write_text("", encoding="utf-8")

                    completed = self.link("check")

                    self.assertNotEqual(completed.returncode, 0)
                    self.assertIn(f"mv {path} {path}.bak\n", completed.stderr)

    @unittest.skipIf(os.geteuid() == 0, "root ignores directory permissions")
    def test_a_closed_directory_is_refused_unless_nothing_is_missing(self) -> None:
        self.target.mkdir(parents=True)
        self.addCleanup(self.target.chmod, 0o755)
        # A hand-made config it cannot see must not read as missing.
        (self.target / "config.toml").write_text("", encoding="utf-8")
        self.target.chmod(0o600)
        completed = self.link("check")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn(f"cannot search {self.target}", completed.stderr)

        self.target.chmod(0o755)
        (self.target / "config.toml").unlink()
        self.target.chmod(0o555)
        completed = self.link("check")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn(f"cannot change links in {self.target}", completed.stderr)

        self.target.chmod(0o755)
        self.assertEqual(self.link("install").returncode, 0)
        self.target.chmod(0o555)
        self.assertEqual(self.link("install").returncode, 0)

    def test_a_symlinked_workspace_still_recognises_its_dangling_links(self) -> None:
        workspace = self.root / "workspace"
        workspace.symlink_to(self.root)
        self.environment["DOTFILES_DIR"] = str(workspace / "public")
        self.assertEqual(self.link("install").returncode, 0)
        self.assertEqual(
            (self.target / "config.toml").readlink(), self.public / "config.toml"
        )
        self.fill(self.private / "config" / "mise")
        for gone in (self.public, self.public.parents[1]):
            with self.subTest(gone=gone.name):
                shutil.rmtree(gone)
                completed = self.link("check")
                self.assertEqual(completed.returncode, 0, completed.stderr)

        # A dangling link to anywhere else is still not setup's own.
        (self.target / "config.toml").unlink()
        (self.target / "config.toml").symlink_to(workspace / "other" / "config.toml")
        completed = self.link("check")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("did not create", completed.stderr)

    def test_a_relative_public_checkout_still_recognises_its_dangling_links(
        self,
    ) -> None:
        # just runs a recipe from the directory of its justfile.
        relative = os.path.relpath(self.public.parents[1], REPOSITORY)
        self.environment["DOTFILES_DIR"] = relative
        self.assertEqual(self.link("install").returncode, 0)
        self.fill(self.private / "config" / "mise")
        for gone in (self.public, self.public.parents[1]):
            with self.subTest(gone=gone.name):
                shutil.rmtree(gone)
                completed = self.link("check")
                self.assertEqual(completed.returncode, 0, completed.stderr)

        # The same words in a link are relative to the link, so they name
        # something else.
        for name in self.NAMES:
            (self.target / name).unlink()
            (self.target / name).symlink_to(f"{relative}/config/mise/{name}")
        completed = self.link("check")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("did not create", completed.stderr)

    @unittest.skipIf(os.geteuid() == 0, "root ignores directory permissions")
    def test_a_read_only_directory_is_refused_when_the_companion_takes_over(
        self,
    ) -> None:
        private = self.fill(self.private / "config" / "mise")
        self.addCleanup(self.target.chmod, 0o755)
        for source, accepted in ((self.public, False), (private, True)):
            with self.subTest(source=source):
                if self.target.exists():
                    self.target.chmod(0o755)
                self.link_all(source)
                self.target.chmod(0o555)

                completed = self.link("check")

                self.assertEqual(completed.returncode == 0, accepted, completed.stderr)
                if not accepted:
                    self.assertIn(
                        f"cannot change links in {self.target}", completed.stderr
                    )

    def test_an_incomplete_public_checkout_is_refused_before_linking(self) -> None:
        for name in self.NAMES:
            source = self.public / name
            moved = self.root / "moved-source"
            source.rename(moved)
            for action in ("check", "install"):
                with self.subTest(name=name, action=action):
                    completed = self.link(action)

                    self.assertNotEqual(completed.returncode, 0)
                    self.assertIn(f"{source} is missing", completed.stderr)
                    self.assertFalse(self.target.exists())
            moved.rename(source)

        # The companion links its own copy, so the public one does not matter.
        self.fill(self.private / "config" / "mise")
        (self.public / "mise.lock").unlink()
        self.assertEqual(self.link("check").returncode, 0)

    def test_a_linked_parent_is_refused_only_beside_the_companion(self) -> None:
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        self.target.parent.mkdir()
        self.target.symlink_to(elsewhere)
        self.assertEqual(self.link("check").returncode, 0)

        self.fill(self.private / "config" / "mise")
        completed = self.link("check")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("replace it with a real directory", completed.stderr)

    def test_setup_checks_first_and_links_before_reading_the_owner(self) -> None:
        body = subprocess.run(
            [
                str(self.just),
                "--justfile",
                str(REPOSITORY / "Justfile"),
                "--dry-run",
                "setup",
            ],
            env=self.environment,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        ).stderr
        steps = [
            body.index("_mise-global-link check"),
            body.index("mac-app install"),
            body.index("\njust link\n"),
            body.index("\njust _mise-global-link install\n"),
            body.index("mise_owner=$(just _mise-global-owner)"),
        ]
        self.assertEqual(steps, sorted(steps))


class NewShellCheckTests(unittest.TestCase):
    """A bootstrap may only report success when a new shell can run just."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve() / "home"
        shims = self.home / "shims"
        shims.mkdir(parents=True)
        self.shim = shims / "just"
        # A login shell reads the system zprofile between these two files. On
        # macOS it puts the system directories and those /etc/paths.d names
        # ahead of what .zshenv set, so a just installed in one of them would
        # answer in place of the shim.
        for name in (".zshenv", ".zprofile"):
            (self.home / name).write_text(
                "path=(${HOME}/shims /usr/bin /bin)\n", encoding="utf-8"
            )

    def check(self, shim: str) -> subprocess.CompletedProcess[str]:
        self.shim.write_text(shim, encoding="utf-8")
        self.shim.chmod(0o755)
        return subprocess.run(
            [
                os.environ["JUST"],
                "--justfile",
                str(REPOSITORY / "Justfile"),
                "_new-shell-check",
            ],
            env=dict(os.environ, HOME=str(self.home)),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    def test_a_shell_that_runs_just_passes(self) -> None:
        completed = self.check("#!/bin/sh\nexit 0\n")

        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_a_shim_without_a_version_fails_though_the_caller_has_just(self) -> None:
        completed = self.check("#!/bin/sh\necho 'No version is set' >&2\nexit 1\n")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("a new shell cannot run just", completed.stderr)
        self.assertIn("No version is set", completed.stderr)


class CompanionSetupTests(unittest.TestCase):
    """Pin when the bootstraps hand over to the companion's own setup."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.private = Path(temporary.name).resolve() / "private"

    def run_recipe(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                os.environ["JUST"],
                "--justfile",
                str(REPOSITORY / "Justfile"),
                "_companion-setup",
            ],
            env=dict(os.environ, DOTFILES_PRIVATE_DIR=str(self.private)),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    def write_justfile(self, text: str) -> None:
        self.private.mkdir(exist_ok=True)
        (self.private / "justfile").write_text(text, encoding="utf-8")

    def test_without_the_companion_it_skips(self) -> None:
        completed = self.run_recipe()

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("nothing to prepare", completed.stdout)

    def test_it_runs_the_companion_setup_and_keeps_its_status(self) -> None:
        self.write_justfile("setup:\n    @echo prepared\n    @exit 3\n")

        completed = self.run_recipe()

        self.assertEqual(completed.returncode, 3, completed.stderr)
        self.assertIn("prepared", completed.stdout)

    def test_a_companion_without_a_justfile_or_the_recipe_fails(self) -> None:
        self.private.mkdir()
        self.assertIn("has no justfile", self.run_recipe().stderr)

        self.write_justfile("other:\n    @true\n")
        completed = self.run_recipe()
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("has no setup recipe", completed.stderr)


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


class NativeTests(unittest.TestCase):
    """Pin how native hands the self-updating tools to the private companion."""

    # A companion whose native recipes log to FAKE_CALLS.
    PRIVATE_NATIVE_RECIPES = (
        "native-install:\n"
        "    @printf 'private native-install\\n' >> \"$FAKE_CALLS\"\n"
        "native-update:\n"
        "    @printf 'private native-update\\n' >> \"$FAKE_CALLS\"\n"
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
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.private = root / "private"
        self.calls = root / "calls"
        self.calls.touch()
        self.environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("GIT_") and key not in {"BASH_ENV", "ENV"}
        }
        self.environment.update(
            {
                "HOME": str(root),
                "FAKE_CALLS": str(self.calls),
                "DOTFILES_PRIVATE_DIR": str(self.private),
            }
        )

    def write_private_justfile(self, recipes: str) -> None:
        self.private.mkdir()
        (self.private / "justfile").write_text(recipes, encoding="utf-8")

    def run_recipe(
        self, action: str, environment: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                str(self.just),
                "--justfile",
                str(REPOSITORY / "Justfile"),
                "native",
                action,
            ],
            env=environment or self.environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def calls_made(self) -> list[str]:
        return self.calls.read_text(encoding="utf-8").splitlines()

    def test_each_action_runs_the_matching_private_recipe(self) -> None:
        self.write_private_justfile(self.PRIVATE_NATIVE_RECIPES)

        for action in ("install", "update"):
            with self.subTest(action=action):
                self.calls.write_text("", encoding="utf-8")

                completed = self.run_recipe(action)

                self.assertEqual(completed.returncode, 0, completed.stderr)
                self.assertEqual(self.calls_made(), [f"private native-{action}"])

    def test_without_the_companion_skips(self) -> None:
        completed = self.run_recipe("install")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("skipping the self-updating tools", completed.stdout)

    def test_companion_checkout_without_a_justfile_fails(self) -> None:
        self.private.mkdir()

        completed = self.run_recipe("update")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("has no justfile", completed.stderr)

    def test_dangling_companion_link_fails_with_or_without_a_slash(self) -> None:
        self.private.symlink_to(self.private.parent / "moved-away")
        for suffix in ("", "/"):
            with self.subTest(suffix=suffix):
                environment = dict(
                    self.environment, DOTFILES_PRIVATE_DIR=f"{self.private}{suffix}"
                )
                completed = self.run_recipe("install", environment)

                self.assertNotEqual(completed.returncode, 0, completed.stdout)
                self.assertNotIn("skipping", completed.stdout)

    def test_companion_without_the_recipe_fails(self) -> None:
        self.write_private_justfile("other:\n    @true\n")

        completed = self.run_recipe("update")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("has no native-update recipe", completed.stderr)

    def test_failing_private_recipe_fails_the_hand_off(self) -> None:
        self.write_private_justfile("native-update:\n    @exit 3\n")

        completed = self.run_recipe("update")

        self.assertEqual(completed.returncode, 3, completed.stderr)

    def test_unknown_action_fails_before_the_companion(self) -> None:
        self.write_private_justfile(self.PRIVATE_NATIVE_RECIPES)

        completed = self.run_recipe("upgrade")

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("must be install or update", completed.stderr)
        self.assertEqual(self.calls_made(), [])


class BootstrapUbuntuTests(unittest.TestCase):
    """Run bin/bootstrap-ubuntu on both platforms with every outside command stubbed."""

    NATIVE = "Linux version 7.0.0-generic\n"
    WSL = "Linux version 6.6.0-microsoft-standard-WSL2\n"
    ORIGIN = "https://github.com/example/dotfiles.git"
    REMOTE = "git@example.invalid:example/companion.git"

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.home = root / "home"
        self.private = root / "private"
        self.log = root / "calls.log"
        self.proc_version = root / "proc-version"
        self.windows_ssh = root / "windows-ssh"
        fake_bin = root / "bin"
        mise_bin = self.home / ".local/bin"
        for directory in (fake_bin, mise_bin, self.windows_ssh):
            directory.mkdir(parents=True)
        real_grep = shutil.which("grep")
        if real_grep is None:
            raise RuntimeError("grep not found on PATH")

        logged = '#!/bin/sh\nprintf "%s %s\\n" "${0##*/}" "$*" >> "$CALL_LOG"\n'
        stubs = {
            fake_bin / "uname": '#!/bin/sh\nprintf "%s\\n" "$FAKE_UNAME"\n',
            fake_bin / "grep": (
                "#!/usr/bin/env bash\n"
                "args=()\n"
                'for arg in "$@"; do\n'
                "    [[ $arg == /proc/version ]] && arg=$FAKE_PROC_VERSION\n"
                '    args+=("$arg")\n'
                "done\n"
                'exec "$REAL_GREP" "${args[@]}"\n'
            ),
            fake_bin / "sudo": logged,
            fake_bin / "apt-get": logged,
            fake_bin / "just": (
                '#!/bin/sh\nprintf "just %s\\n" "$3" >> "$CALL_LOG"\n'
                '[ "$3" != "${FAKE_FAILING_RECIPE:-}" ]\n'
            ),
            # Only `clone` reaches the network, so record what would carry it.
            fake_bin / "git": (
                "#!/bin/sh\n"
                'case "$*" in\n'
                '    *"remote get-url origin") printf "%s\\n" "$FAKE_ORIGIN" ;;\n'
                '    clone*) mkdir -p "$3"\n'
                '        printf "git clone %s via %s\\n" "$2" \\\n'
                '            "${GIT_SSH_COMMAND:-agent $SSH_AUTH_SOCK}" >> "$CALL_LOG" ;;\n'
                '    *) printf "git %s\\n" "$*" >> "$CALL_LOG" ;;\n'
                "esac\n"
            ),
            # Signed out until `gh auth login`, the only call that succeeds.
            fake_bin / "gh": logged + '[ "$2" = login ]\n',
            fake_bin / "curl": (
                '#!/bin/sh\nprintf \'{"ssh_keys": ["ssh-ed25519 FIXTURE"]}\\n\'\n'
            ),
            fake_bin / "ssh-keygen": "#!/bin/sh\nexit 1\n",
            fake_bin / "locale": '#!/bin/sh\nprintf "%s\\n" $FAKE_LOCALES\n',
            fake_bin / "id": '#!/bin/sh\nprintf "fixture-user\\n"\n',
            fake_bin / "zsh": "#!/bin/sh\nexit 0\n",
            fake_bin / "getent": (
                '#!/bin/sh\nprintf "fixture-user:x:1000:1000::/home:/bin/sh\\n"\n'
            ),
            mise_bin / "mise": logged + '[ "$1" != env ] || printf ":\\n"\n',
            self.windows_ssh / "ssh.exe": logged,
            self.windows_ssh / "ssh-add.exe": '#!/bin/sh\nexit "$FAKE_AGENT_STATUS"\n',
        }
        for path, body in stubs.items():
            path.write_text(body, encoding="utf-8")
            path.chmod(0o755)
        agent = self.home / ".1password/agent.sock"
        agent.parent.mkdir()
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(str(agent))
        self.agent = agent
        self.environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("GIT_", "SSH_")) and key not in {"BASH_ENV", "ENV"}
        }
        self.environment.update(
            {
                "HOME": str(self.home),
                "PATH": f"{fake_bin}{os.pathsep}{self.environment['PATH']}",
                "DOTFILES_PRIVATE_DIR": str(self.private),
                "BOOTSTRAP_WINDOWS_SSH_DIR": str(self.windows_ssh),
                "REAL_GREP": real_grep,
                "CALL_LOG": str(self.log),
                "FAKE_PROC_VERSION": str(self.proc_version),
                "FAKE_UNAME": "Linux",
                "FAKE_ORIGIN": self.ORIGIN,
                "FAKE_LOCALES": "C.utf8 en_US.utf8",
                "FAKE_AGENT_STATUS": "0",
            }
        )

    def bootstrap(
        self, kernel: str, *arguments: str, **environment: str
    ) -> subprocess.CompletedProcess[str]:
        self.proc_version.write_text(kernel, encoding="utf-8")
        # The script refuses to run without a terminal on stdin.
        controller, terminal = pty.openpty()
        try:
            return subprocess.run(
                ["bash", str(REPOSITORY / "bin/bootstrap-ubuntu"), *arguments],
                env=dict(self.environment, **environment),
                stdin=terminal,
                capture_output=True,
                text=True,
                timeout=60,
            )
        finally:
            os.close(controller)
            os.close(terminal)

    def calls(self, prefix: str = "") -> list[str]:
        if not self.log.exists():
            return []
        lines = self.log.read_text(encoding="utf-8").splitlines()
        return [line for line in lines if line.startswith(prefix)]

    def recipes(self) -> list[str]:
        # linux-1password runs only where /opt/1Password is absent, which
        # depends on the machine running this test.
        return [
            call.removeprefix("just ")
            for call in self.calls("just ")
            if call != "just linux-1password"
        ]

    def assert_shared_steps(self) -> None:
        calls = self.calls()
        self.assertIn("sudo apt-get update", calls)
        self.assertTrue(self.calls("sudo apt-get install -y coreutils zsh "), calls)
        self.assertIn("mise install --locked", calls)
        self.assertTrue(self.calls("gh auth login "), calls)
        self.assertTrue(self.calls("sudo chsh -s "), calls)
        self.assertTrue(
            [
                call
                for call in self.calls("git ")
                if call.endswith("set-url origin git@github.com:example/dotfiles.git")
            ],
            calls,
        )

    def test_native_runs_the_whole_system_layer(self) -> None:
        completed = self.bootstrap(self.NATIVE)

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assert_shared_steps()
        self.assertEqual(
            self.recipes(),
            [
                "linux-apt",
                "setup",
                "_companion-setup",
                "linux-system",
                "_new-shell-check",
            ],
        )
        self.assertNotIn("Windows browser", completed.stdout)
        self.assertNotIn("sudo apt-get upgrade -y", self.calls())
        self.assertEqual(
            (self.home / ".ssh/known_hosts").read_text(encoding="utf-8"),
            "github.com ssh-ed25519 FIXTURE\n"
            "[ssh.github.com]:443 ssh-ed25519 FIXTURE\n",
        )
        self.assertEqual(self.calls("sudo locale-gen"), [])

    def test_native_clones_the_companion_through_the_linux_agent(self) -> None:
        completed = self.bootstrap(self.NATIVE, self.REMOTE)

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            self.calls("git clone"),
            [f"git clone {self.REMOTE} via agent {self.agent}"],
        )
        self.assertEqual(self.private.stat().st_mode & 0o777, 0o700)

    def test_wsl_without_the_companion_skips_the_native_only_steps(self) -> None:
        completed = self.bootstrap(self.WSL)

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assert_shared_steps()
        self.assertEqual(
            self.recipes(),
            [
                "wsl-github-ssh",
                "linux-apt",
                "setup",
                "_companion-setup",
                "linux-git",
                "_new-shell-check",
            ],
        )
        self.assertEqual(
            self.calls("sudo apt-get")[:2],
            ["sudo apt-get update", "sudo apt-get upgrade -y"],
        )
        self.assertNotIn("just linux-1password", self.calls())
        self.assertFalse((self.home / ".ssh").exists())
        self.assertIn(
            "Open https://github.com/login/device in your Windows browser",
            completed.stdout,
        )

    def test_wsl_clones_the_companion_through_the_windows_client(self) -> None:
        completed = self.bootstrap(self.WSL, self.REMOTE)

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            [c for c in self.calls() if c.startswith(("just ", "git clone"))],
            [
                "just wsl-github-ssh",
                f"git clone {self.REMOTE} via {self.windows_ssh / 'ssh.exe'}",
                "just linux-apt",
                "just setup",
                "just _companion-setup",
                "just linux-git",
                "just winget-import",
                "just linux-app",
                "just _new-shell-check",
            ],
        )

    def test_done_is_not_reported_when_a_new_shell_has_no_just(self) -> None:
        completed = self.bootstrap(self.WSL, FAKE_FAILING_RECIPE="_new-shell-check")

        self.assertNotEqual(completed.returncode, 0)
        self.assertNotIn("Done.", completed.stdout)

    def test_wsl_generates_the_locale_only_when_it_is_missing(self) -> None:
        completed = self.bootstrap(self.WSL)

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(self.calls("sudo locale-gen"), [])
        # The locale can exist without being the default.
        self.assertIn("sudo update-locale LANG=en_US.UTF-8", self.calls())

        self.log.unlink()
        completed = self.bootstrap(self.WSL, FAKE_LOCALES="C.utf8 POSIX")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("sudo apt-get install -y locales openssh-client", self.calls())
        self.assertIn("sudo locale-gen en_US.UTF-8", self.calls())
        self.assertIn("sudo update-locale LANG=en_US.UTF-8", self.calls())

    def test_wsl_stops_before_any_change_when_windows_is_not_ready(self) -> None:
        completed = self.bootstrap(self.WSL, FAKE_AGENT_STATUS="2")
        self.assertEqual(completed.returncode, 1)
        self.assertIn("in 1Password for Windows", completed.stderr)
        self.assertEqual(self.calls(), [])

        (self.windows_ssh / "ssh.exe").unlink()
        completed = self.bootstrap(self.WSL)
        self.assertEqual(completed.returncode, 1)
        self.assertIn("Windows OpenSSH Client", completed.stderr)
        self.assertEqual(self.calls(), [])

    def test_other_systems_are_refused_before_any_change(self) -> None:
        completed = self.bootstrap(self.NATIVE, FAKE_UNAME="Darwin")

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(self.calls(), [])


class RepairLinksTests(unittest.TestCase):
    """bin/repair-links must reach the recipes when no `just` resolves."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.checkout = self.root / "checkout"
        (self.checkout / "bin").mkdir(parents=True)
        shutil.copy(REPOSITORY / "bin/repair-links", self.checkout / "bin")
        self.log = self.root / "log"
        self.pinned = self.root / "pinned"
        self.write(
            self.pinned / "just",
            f'printf "%s\\n" "$*" >>"{self.log}"\n[ "$3" != "${{FAIL:-}}" ]',
        )
        # A shim without a version, first on PATH, as after a move.
        self.shims = self.root / "shims"
        self.write(self.shims / "just", "echo 'No version is set' >&2; exit 1")
        self.home = self.root / "home"
        self.mise = self.home / ".local/bin/mise"
        self.write(
            self.mise,
            f"""[ "$PWD" = / ] || exit 9
[ "$MISE_GLOBAL_CONFIG_FILE" = "{self.checkout}/config/mise/config.toml" ] || exit 9
case "$1" in
which) [ -z "${{UNINSTALLED:-}}" ] && echo "{self.pinned}/just" ;;
env) echo 'export PATH="{self.pinned}:'"$PATH"'"' ;;
*) exit 9 ;;
esac""",
        )

    @staticmethod
    def write(path: Path, body: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        path.chmod(0o755)

    def repair(self, **extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(self.checkout / "bin/repair-links")],
            cwd=self.root,
            env={
                "HOME": str(self.home),
                "PATH": f"{self.shims}:/usr/bin:/bin",
                **extra,
            },
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    def calls(self) -> list[str]:
        if not self.log.exists():
            return []
        prefix = f"--justfile {self.checkout}/Justfile "
        return [
            line.removeprefix(prefix)
            for line in self.log.read_text(encoding="utf-8").splitlines()
        ]

    def test_it_links_then_proves_a_new_shell_works(self) -> None:
        completed = self.repair()

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            self.calls(), ["link", "_mise-global-link install", "_new-shell-check"]
        )

    def test_a_failed_step_stops_the_repair(self) -> None:
        completed = self.repair(FAIL="link")

        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(self.calls(), ["link"])
        self.assertNotIn("links restored", completed.stdout)

    def test_a_missing_mise_or_just_names_the_bootstrap(self) -> None:
        completed = self.repair(UNINSTALLED="1")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("run bin/bootstrap-macos", completed.stderr)

        self.mise.unlink()
        completed = self.repair()
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("mise not found", completed.stderr)
        self.assertEqual(self.calls(), [])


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
