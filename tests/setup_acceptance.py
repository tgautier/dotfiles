#!/usr/bin/env python3
"""Exercise the real setup/link path in a fresh checkout and isolated HOME."""

from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import json
import os
import platform
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import textwrap
from collections.abc import Generator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import mise_python_pin
from python_launcher import PYTHON_SHEBANG

COMMAND_TIMEOUT_SECONDS = 600


class AcceptanceError(RuntimeError):
    """The fresh-checkout setup contract did not hold."""


@dataclass(frozen=True)
class TargetState:
    """Mutation-sensitive state for one managed HOME target."""

    kind: str
    mode: int
    inode: int
    modified_ns: int
    value: str


def run(
    arguments: Sequence[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    label: str,
    expose_output: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Run one bounded command and withhold output on failure.

    Without an explicit environment the command inherits this process's, minus
    every GIT_* variable: a Git hook exports GIT_DIR and GIT_INDEX_FILE, which
    would point a fixture's git commands at the caller's repository.
    """

    if env is None:
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("GIT_")
        }
    try:
        completed = subprocess.run(
            arguments,
            cwd=cwd,
            env=env,
            check=False,
            capture_output=True,
            text=True,
            timeout=COMMAND_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AcceptanceError(f"{label} could not complete: {exc}") from exc
    if completed.returncode != 0:
        detail = ""
        if expose_output:
            output = (completed.stdout + completed.stderr).strip()
            if output:
                detail = f"\n{output[-16_384:]}"
        raise AcceptanceError(
            f"{label} failed with status {completed.returncode}"
            + (detail if detail else "; output withheld")
        )
    return completed


def require_clean_repository(root: Path, *, label: str) -> None:
    """Require a real, clean Git checkout at a committed tip."""

    root = root.resolve(strict=True)
    if not root.is_dir() or root == Path(root.anchor):
        raise AcceptanceError(f"{label} source must be a non-root directory")
    inside = run(
        ["git", "rev-parse", "--is-inside-work-tree"],
        cwd=root,
        label=f"inspect {label} source",
    ).stdout.strip()
    if inside != "true":
        raise AcceptanceError(f"{label} source is not a Git worktree")
    status = run(
        ["git", "status", "--porcelain=v1"],
        cwd=root,
        label=f"inspect {label} source status",
    ).stdout
    if status:
        raise AcceptanceError(f"{label} source must be clean")


def fresh_checkout(source: Path, destination: Path, *, label: str) -> None:
    """Materialize tracked HEAD state and initialize an independent checkout."""

    archive = destination.parent / f"{destination.name}.tar"
    destination.mkdir(mode=0o700)
    run(
        ["git", "archive", "--format=tar", f"--output={archive}", "HEAD"],
        cwd=source,
        label=f"archive {label} source",
    )
    try:
        with tarfile.open(archive, mode="r:") as handle:
            destination_root = destination.resolve(strict=True)
            for member in handle.getmembers():
                candidate = (destination / member.name).resolve(strict=False)
                if (
                    candidate != destination_root
                    and destination_root not in candidate.parents
                ):
                    raise AcceptanceError(f"{label} archive contains an unsafe path")
            handle.extractall(destination, filter="data")
    except (OSError, tarfile.TarError) as exc:
        raise AcceptanceError(f"cannot extract {label} source: {exc}") from exc
    finally:
        archive.unlink(missing_ok=True)

    for arguments in (
        ["git", "init", "--quiet"],
        ["git", "config", "user.name", "Fresh Setup Acceptance"],
        ["git", "config", "user.email", "acceptance@example.invalid"],
        ["git", "add", "--all"],
        ["git", "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "fixture"],
    ):
        run(arguments, cwd=destination, label=f"initialize {label} checkout")


# External tools setup may reach on every machine. The companion's
# self-updating native tools come from its acceptance-native-tools list.
BASE_FAKE_TOOLS = ("brew", "curl", "duti", "mise", "roborev")
# A native tool's stub would shadow these: the dispatcher itself and the
# commands setup and this harness run for real that may live outside the
# system directories below.
RESERVED_TOOL_NAMES = (
    *BASE_FAKE_TOOLS,
    "acceptance-tool",
    "bash",
    "chezmoi",
    "env",
    "git",
    "just",
    "python3",
    "sh",
    "zsh",
)


# Native tools install under ~/.local/bin, never here, so a name found here
# is a system command setup may run, such as uname or mktemp.
SYSTEM_COMMAND_DIRS = ("/bin", "/usr/bin", "/sbin", "/usr/sbin")


def is_reserved_tool_name(name: str) -> bool:
    """Tell whether a native stub named this would shadow a real command."""

    return name in RESERVED_TOOL_NAMES or any(
        os.access(Path(directory) / name, os.X_OK) for directory in SYSTEM_COMMAND_DIRS
    )


def write_fake_tools(
    fake_bin: Path, log_path: Path, native_tools: Sequence[str] = ()
) -> None:
    """Install deterministic stand-ins for external provisioning only."""

    if any(is_reserved_tool_name(name) for name in native_tools):
        raise AcceptanceError(
            "the companion's native tools overlap the harness's own; details withheld"
        )

    dispatcher = fake_bin / "acceptance-tool"
    dispatcher.write_text(
        PYTHON_SHEBANG
        + textwrap.dedent(
            """\
            import json
            import os
            from pathlib import Path
            import sys

            # The recipes resolve the pinned interpreter with `mise which
            # python3`; this harness already runs on it.
            PINNED_PYTHON = @PINNED_PYTHON@
            command = Path(sys.argv[0]).name
            with Path(os.environ["SETUP_ACCEPTANCE_TOOL_LOG"]).open(
                "a", encoding="utf-8"
            ) as handle:
                handle.write(
                    json.dumps(
                        {"command": command, "arguments": sys.argv[1:]},
                        sort_keys=True,
                    )
                    + "\\n"
                )
            if command == "curl":
                print("unexpected network installer", file=sys.stderr)
                raise SystemExit(97)
            if command == "mise" and sys.argv[1:] == ["which", "python3"]:
                print(PINNED_PYTHON)
            # The companion's mise-install ends by listing missing pins.
            if command == "mise" and sys.argv[1:] == ["ls", "--global", "--missing", "--json"]:
                print("{}")
            raise SystemExit(0)
            """
        ).replace("@PINNED_PYTHON@", repr(sys.executable)),
        encoding="utf-8",
    )
    dispatcher.chmod(0o755)
    for name in BASE_FAKE_TOOLS:
        (fake_bin / name).symlink_to(dispatcher.name)
    for name in native_tools:
        try:
            (fake_bin / name).symlink_to(dispatcher.name)
        except OSError:
            raise AcceptanceError(
                "cannot stub a companion native tool; details withheld"
            ) from None
    log_path.touch(mode=0o600)


def clean_environment(home: Path, fake_bin: Path, log_path: Path) -> dict[str, str]:
    """Build an isolated process environment without inherited Git selectors."""

    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("GIT_")
        and key
        not in {
            "BASH_ENV",
            "CDPATH",
            "CHEZMOI_CONFIG_FILE",
            "DOTFILES_DIR",
            "DOTFILES_PRIVATE_DIR",
            "ENV",
            "PYTHONHOME",
            "PYTHONPATH",
            "SHELLOPTS",
            "ZDOTDIR",
        }
    }
    # The inherited PATH can reach chezmoi or just through a mise shim. Point
    # mise at the host's installed tools, read-only and offline, so the
    # isolated XDG directories cannot make a shim download and install a tool
    # mid-run, whose progress output would also reach captured chezmoi
    # output.
    mise_data = os.environ.get("MISE_DATA_DIR") or str(
        Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "mise"
    )
    environment.update(
        {
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "HOME": str(home),
            "LC_ALL": "C.UTF-8",
            "MISE_AUTO_INSTALL": "0",
            "MISE_DATA_DIR": mise_data,
            "MISE_OFFLINE": "1",
            "NO_COLOR": "1",
            "PATH": f"{fake_bin}{os.pathsep}{environment.get('PATH', '')}",
            "PYTHONDONTWRITEBYTECODE": "1",
            "SETUP_ACCEPTANCE_TOOL_LOG": str(log_path),
            "TERM": "dumb",
            "XDG_CACHE_HOME": str(home / ".cache"),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_DATA_HOME": str(home / ".local/share"),
            "XDG_STATE_HOME": str(home / ".local/state"),
            "ZDOTDIR": str(home.parent / "zdotdir"),
        }
    )
    Path(environment["ZDOTDIR"]).mkdir(mode=0o700)
    return environment


def read_manifest(path: Path) -> list[dict[str, str]]:
    """Read a tab-separated ownership manifest."""

    try:
        with path.open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle, delimiter="\t"))
    except (OSError, csv.Error) as exc:
        raise AcceptanceError(
            f"cannot read ownership manifest {path.name}: {exc}"
        ) from exc


def sha256(path: Path) -> str:
    """Return a file digest without exposing its contents."""

    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise AcceptanceError(f"cannot hash managed target {path}: {exc}") from exc
    return digest.hexdigest()


def target_state(path: Path) -> TargetState:
    """Capture one target without following symlinks."""

    try:
        metadata = path.lstat()
    except OSError as exc:
        raise AcceptanceError(f"cannot inspect managed target {path}: {exc}") from exc
    mode = stat.S_IMODE(metadata.st_mode)
    if stat.S_ISLNK(metadata.st_mode):
        kind = "symlink"
        # Compare the raw link text: Path.readlink() would normalise it.
        value = os.readlink(path)  # noqa: PTH115
    elif stat.S_ISREG(metadata.st_mode):
        kind = "file"
        value = sha256(path)
    else:
        raise AcceptanceError(f"managed target has unsupported shape: {path}")
    return TargetState(kind, mode, metadata.st_ino, metadata.st_mtime_ns, value)


@contextlib.contextmanager
def withhold_details(summary: str) -> Generator[None]:
    """Replace a failure that may name a companion path with a generic one."""

    try:
        yield
    except AcceptanceError, OSError:
        # An OSError names its file too, and main() prints either one.
        raise AcceptanceError(f"{summary}; details withheld") from None


def collect_state(targets: set[Path], *, withhold: bool) -> dict[Path, TargetState]:
    """Capture every target; with the companion, keep its paths out of errors."""

    if not withhold:
        return {target: target_state(target) for target in targets}
    with withhold_details("a managed target could not be inspected after setup"):
        return {target: target_state(target) for target in targets}


def assert_regular_target(target: Path, source: Path, mode: int) -> None:
    """Require exact regular-file bytes and mode."""

    state = target_state(target)
    if state.kind != "file":
        raise AcceptanceError(f"expected a regular managed target: {target}")
    if state.mode != mode:
        raise AcceptanceError(
            f"managed target {target} has mode {state.mode:04o}, expected {mode:04o}"
        )
    if state.value != sha256(source):
        raise AcceptanceError(f"managed target bytes differ from source: {target}")


def verify_public_targets(public: Path, home: Path) -> set[Path]:
    """Verify every active public owner and return its HOME target set."""

    targets: set[Path] = set()
    for row in read_manifest(public / "docs/chezmoi-targets.tsv"):
        target = home / row["target"]
        disposition = row["disposition"]
        if disposition == "shadow":
            mode = 0o755 if row["mode"] == "executable" else 0o644
            assert_regular_target(target, public / "home" / row["chezmoi_source"], mode)
            targets.add(target)
        elif disposition == "repository-only":
            continue
        else:
            raise AcceptanceError(f"unknown public disposition: {disposition}")
    return targets


def verify_private_targets(
    private: Path, home: Path, environment: dict[str, str]
) -> set[Path]:
    """Verify private chezmoi and dedicated owners without printing their data."""

    for recipe in (
        "claude-directory-links-live-check",
        "claude-settings-check",
        "skills-live-check",
        "standing-rules-live-check",
        "agent-hooks-live-check",
    ):
        run(
            ["just", recipe],
            cwd=private,
            env=environment,
            label=f"private {recipe}",
        )

    targets: set[Path] = set()
    for row in read_manifest(private / "docs/chezmoi-private-targets.tsv"):
        if row["disposition"] != "migrate":
            continue
        target = home / row["target"]
        with withhold_details("a companion chezmoi target failed its check"):
            assert_regular_target(
                target,
                private / "home" / row["chezmoi_source"],
                int(row["mode"], 8),
            )
        targets.add(target)

    for directory in (home / ".claude", home / ".ssh"):
        mode = stat.S_IMODE(directory.stat().st_mode)
        if mode != 0o700:
            raise AcceptanceError(
                f"private managed directory {directory} has mode {mode:04o}, expected 0700"
            )

    dedicated_rows = read_manifest(private / "docs/chezmoi-dedicated-targets.tsv")
    with withhold_details("a companion dedicated target failed its check"):
        targets.update(verify_dedicated_targets(dedicated_rows, home))
    return targets


PLATFORMS = ("macos", "linux", "wsl")


def kernel_version() -> str:
    """Return /proc/version, or an empty string where it cannot be read."""

    try:
        return Path("/proc/version").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def current_platform() -> str:
    """Name this host as the dedicated-target manifest does: macos, linux or wsl.

    WSL is recognized as the setup recipes recognize it: `microsoft` or `wsl`
    in /proc/version, case-insensitively. The kernel release is checked too,
    for a host whose /proc/version cannot be read.
    """

    system = platform.system()
    if system == "Darwin":
        return "macos"
    if system == "Linux":
        markers = f"{kernel_version()} {platform.release()}".lower()
        return "wsl" if "microsoft" in markers or "wsl" in markers else "linux"
    raise AcceptanceError(f"unsupported platform for setup acceptance: {system}")


def row_platforms(row: dict[str, str]) -> tuple[str, ...]:
    """Return the platforms a manifest row serves.

    A missing or empty `platforms` column means every platform, so a manifest
    written before the column existed keeps its meaning. Otherwise the value is
    `all` or a comma-separated subset of macos,linux,wsl in that order, each
    named once; anything else fails closed.
    """

    value = row.get("platforms") or "all"
    if value == "all":
        return PLATFORMS
    names = tuple(value.split(","))
    ordered = tuple(name for name in PLATFORMS if name in names)
    if names != ordered:
        raise AcceptanceError(
            "dedicated target manifest row has no valid platforms value: "
            f"{row.get('target', '<no target>')}"
        )
    return names


def verify_dedicated_targets(
    rows: list[dict[str, str]], home: Path, platform_name: str | None = None
) -> set[Path]:
    """Require every row setup installs here, with its shape, and no other row."""

    targets: set[Path] = set()
    installed, skipped = split_dedicated_rows(
        rows, platform_name if platform_name is not None else current_platform()
    )
    for row in installed:
        target = home / row["target"]
        state = target_state(target)
        expected_kind = "symlink" if row["target_shape"].endswith("symlink") else "file"
        if state.kind != expected_kind:
            raise AcceptanceError(f"dedicated target has the wrong shape: {target}")
        targets.add(target)
    for row in skipped:
        target = home / row["target"]
        if target.is_symlink() or target.exists():
            raise AcceptanceError(
                f"setup created a dedicated target it skips: {target}"
            )
    return targets


def split_dedicated_rows(
    rows: list[dict[str, str]], platform_name: str
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Split dedicated-target rows into those setup installs here and the rest.

    The private manifest's `aggregate` column says whether the private
    dedicated-targets aggregate, which setup runs, creates each row, and its
    `platforms` column which platforms it serves. An `install` row for another
    platform must be absent, like a `skip` row, since the companion retires it
    there. A missing aggregate or any other value fails closed instead of
    guessing.
    """

    installed: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []
    install_rows = 0
    for row in rows:
        aggregate = row.get("aggregate")
        served = platform_name in row_platforms(row)
        if aggregate == "install":
            install_rows += 1
        if aggregate == "install" and served:
            installed.append(row)
        elif aggregate in ("install", "skip"):
            skipped.append(row)
        else:
            raise AcceptanceError(
                "dedicated target manifest row has no valid aggregate value: "
                f"{row.get('target', '<no target>')}"
            )
    # A manifest with no install row on any platform is malformed; one whose
    # install rows all serve other platforms is valid here.
    if not install_rows:
        raise AcceptanceError("dedicated target manifest lists no row setup installs")
    return installed, skipped


def read_tool_log(log_path: Path) -> list[dict[str, object]]:
    """Read provisioning invocations from the deterministic fake tools."""

    try:
        return [
            json.loads(line)
            for line in log_path.read_text(encoding="utf-8").splitlines()
        ]
    except (OSError, json.JSONDecodeError) as exc:
        raise AcceptanceError(f"cannot read provisioning log: {exc}") from exc


def verify_provisioning_calls(
    log_path: Path,
    *,
    runs: int,
    companion_mise: bool,
    companion: bool,
    native_tools: Sequence[str] = (),
) -> None:
    """Require the exact external provisioning boundary used by setup.

    With companion_mise, the companion owns the global mise config, so each
    pass also runs its mise-install: a locked install and the missing-pin list.
    On macOS with the companion, each pass also runs its mac-app-install,
    which installs and then checks its Brewfile.
    """

    records = read_tool_log(log_path)
    by_command: dict[str, list[list[str]]] = {}
    for record in records:
        command = record.get("command")
        arguments = record.get("arguments")
        if not isinstance(command, str) or not isinstance(arguments, list):
            raise AcceptanceError("provisioning log contains an invalid record")
        by_command.setdefault(command, []).append(arguments)
    if set(by_command) - set(BASE_FAKE_TOOLS) - set(native_tools):
        raise AcceptanceError("setup ran a tool the harness did not expect")

    # Homebrew is macOS-only, and the Brewfile belongs to the private
    # companion: `just mac-app install` hands it to the companion's recipe and
    # skips when the companion is absent. The companion owns the exact flags,
    # so only the bundle subcommand and the install-only flag are pinned here.
    brew_calls = [call[:3] for call in by_command.get("brew", [])]
    if platform.system() == "Darwin" and companion:
        expected_brew = [
            ["bundle", "install", "--no-upgrade"],
            ["bundle", "check", "--no-upgrade"],
        ] * runs
    else:
        expected_brew = []
    if brew_calls != expected_brew:
        raise AcceptanceError("setup did not invoke the expected Homebrew calls")
    # `just link` runs bin/chezmoi-cutover through `_python`, which asks mise
    # for the pinned interpreter after the install.
    expected_pass = [
        ["install", "--locked"],
        ["env", "-s", "bash"],
        ["which", "python3"],
    ]
    if companion_mise:
        expected_pass += [
            ["install", "--locked"],
            ["ls", "--global", "--missing", "--json"],
        ]
    expected_mise = expected_pass * runs
    if by_command.get("mise") != expected_mise:
        raise AcceptanceError("setup did not invoke the expected locked mise install")
    if by_command.get("roborev") != [["install-hook"]] * runs:
        raise AcceptanceError("setup did not invoke the expected roborev command")
    if by_command.get("curl"):
        raise AcceptanceError("setup unexpectedly reached a network installer")
    # `just native install` hands the self-updating tools to the companion;
    # verify_native_pass checks each setup pass. Without the companion there
    # are no native tools, so the check above already refuses any of them.
    if native_tools and not companion:
        raise AcceptanceError("native tools come from the private companion")
    # Companion checks run after each pass share this log, so a native call
    # there must also be a version check, not only the calls inside a pass.
    for tool in native_tools:
        if any(call != ["--version"] for call in by_command.get(tool, [])):
            raise AcceptanceError(
                "setup ran a native tool for more than its version; details withheld"
            )
    # Setup hands the editor associations to the companion's
    # mac-app-default-editor, so only a Mac with the companion runs duti, and
    # a public-only Mac skips them even though the duti stub is on PATH.
    wants_duti = platform.system() == "Darwin" and companion
    if bool(by_command.get("duti")) != wants_duti:
        raise AcceptanceError(
            "macOS setup did not configure editor associations"
            if wants_duti
            else "setup configured editor associations without the companion"
        )


def verify_native_pass(
    records: Sequence[Mapping[str, object]], native_tools: Sequence[str]
) -> None:
    """Require one setup pass to ask each native tool only for its version.

    The companion's recipe finds each stub installed, so it may check a tool
    more than once but must check every one in every pass.
    """

    for tool in native_tools:
        calls = [
            record.get("arguments")
            for record in records
            if record.get("command") == tool
        ]
        if not calls or any(call != ["--version"] for call in calls):
            raise AcceptanceError(
                "a setup pass did not leave a native tool to the companion's "
                "version check; details withheld"
            )


def repository_is_clean(root: Path, *, label: str) -> None:
    """Require setup to leave fresh source contents unchanged."""

    status = run(
        ["git", "status", "--porcelain=v1"],
        cwd=root,
        label=f"inspect {label} checkout after setup",
    ).stdout
    if status:
        raise AcceptanceError(f"setup modified the fresh {label} checkout")


CASE_NAME = re.compile(r"[a-z0-9-]+")


def companion_cases(
    private_source: Path, native_tools: Sequence[str] = ()
) -> list[str]:
    """Return the companion's acceptance cases for this platform.

    The companion's `acceptance-cases` prints one name per line; the names are
    opaque here and only choose the fixture each case prepares.
    """

    return parse_cases(
        companion_list(private_source, "acceptance-cases", stub_tools=native_tools)
    )


def companion_native_tools(private_source: Path) -> list[str]:
    """Return the self-updating tools the companion's native-install checks.

    Setup must find each one installed, so the harness stubs it; the list may
    be empty.
    """

    return parse_names(
        companion_list(private_source, "acceptance-native-tools"),
        "acceptance-native-tools",
        allow_empty=True,
    )


def companion_list(
    private_source: Path, recipe: str, *, stub_tools: Sequence[str] = ()
) -> str:
    """Return what one companion listing recipe prints on a fresh checkout.

    stub_tools are intercepted as well as the harness's own, so a listing
    recipe cannot reach a real native tool.
    """

    with tempfile.TemporaryDirectory(prefix="dotfiles-acceptance-cases-") as raw:
        root = Path(raw).resolve(strict=True)
        home = root / "home"
        fake_bin = root / "fake-bin"
        home.mkdir(mode=0o700)
        fake_bin.mkdir(mode=0o700)
        log_path = root / "tool-invocations.jsonl"
        # Ask a fresh checkout of the committed tree, as every case does, so
        # ignored files in the source cannot change the matrix and anything
        # the recipe writes is removed with this directory.
        private = root / "private"
        fresh_checkout(private_source, private, label="private")
        write_fake_tools(fake_bin, log_path, stub_tools)
        environment = clean_environment(home, fake_bin, log_path)
        environment["DOTFILES_PRIVATE_DIR"] = str(private)
        listed = run(
            [
                "just",
                "--justfile",
                str(private / "justfile"),
                recipe,
            ],
            cwd=private,
            env=environment,
            label=f"run the companion's {recipe}",
        ).stdout
    return listed


def parse_cases(listed: str) -> list[str]:
    """Validate the companion's case list: names, one per line, unique."""

    return parse_names(listed, "acceptance-cases", allow_empty=False)


def parse_names(listed: str, recipe: str, *, allow_empty: bool) -> list[str]:
    """Validate a companion name list: one name per line, unique."""

    names = listed.splitlines()
    if (
        (not names and not allow_empty)
        or len(set(names)) != len(names)
        or not all(CASE_NAME.fullmatch(name) for name in names)
    ):
        raise AcceptanceError(
            f"the companion's {recipe} output is malformed; details withheld"
        )
    return names


def companion_fixture(
    private: Path, case: str, home: Path, environment: dict[str, str], log_path: Path
) -> set[Path]:
    """Prepare HOME for one companion case and return the files it created.

    The fixture's fake tool calls go to their own log, so they can neither
    fail nor satisfy the checks on what setup itself called.
    """

    log_path.touch(mode=0o600)
    fixture_environment = dict(environment, SETUP_ACCEPTANCE_TOOL_LOG=str(log_path))
    printed = run(
        [
            "just",
            "--justfile",
            str(private / "justfile"),
            "acceptance-fixture",
            case,
            str(home),
        ],
        cwd=private,
        env=fixture_environment,
        label="prepare the companion acceptance fixture",
    ).stdout
    return fixture_files(home, printed)


def unreadable_home(error: OSError) -> None:
    """Fail the inventory on a directory it cannot read, without naming it."""

    raise AcceptanceError(
        "cannot read every directory the companion fixture left in HOME; "
        "details withheld"
    ) from error


def fixture_files(home: Path, printed: str) -> set[Path]:
    """Reconcile the fixture's printed paths with what it left in HOME.

    HOME is empty before the fixture runs, so everything under it now came
    from the fixture. Each printed line must name a regular file there, and
    every file or link there must be printed, so the idempotence check
    cannot miss one the fixture left out.
    """

    reported: set[Path] = set()
    for line in printed.splitlines():
        relative = Path(line)
        target = home / relative
        if (
            not line
            or relative.is_absolute()
            or ".." in relative.parts
            or target.is_symlink()
            or not target.is_file()
        ):
            raise AcceptanceError(
                "the companion fixture reported a path that is not a file it "
                "created in HOME; details withheld"
            )
        reported.add(target)
    present: set[Path] = set()
    for directory, subdirectories, files in os.walk(home, onerror=unreadable_home):
        base = Path(directory)
        present.update(base / name for name in files)
        present.update(
            base / name for name in subdirectories if (base / name).is_symlink()
        )
    if present != reported:
        raise AcceptanceError(
            "the companion fixture created files it did not report; details withheld"
        )
    return reported


def case_label(case: str | None, companion: bool) -> str:
    """Return a non-sensitive acceptance case label."""

    system = platform.system()
    if system in ("Darwin", "Linux"):
        platform_name = {"macos": "macos", "linux": "linux", "wsl": "wsl2"}[
            current_platform()
        ]
    else:
        platform_name = system.lower()
    case_part = f"/{case}" if case else ""
    companion_part = "with-companion" if companion else "public-only"
    return f"{platform_name}{case_part}/{companion_part}"


MISE_GLOBAL_NAMES = ("mise.lock", ".mise", "config.toml")


def verify_public_mise_links(public: Path, home: Path) -> set[Path]:
    """Require the global mise links a public-only setup makes, and return them.

    Without them a new shell finds mise's shims but no version to run.
    """

    links: set[Path] = set()
    for name in MISE_GLOBAL_NAMES:
        link = home / ".config/mise" / name
        source = public / "config/mise" / name
        if not link.is_symlink() or not link.exists() or not link.samefile(source):
            raise AcceptanceError(
                f"public-only setup did not link {link} to the public checkout"
            )
        links.add(link)
    return links


def verify_mise_global(home: Path, owned: set[Path], private: Path) -> bool:
    """Require the global mise config the companion owns, or none at all.

    Return whether the companion owns it. A public-only pass is checked by
    verify_public_mise_links instead.
    """

    config = home / ".config/mise/config.toml"
    if config in owned:
        # Ownership checks only the target's shape, so require that it also
        # resolves to a usable config rather than a dangling link.
        try:
            usable = config.resolve(strict=True).is_file()
        except OSError:
            usable = False
        if not usable:
            raise AcceptanceError("the companion's global mise config is unusable")
        for name in MISE_GLOBAL_NAMES:
            entry = config.parent / name
            source = private / "config/mise" / name
            if not entry.exists() or not entry.samefile(source):
                raise AcceptanceError(
                    f"~/.config/mise/{name} is not the companion's own copy"
                )
        return True
    if config.exists() or config.is_symlink():
        raise AcceptanceError(
            f"setup left a global mise config it does not own: {config}"
        )
    return False


def run_case(
    public_source: Path,
    private_source: Path | None,
    *,
    case: str | None,
    native_tools: Sequence[str] = (),
    stub_tools: Sequence[str] | None = None,
    public_first: bool = False,
) -> None:
    """Run setup twice in one fresh checkout and prove exact idempotence.

    native_tools are the tools setup may ask for their versions; stub_tools,
    which defaults to them, are the ones intercepted. The public-only case
    stubs the companion's tools while permitting none, so any call to one is
    logged and refused rather than reaching a real executable. With
    public_first, a public-only setup runs before them, so the companion must
    take over a machine that was set up without it.
    """

    if stub_tools is None:
        stub_tools = native_tools

    with tempfile.TemporaryDirectory(prefix="dotfiles-setup-acceptance-") as raw_root:
        root = Path(raw_root).resolve(strict=True)
        public = root / "public"
        private = root / "private" if private_source else None
        home = root / "home"
        fake_bin = root / "fake-bin"
        tool_log = root / "tool-invocations.jsonl"
        home.mkdir(mode=0o700)
        fake_bin.mkdir(mode=0o700)
        fresh_checkout(public_source, public, label="public")
        # The checkout is taken anew for each case, so check its own pin: the
        # fake mise answers with this interpreter whatever the tree pins.
        require_pinned_interpreter(public)
        if private_source and private:
            fresh_checkout(private_source, private, label="private")
        write_fake_tools(fake_bin, tool_log, stub_tools)
        environment = clean_environment(home, fake_bin, tool_log)
        environment["DOTFILES_DIR"] = str(public)
        environment["DOTFILES_PRIVATE_DIR"] = str(private or root / "absent-private")

        fixture_targets: set[Path] = set()
        if private and case is not None:
            if any(home.iterdir()):
                raise AcceptanceError("HOME is not empty before the companion fixture")
            fixture_targets = companion_fixture(
                private,
                case,
                home,
                environment,
                root / "fixture-tool-invocations.jsonl",
            )
        elif case is not None:
            raise AcceptanceError("acceptance cases come from the private companion")

        if public_first:
            run(
                ["just", "setup"],
                cwd=public,
                env=dict(
                    environment, DOTFILES_PRIVATE_DIR=str(root / "absent-private")
                ),
                label="public-only setup before the companion",
            )
            verify_public_mise_links(public, home)
            # The checks below count only the passes with the companion.
            tool_log.write_text("", encoding="utf-8")

        managed_targets: set[Path] = set()
        companion_mise = False
        first_state: dict[Path, TargetState] | None = None
        for invocation in (1, 2):
            logged_before = len(read_tool_log(tool_log))
            run(
                ["just", "setup"],
                cwd=public,
                env=environment,
                label=f"setup pass {invocation}",
                expose_output=private is None,
            )
            verify_native_pass(read_tool_log(tool_log)[logged_before:], native_tools)
            managed_targets = verify_public_targets(public, home)
            if private:
                managed_targets.update(
                    verify_private_targets(private, home, environment)
                )
                companion_mise = verify_mise_global(home, managed_targets, private)
            else:
                managed_targets.update(verify_public_mise_links(public, home))
            managed_targets.update(fixture_targets)

            current_state = collect_state(managed_targets, withhold=private is not None)
            if first_state is None:
                first_state = current_state
            elif current_state != first_state:
                if private is None:
                    changed = sorted(
                        str(target.relative_to(home))
                        for target in managed_targets
                        if current_state.get(target) != first_state.get(target)
                    )
                    raise AcceptanceError(
                        "the second setup pass mutated managed target state: "
                        + ", ".join(changed)
                    )
                raise AcceptanceError(
                    "the second setup pass mutated companion-managed target state; "
                    "details withheld"
                )

        verify_provisioning_calls(
            tool_log,
            runs=2,
            companion_mise=companion_mise,
            companion=private is not None,
            native_tools=native_tools,
        )
        hooks_path = run(
            ["git", "config", "--local", "--get", "core.hooksPath"],
            cwd=public,
            label="inspect fresh checkout Git hooks",
        ).stdout.strip()
        if hooks_path != ".githooks":
            raise AcceptanceError("setup did not wire the fresh checkout Git hooks")
        repository_is_clean(public, label="public")
        if private:
            repository_is_clean(private, label="private")

    suffix = " after a public-only setup" if public_first else ""
    print(
        "fresh setup acceptance passed: "
        f"{case_label(case, private is not None)}{suffix}"
    )


def require_supported_platform() -> None:
    """Refuse a platform the acceptance cases do not cover."""

    if platform.system() not in ("Darwin", "Linux"):
        raise AcceptanceError(f"unsupported acceptance platform: {platform.system()}")


def parse_arguments() -> argparse.Namespace:
    """Parse the repository and optional companion inputs."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--public-source",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="clean public checkout to archive (default: this repository)",
    )
    parser.add_argument(
        "--private-source",
        type=Path,
        help="clean private companion checkout; adds companion-present cases",
    )
    return parser.parse_args()


def require_pinned_interpreter(public: Path) -> None:
    """Refuse to run on a Python other than the one the tested tree pins.

    The fake mise answers `which python3` with this interpreter, so a mismatch
    would test the recipes on a Python the checkout does not pin.
    """

    config = public / "config/mise/config.toml"
    try:
        pin = mise_python_pin.read_pin(config.read_text(encoding="utf-8"))
    except mise_python_pin.PinError as exc:
        raise AcceptanceError(f"{config}: {exc}") from exc
    running = ".".join(str(part) for part in sys.version_info[:3])
    if not mise_python_pin.pin_matches(pin, running):
        raise AcceptanceError(f"running on Python {running}, but {config} pins {pin}")


def run_matrix(public_source: Path, private_source: Path | None) -> None:
    """Run the public-only case, then one case per companion case."""

    if not private_source:
        run_case(public_source, None, case=None)
        return
    native_tools = companion_native_tools(private_source)
    run_case(public_source, None, case=None, stub_tools=native_tools)
    cases = companion_cases(private_source, native_tools)
    for case in cases:
        run_case(public_source, private_source, case=case, native_tools=native_tools)
    run_case(
        public_source,
        private_source,
        case=cases[0],
        native_tools=native_tools,
        public_first=True,
    )


def main() -> int:
    """Run the platform's public-only and optional companion acceptance matrix."""

    arguments = parse_arguments()
    try:
        public_source = arguments.public_source.resolve(strict=True)
        require_clean_repository(public_source, label="public")
        require_pinned_interpreter(public_source)
        private_source = None
        if arguments.private_source is not None:
            private_source = arguments.private_source.resolve(strict=True)
            require_clean_repository(private_source, label="private")
        require_supported_platform()
        run_matrix(public_source, private_source)
    except (AcceptanceError, OSError) as exc:
        print(f"fresh setup acceptance failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
