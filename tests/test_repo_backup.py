from __future__ import annotations

import contextlib
import datetime
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "bin/repo-backup"
LOADER = importlib.machinery.SourceFileLoader("repo_backup_tests", str(SCRIPT_PATH))
# typeshed's LoaderProtocol still requires load_module, which Python 3.15
# removed from SourceFileLoader; spec_from_loader itself never calls it.
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)  # ty: ignore[invalid-argument-type]
if SPEC is None:
    raise RuntimeError("could not load repo-backup module")
BACKUP = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = BACKUP
LOADER.exec_module(BACKUP)

NOW = datetime.datetime(2026, 12, 15, 12, 0, 0, tzinfo=datetime.UTC)
FINAL_NAME = "demo-20261215T120000Z"
REPO = "owner/demo"
OWNER_JSON = ("--owner", "owner", "--format", "json")
FIELD_LIST = ("project", "field-list", "3", *OWNER_JSON)
GRAPHQL = ("api", "graphql", "-f", f"query={BACKUP.TOTALS_QUERY}")
REVIEW_PAGE_GRAPHQL = (
    "api",
    "graphql",
    "--paginate",
    "--slurp",
    "-f",
    f"query={BACKUP.REVIEW_PAGE_QUERY}",
)
REVIEW_GRAPHQL = (
    "api",
    "graphql",
    "--paginate",
    "--slurp",
    "-f",
    f"query={BACKUP.REVIEW_TOTALS_QUERY}",
)

FAKE_GH = textwrap.dedent(
    """\
    import json
    import sys

    responses_path, log_path, *arguments = sys.argv[1:]
    with open(log_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(arguments) + "\\n")
    with open(responses_path, encoding="utf-8") as handle:
        responses = json.load(handle)
    response = responses.get(json.dumps(arguments))
    if response is None:
        sys.stderr.write("unexpected gh call: " + json.dumps(arguments))
        sys.exit(99)
    sys.stdout.write(response["stdout"])
    sys.stderr.write(response.get("stderr", ""))
    sys.exit(response.get("returncode", 0))
    """
)

# Runs the real git, then reports one extra ref from ls-remote, as if a push
# landed on the remote after the mirror clone.
EXTRA_REF_GIT = textwrap.dedent(
    """\
    import subprocess
    import sys

    result = subprocess.run(["git", *sys.argv[1:]], check=False)
    if sys.argv[1:2] == ["ls-remote"] and result.returncode == 0:
        print("1111111111111111111111111111111111111111\\trefs/heads/late-push")
    sys.exit(result.returncode)
    """
)


def fixture_environment() -> dict[str, str]:
    environment = {
        name: value for name, value in os.environ.items() if not name.startswith("GIT_")
    }
    environment.update(
        {
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Fixture",
            "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
            "GIT_COMMITTER_NAME": "Fixture",
            "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        }
    )
    return environment


def git(*arguments: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", *arguments],
        cwd=cwd,
        env=fixture_environment(),
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def make_remote(root: Path, name: str, branches: tuple[str, ...]) -> Path:
    """A bare repository with main, the given branches, a light and an annotated tag."""

    work = root / f"{name}-work"
    work.mkdir()
    git("init", "--quiet", "--initial-branch=main", cwd=work)
    (work / "file").write_text("one\n", encoding="utf-8")
    git("add", "file", cwd=work)
    git("commit", "--quiet", "--no-gpg-sign", "-m", "one", cwd=work)
    git("tag", "v1", cwd=work)
    git("tag", "--no-sign", "-a", "v2", "-m", "annotated", cwd=work)
    for branch in branches:
        git("branch", branch, cwd=work)
    bare = root / f"{name}.git"
    git("clone", "--quiet", "--bare", str(work), str(bare), cwd=root)
    return bare


def page(*items: dict[str, Any]) -> list[dict[str, Any]]:
    return list(items)


class RepoBackupTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        # Resolved, because macOS reaches its temporary folder through a symlink.
        self.root = Path(temporary.name).resolve()
        self.remote = make_remote(self.root, "remote", ("feature",))
        self.dest_root = self.root / "backups"
        self.excluded = self.root / "checkout"
        self.excluded.mkdir()
        self.fake_gh = self.root / "fake_gh.py"
        self.fake_gh.write_text(FAKE_GH, encoding="utf-8")
        self.responses_path = self.root / "responses.json"
        self.log_path = self.root / "gh.log"
        self.tools = BACKUP.Tools(
            gh=(
                sys.executable,
                str(self.fake_gh),
                str(self.responses_path),
                str(self.log_path),
            )
        )
        self.responses: dict[str, dict[str, Any]] = {}
        self.totals = {
            "issues": 1,
            "pullRequests": 1,
            "labels": 1,
            "milestones": 0,
            "rulesets": 1,
        }
        self.default_branch = "main"
        self.respond_defaults()

    def respond(
        self,
        arguments: list[str],
        value: object,
        returncode: int = 0,
        stderr: str = "",
    ) -> None:
        self.responses[json.dumps(arguments)] = {
            "stdout": json.dumps(value),
            "returncode": returncode,
            "stderr": stderr,
        }

    def api(self, path: str, pages: list[list[dict[str, Any]]]) -> None:
        self.respond(["api", "--paginate", "--slurp", path], pages)

    def respond_defaults(self) -> None:
        base = f"repos/{REPO}"
        self.respond(
            ["repo", "view", "--json", "nameWithOwner,sshUrl"],
            {"nameWithOwner": REPO, "sshUrl": "git@example.invalid:owner/demo.git"},
        )
        self.api(
            f"{base}/issues?state=all&per_page=100",
            [
                page({"number": 1, "comments": 1}),
                page({"number": 2, "comments": 0, "pull_request": {}}),
            ],
        )
        self.api(f"{base}/pulls?state=all&per_page=100", [page({"number": 2})])
        self.api(f"{base}/labels?per_page=100", [page({"id": 9, "name": "bug"})])
        self.api(f"{base}/milestones?state=all&per_page=100", [page()])
        self.api(f"{base}/pulls/2/reviews?per_page=100", [page({"id": 5})])
        self.api(f"{base}/issues/comments?per_page=100", [page({"id": 7})])
        self.api(f"{base}/pulls/comments?per_page=100", [page({"id": 8})])
        self.api(f"{base}/rulesets?per_page=100", [page({"id": 11})])
        self.respond(["api", f"{base}/rulesets/11"], {"id": 11, "rules": [{"x": 1}]})
        self.review_totals(reviews=1, comments=1)
        self.respond(["api", base], {"name": "demo"})
        self.respond(["api", f"{base}/actions/permissions"], {"enabled": False})
        self.respond(["api", f"{base}/branches/main"], {"protected": False})
        project_list = ["project", "list", "--owner", "owner", "--closed"]
        self.respond(
            [*project_list, "--format", "json", "--limit", "1000"],
            {
                "projects": [{"number": 3, "title": "Board"}, {"number": 4}],
                "totalCount": 2,
            },
        )
        self.items(
            3,
            [
                {"id": "a", "content": {"repository": REPO, "number": 1}},
                {"id": "b", "content": {"repository": "owner/other", "number": 9}},
                {"id": "c", "title": "draft without content"},
            ],
        )
        self.items(4, [{"id": "d", "content": {"repository": "owner/other"}}])
        self.respond(
            [*FIELD_LIST, "--limit", "1000"],
            {"fields": [{"id": "f1", "name": "Status"}], "totalCount": 1},
        )

    def review_totals(
        self,
        reviews: int,
        comments: int,
        listed: int = 1,
        ids: list[str] | None = None,
    ) -> None:
        """Answer the review totals query for pull request 2.

        The first listed review carries every comment; ids default to distinct.
        """

        review_ids = ids or [f"r{index}" for index in range(listed)]
        nodes = [
            {
                "id": review_ids[index],
                "comments": {"totalCount": comments if index == 0 else 0},
            }
            for index in range(listed)
        ]
        pull = {"number": 2, "reviews": {"totalCount": reviews, "nodes": nodes}}
        self.respond(
            [*REVIEW_GRAPHQL, "-f", "owner=owner", "-f", "name=demo"],
            [{"data": {"repository": {"pullRequests": {"nodes": [pull]}}}}],
        )

    def items(
        self, number: int, items: list[dict[str, Any]], total: int | None = None
    ) -> None:
        self.respond(
            ["project", "item-list", str(number), *OWNER_JSON, "--limit", "10000"],
            {"items": items, "totalCount": len(items) if total is None else total},
        )

    def run_backup(self, tools: object | None = None) -> Path:
        totals: dict[str, object] = {
            key: {"totalCount": value} for key, value in self.totals.items()
        }
        totals["defaultBranchRef"] = {"name": self.default_branch}
        self.respond(
            [*GRAPHQL, "-f", "owner=owner", "-f", "name=demo"],
            {"data": {"repository": totals}},
        )
        self.responses_path.write_text(json.dumps(self.responses), encoding="utf-8")
        return BACKUP.backup(
            tools or self.tools,
            self.dest_root,
            [self.excluded],
            remote=str(self.remote),
            now=NOW,
        )

    def assert_failed_with_partial(self, message: str) -> None:
        with self.assertRaisesRegex(BACKUP.BackupError, message) as caught:
            self.run_backup()
        partial = self.dest_root / f"{FINAL_NAME}.partial"
        self.assertIn(f"incomplete backup left at {partial}", str(caught.exception))
        self.assertTrue(partial.is_dir())
        self.assertFalse((self.dest_root / FINAL_NAME).exists())

    def test_complete_backup_holds_git_data_and_metadata(self) -> None:
        folder = self.run_backup()

        self.assertEqual(folder, self.dest_root.resolve() / FINAL_NAME)
        self.assertEqual(sorted(p.name for p in self.dest_root.iterdir()), [FINAL_NAME])
        manifest = json.loads((folder / "MANIFEST.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["refs"], 4)  # main, feature, tags v1 and v2
        self.assertEqual(
            manifest["counts"],
            {
                "issues": 1,
                "pull_requests": 1,
                "labels": 1,
                "milestones": 0,
                "issue_comments": 1,
                "pull_review_comments": 1,
                "pull_reviews": 1,
                "rulesets": 1,
                "project_items": 1,
            },
        )
        projects = json.loads((folder / "projects.json").read_text(encoding="utf-8"))
        self.assertEqual([p["number"] for p in projects], [3])
        self.assertEqual([item["id"] for item in projects[0]["items"]], ["a"])
        self.assertEqual(projects[0]["fields"], [{"id": "f1", "name": "Status"}])
        protection = (folder / "branch-protection.json").read_text(encoding="utf-8")
        self.assertEqual(protection, "null\n")
        issues = json.loads((folder / "issues.json").read_text(encoding="utf-8"))
        self.assertEqual([issue["number"] for issue in issues], [1, 2])
        rulesets = json.loads((folder / "rulesets.json").read_text(encoding="utf-8"))
        self.assertEqual(rulesets, [{"id": 11, "rules": [{"x": 1}]}])

    def test_bundle_restores_the_remote_branches(self) -> None:
        folder = self.run_backup()
        restored = self.root / "restored"

        git(
            "clone",
            "--quiet",
            str(folder / "repo.bundle"),
            str(restored),
            cwd=self.root,
        )

        self.assertEqual(
            git("rev-parse", "HEAD", cwd=restored),
            git("rev-parse", "refs/heads/main", cwd=self.remote),
        )
        self.assertEqual(git("cat-file", "-t", "refs/tags/v2", cwd=restored), "tag")
        checksums = (folder / "SHA256SUMS").read_text(encoding="utf-8")
        digest = hashlib.sha256((folder / "repo.bundle").read_bytes()).hexdigest()
        self.assertIn(f"{digest}  repo.bundle\n", checksums)

    def test_every_backup_path_is_private_even_with_an_open_umask(self) -> None:
        previous = os.umask(0o022)
        try:
            folder = self.run_backup()
        finally:
            os.umask(previous)

        for path in [folder, *folder.rglob("*")]:
            mode = stat.S_IMODE(path.lstat().st_mode)
            self.assertEqual(mode & 0o077, 0, f"{path} has mode {mode:04o}")

    def test_privacy_check_catches_access_the_umask_failed_to_remove(self) -> None:
        previous = os.umask(0o022)
        try:
            # The umask call is stubbed out, so files keep the 0022 umask's
            # 0644 and only the final privacy check can stop the backup.
            with mock.patch.object(BACKUP.os, "umask", return_value=0o022):
                self.assert_failed_with_partial("expected no group or other access")
        finally:
            os.umask(previous)

    def test_issue_comment_total_mismatch_fails(self) -> None:
        self.api(f"repos/{REPO}/issues/comments?per_page=100", [page()])

        self.assert_failed_with_partial("differ from GitHub's")

    def test_review_total_mismatch_fails(self) -> None:
        self.review_totals(reviews=2, comments=1, listed=2)

        self.assert_failed_with_partial("differ from GitHub's")

    def test_review_comment_total_mismatch_fails(self) -> None:
        self.review_totals(reviews=1, comments=2)

        self.assert_failed_with_partial("differ from GitHub's")

    def review_pages(self, *pages: list[tuple[str, int]]) -> None:
        """Answer the per-pull-request review query; each page lists (id, comments)."""

        self.respond(
            [
                *REVIEW_PAGE_GRAPHQL,
                "-f",
                "owner=owner",
                "-f",
                "name=demo",
                "-F",
                "number=2",
            ],
            [
                {
                    "data": {
                        "repository": {
                            "pullRequest": {
                                "reviews": {
                                    "nodes": [
                                        {
                                            "id": review,
                                            "comments": {"totalCount": count},
                                        }
                                        for review, count in reviews
                                    ]
                                }
                            }
                        }
                    }
                }
                for reviews in pages
            ],
        )

    def test_reviews_beyond_the_first_page_are_counted(self) -> None:
        # The first query lists one of two reviews; the second page holds the
        # review that carries the comment.
        self.review_totals(reviews=2, comments=0)
        self.review_pages([("r1", 0)], [("r2", 1)])
        self.api(
            f"repos/{REPO}/pulls/2/reviews?per_page=100",
            [page({"id": 5}), page({"id": 6})],
        )

        folder = self.run_backup()

        manifest = json.loads((folder / "MANIFEST.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["counts"]["pull_reviews"], 2)
        self.assertEqual(manifest["counts"]["pull_review_comments"], 1)

    def test_review_pages_that_stop_short_fail(self) -> None:
        self.review_totals(reviews=2, comments=1)
        self.review_pages([("r1", 1)])

        self.assert_failed_with_partial("could not count every review")

    def test_issue_list_missing_a_pull_request_fails(self) -> None:
        # Every count still agrees, because the missing pull request had no comments.
        self.api(
            f"repos/{REPO}/issues?state=all&per_page=100",
            [page({"number": 1, "comments": 1})],
        )
        self.api(f"repos/{REPO}/pulls?state=all&per_page=100", [page({"number": 2})])

        self.assert_failed_with_partial("disagree on which pull requests")

    def test_issue_list_with_a_duplicated_pull_request_fails(self) -> None:
        self.api(
            f"repos/{REPO}/issues?state=all&per_page=100",
            [
                page({"number": 1, "comments": 1}),
                page({"number": 2, "comments": 0, "pull_request": {}}),
                page({"number": 2, "comments": 0, "pull_request": {}}),
            ],
        )
        self.api(
            f"repos/{REPO}/pulls?state=all&per_page=100",
            [page({"number": 2})],
        )

        self.assert_failed_with_partial("issue list repeats an entry")

    def test_default_branch_name_is_encoded_in_the_protection_request(self) -> None:
        self.default_branch = "release#1"
        self.respond(["api", f"repos/{REPO}/branches/release%231"], {"protected": True})
        self.respond(
            ["api", f"repos/{REPO}/branches/release%231/protection"],
            {"required_status_checks": {"contexts": ["local/exact-tip"]}},
        )

        folder = self.run_backup()

        protection = json.loads(
            (folder / "branch-protection.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            protection["required_status_checks"]["contexts"], ["local/exact-tip"]
        )

    def test_missing_default_branch_fails(self) -> None:
        self.respond(
            ["api", f"repos/{REPO}/branches/main"],
            {"message": "Branch not found"},
            returncode=1,
            stderr="gh: Branch not found (HTTP 404)",
        )

        self.assert_failed_with_partial("HTTP 404")

    def test_branch_without_a_protected_flag_fails(self) -> None:
        self.respond(["api", f"repos/{REPO}/branches/main"], {"name": "main"})

        self.assert_failed_with_partial("does not say whether it is protected")

    def test_repeated_issue_standing_in_for_a_missing_one_fails(self) -> None:
        # Issue 5 appears twice and another issue is missing; counts still agree.
        self.totals["issues"] = 3
        self.api(
            f"repos/{REPO}/issues?state=all&per_page=100",
            [
                page({"number": 1, "comments": 1}, {"number": 5, "comments": 0}),
                page({"number": 5, "comments": 0}),
                page({"number": 2, "comments": 0, "pull_request": {}}),
            ],
        )

        self.assert_failed_with_partial("issue list repeats an entry")

    def test_repeated_comment_standing_in_for_a_missing_one_fails(self) -> None:
        # Issue 1 reports two comments and two arrive, but comment 7 twice.
        self.api(
            f"repos/{REPO}/issues?state=all&per_page=100",
            [
                page({"number": 1, "comments": 2}),
                page({"number": 2, "comments": 0, "pull_request": {}}),
            ],
        )
        self.api(
            f"repos/{REPO}/issues/comments?per_page=100",
            [page({"id": 7}), page({"id": 7})],
        )

        self.assert_failed_with_partial("issue comment list repeats an entry")

    def test_repeated_review_standing_in_for_a_missing_one_fails(self) -> None:
        self.review_totals(reviews=2, comments=1, listed=2)
        self.api(
            f"repos/{REPO}/pulls/2/reviews?per_page=100",
            [page({"id": 5}), page({"id": 5})],
        )

        self.assert_failed_with_partial("review list repeats an entry")

    def test_repeated_project_fails(self) -> None:
        self.respond(
            [
                *("project", "list", "--owner", "owner", "--closed"),
                *("--format", "json", "--limit", "1000"),
            ],
            {"projects": [{"number": 3}, {"number": 3}], "totalCount": 2},
        )

        self.assert_failed_with_partial("project list of owner repeats an entry")

    def test_repeated_project_item_fails(self) -> None:
        item = {"id": "a", "content": {"repository": REPO, "number": 1}}
        self.items(3, [item, item])

        self.assert_failed_with_partial("item list of project 3 repeats an entry")

    def test_repeated_project_field_fails(self) -> None:
        field = {"id": "f1", "name": "Status"}
        self.respond(
            [*FIELD_LIST, "--limit", "1000"],
            {"fields": [field, field], "totalCount": 2},
        )

        self.assert_failed_with_partial("field list of project 3 repeats an entry")

    def test_repeated_ruleset_fails(self) -> None:
        self.api(
            f"repos/{REPO}/rulesets?per_page=100", [page({"id": 11}), page({"id": 11})]
        )

        self.assert_failed_with_partial("ruleset list repeats an entry")

    def test_repeated_pull_request_in_graphql_pages_fails(self) -> None:
        pull = {
            "number": 2,
            "reviews": {"totalCount": 0, "nodes": []},
        }
        graphql_page = {"data": {"repository": {"pullRequests": {"nodes": [pull]}}}}
        self.respond(
            [*REVIEW_GRAPHQL, "-f", "owner=owner", "-f", "name=demo"],
            [graphql_page, graphql_page],
        )

        self.assert_failed_with_partial("GraphQL pull request list repeats an entry")

    def test_repeated_review_on_the_first_graphql_page_fails(self) -> None:
        # Both reviews fit on the first page, so no paging runs; REST lists two
        # distinct reviews and every total agrees.
        self.review_totals(reviews=2, comments=1, listed=2, ids=["r1", "r1"])
        self.api(
            f"repos/{REPO}/pulls/2/reviews?per_page=100",
            [page({"id": 5}), page({"id": 6})],
        )

        self.assert_failed_with_partial(
            "GraphQL review list of pull request 2 repeats an entry"
        )

    def test_repeated_review_in_graphql_pages_fails(self) -> None:
        self.review_totals(reviews=2, comments=1)
        self.review_pages([("r1", 1)], [("r1", 0)])

        self.assert_failed_with_partial(
            "GraphQL review list of pull request 2 repeats an entry"
        )

    def test_pull_request_missing_from_graphql_fails(self) -> None:
        # GraphQL drops pull request 2; it has no reviews or review comments in
        # REST either, so every total agrees and only the set comparison fails.
        self.respond(
            [*REVIEW_GRAPHQL, "-f", "owner=owner", "-f", "name=demo"],
            [{"data": {"repository": {"pullRequests": {"nodes": []}}}}],
        )
        self.api(f"repos/{REPO}/pulls/2/reviews?per_page=100", [page()])
        self.api(f"repos/{REPO}/pulls/comments?per_page=100", [page()])

        self.assert_failed_with_partial("GraphQL and REST disagree")

    def test_pull_request_without_a_number_fails_cleanly(self) -> None:
        self.api(f"repos/{REPO}/pulls?state=all&per_page=100", [page({"id": 2})])

        self.assert_failed_with_partial("pull request list has no number")

    def test_record_without_an_identity_fails(self) -> None:
        self.api(f"repos/{REPO}/labels?per_page=100", [page({"name": "bug"})])

        self.assert_failed_with_partial("an entry in the label list has no id")

    def test_pull_request_repeated_in_both_lists_fails(self) -> None:
        self.totals["pullRequests"] = 2
        pull = {"number": 2, "comments": 0, "pull_request": {}}
        self.api(
            f"repos/{REPO}/issues?state=all&per_page=100",
            [page({"number": 1, "comments": 1}, pull), page(pull)],
        )
        self.api(
            f"repos/{REPO}/pulls?state=all&per_page=100",
            [page({"number": 2}), page({"number": 2})],
        )

        self.assert_failed_with_partial("repeats an entry")

    def test_truncated_ruleset_list_fails(self) -> None:
        self.totals["rulesets"] = 2

        self.assert_failed_with_partial("exported 1 rulesets but GitHub reports 2")

    def test_ruleset_detail_failure_fails(self) -> None:
        self.respond(
            ["api", f"repos/{REPO}/rulesets/11"],
            {"message": "Server Error"},
            returncode=1,
            stderr="gh: Server Error (HTTP 500)",
        )

        self.assert_failed_with_partial("HTTP 500")

    def test_destination_through_an_alias_of_an_excluded_checkout_is_refused(
        self,
    ) -> None:
        # Another capitalisation names the same folder on a case-insensitive
        # filesystem; stat stands in for one here, so the case runs everywhere.
        alias = self.root / "CHECKOUT"
        self.dest_root = alias / "backups"
        real_stat = Path.stat
        excluded = self.excluded

        # Keyword arguments pass through untouched: Path.stat takes
        # follow_symlinks only from Python 3.10, and the floor is 3.9.
        def stat_as_case_insensitive(path: Path, **options: bool) -> os.stat_result:
            if path == alias:
                return real_stat(excluded)
            return real_stat(path, **options)

        with (
            mock.patch.object(Path, "stat", stat_as_case_insensitive),
            self.assertRaisesRegex(BACKUP.BackupError, "is inside"),
        ):
            self.run_backup()
        self.assertFalse((self.excluded / "backups").exists())
        self.assertFalse(self.dest_root.exists())

    def test_count_mismatch_fails_and_keeps_the_partial_folder(self) -> None:
        self.totals["issues"] = 2

        self.assert_failed_with_partial("differ from GitHub's")

    def test_remote_ref_added_during_backup_fails(self) -> None:
        wrapper = self.root / "extra_ref_git.py"
        wrapper.write_text(EXTRA_REF_GIT, encoding="utf-8")
        tools = BACKUP.Tools(git=(sys.executable, str(wrapper)), gh=self.tools.gh)

        with self.assertRaisesRegex(BACKUP.BackupError, "late-push"):
            self.run_backup(tools)
        self.assertFalse((self.dest_root / FINAL_NAME).exists())

    def test_push_during_the_tracker_export_fails(self) -> None:
        export = BACKUP.backup_metadata

        def export_then_push(*arguments: object) -> dict[str, int]:
            counts = export(*arguments)
            git("branch", "pushed-meanwhile", "main", cwd=self.remote)
            return counts

        with (
            mock.patch.object(BACKUP, "backup_metadata", export_then_push),
            self.assertRaisesRegex(BACKUP.BackupError, "pushed-meanwhile") as caught,
        ):
            self.run_backup()
        partial = self.dest_root / f"{FINAL_NAME}.partial"
        self.assertIn(f"incomplete backup left at {partial}", str(caught.exception))
        self.assertFalse((self.dest_root / FINAL_NAME).exists())

    def test_push_during_the_final_checks_fails(self) -> None:
        check = BACKUP.check_private

        def check_then_push(staging: Path) -> None:
            check(staging)
            git("branch", "pushed-at-the-end", "main", cwd=self.remote)

        with (
            mock.patch.object(BACKUP, "check_private", check_then_push),
            self.assertRaisesRegex(BACKUP.BackupError, "pushed-at-the-end"),
        ):
            self.run_backup()
        self.assertFalse((self.dest_root / FINAL_NAME).exists())

    def test_inherited_git_dir_cannot_redirect_the_backup(self) -> None:
        other = make_remote(self.root, "other", ("unrelated",))

        with mock.patch.dict(os.environ, {"GIT_DIR": str(other)}):
            folder = self.run_backup()

        heads = git("bundle", "list-heads", str(folder / "repo.bundle"), cwd=self.root)
        self.assertIn("refs/heads/feature", heads)
        self.assertNotIn("refs/heads/unrelated", heads)

    def test_protection_request_failure_fails(self) -> None:
        self.respond(["api", f"repos/{REPO}/branches/main"], {"protected": True})
        self.respond(
            ["api", f"repos/{REPO}/branches/main/protection"],
            {"message": "Upgrade to GitHub Pro"},
            returncode=1,
            stderr="gh: Upgrade to GitHub Pro (HTTP 403)",
        )

        self.assert_failed_with_partial("HTTP 403")

    def test_truncated_project_item_list_fails(self) -> None:
        self.items(4, [{"id": "d", "content": {"repository": "owner/other"}}], total=2)

        self.assert_failed_with_partial("every item of project 4")

    def test_truncated_project_field_list_fails(self) -> None:
        self.respond(
            [*FIELD_LIST, "--limit", "1000"],
            {"fields": [{"id": "f1", "name": "Status"}], "totalCount": 2},
        )

        self.assert_failed_with_partial("every field of project 3")

    def test_existing_backup_folder_is_never_reused(self) -> None:
        self.dest_root.mkdir()
        (self.dest_root / FINAL_NAME).mkdir()

        with self.assertRaisesRegex(BACKUP.BackupError, "refusing to reuse"):
            self.run_backup()
        self.assertFalse((self.dest_root / f"{FINAL_NAME}.partial").exists())

    def test_destination_inside_an_excluded_checkout_is_refused(self) -> None:
        self.dest_root = self.excluded / "backups"

        with self.assertRaisesRegex(BACKUP.BackupError, "is inside"):
            self.run_backup()
        self.assertFalse(self.dest_root.exists())
        self.assertFalse(self.log_path.read_text(encoding="utf-8").count("api"))

    def test_invalid_repo_argument_exits_2(self) -> None:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            status = BACKUP.main(
                ["--dest-root", str(self.dest_root), "--repo", "a/b/c"]
            )

        self.assertEqual(status, 2)
        self.assertIn("OWNER/NAME", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
