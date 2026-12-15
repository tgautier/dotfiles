from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
