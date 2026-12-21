"""Test the close-linked-issues workflow and script against push payloads."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import TypedDict, cast
from unittest import mock

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import close_linked_issues  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / "workflows" / "close-linked-issues.yml"
SCRIPT = Path(close_linked_issues.__file__).resolve()
REPO = "paulnsorensen/skillz-that-grillz"

GH_SHIM = """#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

state = Path(os.environ["GH_SHIM_STATE"])
items = json.loads(state.read_text())
if not items:
    sys.exit(f"unexpected extra gh call: {sys.argv[1:]}")
entry = items.pop(0)
state.write_text(json.dumps(items))
if sys.argv[1:] != entry["argv"]:
    sys.exit(f"unexpected gh call: {sys.argv[1:]} != {entry['argv']}")
print(entry.get("stdout", ""), end="")
if entry.get("stderr"):
    print(entry["stderr"], file=sys.stderr, end="")
sys.exit(entry.get("exit", 0))
"""


class GhCall(TypedDict):
    argv: list[str]
    stdout: str
    stderr: str
    exit: int


def gh_call(argv: list[str], stdout: str = "", stderr: str = "", exit_code: int = 0) -> GhCall:
    return {"argv": argv, "stdout": stdout, "stderr": stderr, "exit": exit_code}


def graphql_call(pr_number: int, nodes: list[dict[str, object]]) -> GhCall:
    owner, name = REPO.split("/", 1)
    payload = {"data": {"repository": {"pullRequest": {"closingIssuesReferences": {"nodes": nodes}}}}}
    return gh_call(
        [
            "api", "graphql",
            "-f", f"query={close_linked_issues.LINKED_ISSUES_QUERY}",
            "-f", f"owner={owner}",
            "-f", f"name={name}",
            "-F", f"number={pr_number}",
        ],
        stdout=json.dumps(payload),
    )


def pulls_call(sha: str, *pages: list[dict[str, object]]) -> GhCall:
    """Return the paginated `commits/{sha}/pulls` call; each page is one JSON array."""
    return gh_call(
        ["api", "--paginate", "--slurp", f"repos/{REPO}/commits/{sha}/pulls?per_page=100"],
        stdout=json.dumps(list(pages)),
    )


def close_calls(number: int, comment: str) -> list[GhCall]:
    """Return the fetch, comment, and close calls for an open issue."""
    return [
        gh_call(["api", f"repos/{REPO}/issues/{number}"], stdout=json.dumps({"number": number, "state": "open"})),
        gh_call(["api", "--method", "POST", f"repos/{REPO}/issues/{number}/comments", "-f", f"body={comment}"]),
        gh_call(["api", "--method", "PATCH", f"repos/{REPO}/issues/{number}",
                 "-f", "state=closed", "-f", "state_reason=completed"]),
    ]


def merged_pr(number: int, sha: str, body: str = "") -> dict[str, object]:
    return {"number": number, "state": "closed", "merged_at": "2026-11-28T10:09:59Z", "merge_commit_sha": sha,
            "base": {"ref": "main"}, "body": body}


# Shapes of real squash commits on `main`: GitHub squash #773 (8bcc3f343) and Mergify
# queue merge #758 (49a9c543e). Both hold the PR body, bot blocks, and a trailer.
GITHUB_SQUASH = """feat(skillz): warn about a weak search before the search budget question (#773)

## What changed

The run warns before it asks the search budget question. Fixes #771.

## Checklist

- [x] Base branch is `main`, not `dist`
- [x] Conventional Commits PR title (`feat:`, `fix:`, `chore:`, `docs:`, ...)

<!-- devin-review-badge-begin -->
<a href="https://app.devin.ai/review"><picture><img alt="Devin Review"></picture></a>
<!-- devin-review-badge-end -->

---------

Co-authored-by: Claude Opus 5.5 <noreply@anthropic.com>
"""
MERGIFY_SQUASH = """feat(skillz)!: report baseline before optional search (#758)

## Why

The user can decide whether to search for a patch. Fixes #756.

<!-- This is an auto-generated comment: release notes by coderabbit.ai -->
## Summary by CodeRabbit
* Fixes #888 in the summary text
<!-- end of auto-generated comment: release notes by coderabbit.ai -->

- [x] No secrets or credentials added

---------

Co-authored-by: Claude Opus 5.5 <noreply@anthropic.com>
"""


class CloseLinkedIssuesParserTest(unittest.TestCase):
    def test_extracts_all_github_closing_keywords_and_formats(self) -> None:
        text = "\n".join([
            "Close #1, closes #2, closed #3.",
            "Fix: #4, FIXES:#5, fixed #6.",
            "Resolve #7, resolves paulnsorensen/skillz-that-grillz#8.",
            "Resolved https://github.com/paulnsorensen/skillz-that-grillz/issues/9.",
            "Fixes https://github.com/PAULNSORENSEN/SKILLZ-THAT-GRILLZ/issues/10#issuecomment-5",
            "Closes #1 again (deduplicated).",
        ])
        self.assertEqual(close_linked_issues.extract_closing_issues(text, REPO), list(range(1, 11)))

    def test_ignores_code_comments_coderabbit_non_closing_and_other_repos(self) -> None:
        text = "\n".join([
            "Ref #101, Part of #102, Related to #103, fixes #104, #105.",
            "Fixes other-org/other-repo#106.",
            "Fixes https://github.com/other-org/other-repo/issues/107.",
            "Fixes https://github.com/paulnsorensen/skillz-that-grillz/issues/108/events.",
            "Inline `Fixes #109` and ``Closes #110`` stay ignored.",
            "<!-- Fixes #111 -->",
            "<!-- This is an auto-generated comment: release notes by coderabbit.ai -->",
            "## Summary by CodeRabbit",
            "* Fixes #112",
            "<!-- end of auto-generated comment: release notes by coderabbit.ai -->",
            "```markdown",
            "Fixes #113",
            "```",
            "~~~text",
            "Resolves #114",
            "~~~",
            "Unfixed #115 and prefix-fix #116.",
        ])
        self.assertEqual(close_linked_issues.extract_closing_issues(text, REPO), [104])

    def _extract(self, text: str) -> list[int]:
        return close_linked_issues.extract_closing_issues(text, REPO)

    def test_stripped_inline_code_and_comments_are_boundaries_not_whitespace(self) -> None:
        self.assertEqual(self._extract("Fix `--help` #123"), [])
        self.assertEqual(self._extract("Fixes <!-- x --> #123"), [])
        self.assertEqual(self._extract("Fixes `x`#123 and Fixes #4"), [4])

    def test_fences_inside_blockquotes_and_lists_and_indented_code_are_stripped(self) -> None:
        self.assertEqual(self._extract("Example:\n\n    Fixes #123\n"), [])
        self.assertEqual(self._extract("Example:\n\n\tFixes #123\n    Closes #124\n"), [])
        self.assertEqual(self._extract("> ~~~\n> Fixes #123\n> ~~~\n"), [])
        self.assertEqual(self._extract("- ```\n  Fixes #123\n  ```\nFixes #5"), [5])
        self.assertEqual(self._extract("Para\n    Fixes #7\n"), [7])

    def test_closing_fence_indented_four_or_more_does_not_close(self) -> None:
        self.assertEqual(self._extract("~~~text\n    ~~~\nFixes #123\n~~~"), [])
        self.assertEqual(self._extract("~~~\nx\n   ~~~\nFixes #8"), [8])

    def test_inline_closer_must_match_opener_run_length(self) -> None:
        self.assertEqual(self._extract("``a ```b` Fixes #123``"), [])
        self.assertEqual(self._extract("`unclosed Fixes #9"), [9])

    def test_escaped_backtick_is_literal_and_spans_stop_at_blank_lines(self) -> None:
        self.assertEqual(self._extract("Use \\` here.\n\nFixes #123\n\nRun `ls`.\n"), [123])
        self.assertEqual(self._extract("`open\n\nFixes #124\n\nclose`"), [124])
        self.assertEqual(self._extract("\\` x `Fixes #1`"), [])

    def test_crlf_line_endings_behave_like_lf(self) -> None:
        self.assertEqual(self._extract("Rename the ` key.\r\n\r\nRun `Fixes #3` locally."), [])
        self.assertEqual(self._extract("Rename the ` key.\n\nRun `Fixes #3` locally."), [])

    def test_inline_span_cannot_cross_a_new_block_start(self) -> None:
        self.assertEqual(self._extract("- rename ` key\n- run `Fixes #3` now"), [])
        self.assertEqual(self._extract("Rename the ` key\n<!-- Use `Fixes #12` to link -->\n"), [])

    def test_removed_fence_keeps_adjacent_paragraphs_separate(self) -> None:
        text = "Rename the ` key.\n~~~sh\nexample\n~~~\nRun `Fixes #123` locally."
        self.assertEqual(self._extract(text), [])

    def test_fence_closer_needs_the_openers_blockquote_depth(self) -> None:
        self.assertEqual(self._extract("```\n> ```\n> Fixes #5\n> ```\n```\n"), [])
        self.assertEqual(self._extract("> ~~~\n> Fixes #1\n> ~~~\nFixes #2"), [2])

    def test_indented_code_with_space_then_tab_is_stripped(self) -> None:
        self.assertEqual(self._extract("Ex:\n\n \tFixes #14"), [])

    def test_comment_markers_inside_inline_code_do_not_hide_text(self) -> None:
        self.assertEqual(self._extract("Use the `<!--` marker. Fixes #5. End with `-->`."), [5])

    def test_hostile_inputs_finish(self) -> None:
        # The hand parser took 6.4 s and 21.6 s on the 64 KB backtick inputs, and
        # markdown-it-py's own inline HTML rule took 204 s on the unclosed comments.
        # No wall-clock assertion: GATE_STEP_SECONDS bounds a hang.
        cases = {
            "quoted backtick lines": "> `a\n" * (64 * 1024 // 5),
            "backtick lines": "`a\n" * (64 * 1024 // 3),
            "spaced dividers": f"{'  '.join('-' * 40)}\n" * 50,
            "unclosed comments": "x <!-- " * (36 * 1024),
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertEqual(self._extract(f"{text}\n\nFixes #7"), [7])

    def test_unclosed_line_start_comment_hides_the_rest(self) -> None:
        self.assertEqual(self._extract("<!-- open\nFixes #8"), [])
        self.assertEqual(self._extract("Fixes #1\n\n<!-- open\n\nFixes #8"), [1])

    def test_quoted_heading_with_one_backtick_does_not_join_the_next_paragraph(self) -> None:
        heading = "> ### The ` character\n"
        self.assertEqual(self._extract(heading + "> Example only: `Fixes #123`"), [])
        self.assertEqual(self._extract(heading + "> Fixes #123. Use `ls`"), [123])

    def test_link_label_is_not_a_reference_but_an_autolink_is(self) -> None:
        foreign = "https://github.com/other/project/issues/42"
        self.assertEqual(self._extract(f"Fixes [#42]({foreign})"), [])
        self.assertEqual(self._extract(f"[Fixes #42]({foreign})"), [])
        self.assertEqual(self._extract(f"Fixes [#42][ref]\n\n[ref]: {foreign}"), [])
        self.assertEqual(self._extract(f"Fixes <{foreign}> and fixes #4"), [4])
        self.assertEqual(self._extract(f"Fixes <https://github.com/{REPO}/issues/9>"), [9])

    def test_explicit_link_to_an_issue_counts_by_its_destination(self) -> None:
        local = f"https://github.com/{REPO}/issues"
        self.assertEqual(self._extract(f"Fixes [#42]({local}/42)"), [42])
        self.assertEqual(self._extract(f"Fixes [the parser bug]({local}/42)"), [42])
        self.assertEqual(self._extract(f"Fixes [#42]({local}/43)"), [43])
        self.assertEqual(self._extract(f"Fixes []({local}/4)2"), [4])
        self.assertEqual(self._extract(f"[Fixes #42]({local}/42)"), [])
        self.assertEqual(self._extract("Fixes [x](#42)"), [])
        self.assertEqual(self._extract(f"Fixes [#42](https://github.com/{REPO}/pull/42)"), [])

    def test_explicit_link_destination_must_be_a_whole_issue_url(self) -> None:
        local = f"https://github.com/{REPO}/issues"
        self.assertEqual(self._extract(f"Fixes [related notes]({local}/42-notes)"), [])
        self.assertEqual(self._extract(f"Fixes [data]({local}/42.json)"), [])
        self.assertEqual(self._extract(f"Fixes [a comment]({local}/42#issuecomment-5)"), [42])
        self.assertEqual(self._extract(f"Fixes [a view]({local}/43?notification=1)"), [43])
        self.assertEqual(self._extract(f"Fixes <{local}/44-notes>"), [])
        self.assertEqual(self._extract(f"Fixes [<{local}/45> Fixes #46](https://github.com/other/project/issues/45)"), [])
        self.assertEqual(self._extract(f"Fixes [notes](https://github.com.example/{REPO}/issues/47) #47"), [])
        self.assertEqual(self._extract(f"Fixes [this issue][ref]\n\n[ref]: {local}/48"), [48])

    def test_coderabbit_markers_inside_code_do_not_expose_code(self) -> None:
        start = "<!-- This is an auto-generated comment: release notes by coderabbit.ai -->"
        end = "<!-- end of auto-generated comment: release notes by coderabbit.ai -->"
        self.assertEqual(self._extract(f"Example: `a {start} b {end} closes #5`"), [])
        self.assertEqual(self._extract(f"para\n\n    code {start} b {end} closes #5"), [])
        self.assertEqual(self._extract(f"{start}\n```text\n{end}\ncloses #5\n```"), [])
        self.assertEqual(self._extract(f"Fixes #1 {start} Fixes #2 {end} Fixes #3"), [1, 3])

    def test_container_indentation_and_comment_blocks_follow_commonmark(self) -> None:
        self.assertEqual(self._extract("<!--\nFixes #123\n### Example\n    -->"), [])
        self.assertEqual(self._extract("1. Context\n   ### Fix\n    Fixes #123"), [123])
        self.assertEqual(self._extract("Use the literal `example\n    ~~~\n    ~~~\nFixes #123` in tests."), [])
        self.assertEqual(self._extract("-     Fixes #123"), [])
        self.assertEqual(self._extract("- Fixes #123"), [123])

    def test_code_span_continues_across_quoted_lines(self) -> None:
        self.assertEqual(self._extract("> Use `the literal text\n> Fixes #123` here."), [])
        self.assertEqual(self._extract("> Use `x\n> Fixes #123` here.\n\nFixes #4"), [4])

    def test_deeper_quote_starts_a_new_block_for_code_spans(self) -> None:
        self.assertEqual(self._extract("Rename ` key\n> Run `Fixes #3` now"), [])

    def test_backtick_inside_html_comment_cannot_open_a_code_span(self) -> None:
        text = "<!-- The ` character is significant -->\nUse `Fixes #123` as an example."
        self.assertEqual(self._extract(text), [])
        self.assertEqual(self._extract("<!-- a ` b -->\nFixes #6"), [6])

    def test_unclosed_inline_comment_is_literal_text(self) -> None:
        self.assertEqual(self._extract("Fixes #8 <!-- open <!-- again"), [8])

    def test_unclosed_fence_ends_with_its_quote_or_list_item(self) -> None:
        self.assertEqual(self._extract("> ~~~sh\n> echo hello\n\nFixes #123"), [123])
        self.assertEqual(self._extract("> ~~~sh\n> Fixes #1\nFixes #2"), [2])
        self.assertEqual(self._extract("- ```\n  echo\n\nFixes #123"), [123])
        self.assertEqual(self._extract("- ```\n  Fixes #1\n\n  Fixes #2\nFixes #3"), [3])

    def test_graphql_node_filter_keeps_only_open_same_repo_int_numbers(self) -> None:
        nodes: list[dict[str, object]] = [
            {"number": 1, "state": "OPEN", "repository": {"nameWithOwner": REPO.upper()}},
            {"number": 2, "state": "CLOSED", "repository": {"nameWithOwner": REPO}},
            {"number": 3, "state": "OPEN", "repository": {"nameWithOwner": "other/repo"}},
            {"number": "4", "state": "OPEN", "repository": {"nameWithOwner": REPO}},
            {"number": True, "state": "OPEN", "repository": {"nameWithOwner": REPO}},
        ]
        data = {"data": {"repository": {"pullRequest": {"closingIssuesReferences": {"nodes": nodes}}}}}
        client = close_linked_issues.GhClient(REPO)
        with mock.patch.object(client, "_json", return_value=data):
            self.assertEqual(client.manually_linked_issues(9), [1])

    def test_head_commit_is_used_when_commits_is_empty(self) -> None:
        event: dict[str, object] = {"commits": [], "head_commit": {"id": "abc", "message": "fix: x"}}
        self.assertEqual(close_linked_issues._push_commits(event), [("abc", "fix: x")])  # pyright: ignore[reportPrivateUsage]


SETUP_UV_PIN = re.compile(r"astral-sh/setup-uv@[0-9a-f]{40}")


def is_setup_uv_commit_pin(uses: object) -> bool:
    return isinstance(uses, str) and SETUP_UV_PIN.fullmatch(uses) is not None


class SetupUvPinFormatTest(unittest.TestCase):
    def test_pin_check_accepts_a_full_commit_hash(self) -> None:
        self.assertTrue(is_setup_uv_commit_pin("astral-sh/setup-uv@" + "0123456789abcdef" * 2 + "01234567"))

    def test_pin_check_rejects_other_references(self) -> None:
        full = "0123456789abcdef" * 2 + "01234567"
        for uses in (
            "astral-sh/setup-uv@v10",
            "astral-sh/setup-uv@" + full[:7],
            "astral-sh/setup-uv@" + full[:39],
            "astral-sh/setup-uv@" + full + "0",
            "astral-sh/setup-uv@" + full.upper(),
            "astral-sh/setup-uv",
            "actions/checkout@" + full,
            "other/astral-sh/setup-uv@" + full,
            None,
        ):
            with self.subTest(uses=uses):
                self.assertFalse(is_setup_uv_commit_pin(uses))


class CloseLinkedIssuesWorkflowTest(unittest.TestCase):
    def test_workflow_targets_main_with_minimal_permissions_and_pinned_checkout(self) -> None:
        workflow = cast(dict[str | bool, object], yaml.safe_load(WORKFLOW.read_text(encoding="utf-8")))
        triggers = cast(dict[str, object], workflow.get("on", workflow.get(True)))
        self.assertEqual(triggers, {"push": {"branches": ["main"]}})
        self.assertEqual(workflow["permissions"], {})
        concurrency = cast(dict[str, object], workflow["concurrency"])
        self.assertEqual(concurrency["group"], "close-linked-issues-${{ github.sha }}")
        self.assertFalse(concurrency["cancel-in-progress"])
        jobs = cast(dict[str, dict[str, object]], workflow["jobs"])
        self.assertEqual(set(jobs), {"close-issues"})
        job = jobs["close-issues"]
        self.assertEqual(job["permissions"], {"contents": "read", "issues": "write", "pull-requests": "read"})
        steps = cast(list[dict[str, object]], job["steps"])
        self.assertEqual(steps[0]["uses"], "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1")
        self.assertTrue(is_setup_uv_commit_pin(steps[1]["uses"]), steps[1]["uses"])
        self.assertEqual(
            steps[2]["run"], "uv run --locked --only-group close-issues python .github/scripts/close_linked_issues.py",
        )

    def _run_script(
        self, event: object, calls: list[GhCall],
    ) -> tuple[subprocess.CompletedProcess[str], list[GhCall]]:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shim = root / "gh"
            _ = shim.write_text(GH_SHIM, encoding="utf-8")
            shim.chmod(0o755)
            state = root / "calls.json"
            _ = state.write_text(json.dumps(calls), encoding="utf-8")
            event_path = root / "event.json"
            _ = event_path.write_text(json.dumps(event), encoding="utf-8")
            env = os.environ | {
                "PATH": f"{root}:{os.environ['PATH']}",
                "GH_SHIM_STATE": str(state),
                "GH_TOKEN": "test-token",
                "GH_REPO": REPO,
                "GITHUB_EVENT_PATH": str(event_path),
            }
            result = subprocess.run([sys.executable, str(SCRIPT)], env=env, capture_output=True, text=True, check=False)
            remaining = cast(list[GhCall], json.loads(state.read_text(encoding="utf-8")))
            return result, remaining

    def _capped_message(self, size: int) -> str:
        """Return a commit message of exactly `size` UTF-8 bytes that fixes #50."""
        head = "fix: big (#9)\n\nFixes #50.\n\n"
        filler = "é" * ((size - len(head)) // 2)  # two bytes each
        message = head + filler + "x" * ((size - len(head)) % 2)
        self.assertEqual(len(message.encode("utf-8")), size)
        return message

    def test_message_over_the_cap_closes_nothing_and_warns(self) -> None:
        sha = "8888888800000000000000000000000000000000"
        message = self._capped_message(close_linked_issues.MAX_MESSAGE_BYTES + 1)
        event: dict[str, object] = {"ref": "refs/heads/main", "commits": [{"id": sha, "message": message}]}
        result, remaining = self._run_script(event, [pulls_call(sha, [])])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"::warning::commit {sha}: message is 262145 bytes", result.stdout)
        self.assertEqual(remaining, [])

    def test_message_at_the_cap_still_closes_its_issue(self) -> None:
        sha = "9999999900000000000000000000000000000000"
        message = self._capped_message(close_linked_issues.MAX_MESSAGE_BYTES)
        event: dict[str, object] = {"ref": "refs/heads/main", "commits": [{"id": sha, "message": message}]}
        result, remaining = self._run_script(event, [
            pulls_call(sha, []),
            *close_calls(50, "Closed by commit `99999999` pushed to `main`."),
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("::warning::", result.stdout)
        self.assertEqual(remaining, [])

    def test_github_squash_message_closes_its_issue(self) -> None:
        sha = "8bcc3f3430000000000000000000000000000000"
        event: dict[str, object] = {"ref": "refs/heads/main", "commits": [{"id": sha, "message": GITHUB_SQUASH}]}
        result, remaining = self._run_script(event, [
            pulls_call(sha, [merged_pr(773, sha)]),
            graphql_call(773, []),
            *close_calls(771, "Closed by #773 (`8bcc3f34`) merged into `main`."),
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(remaining, [])

    def test_push_closes_only_visible_directives_across_markdown_blocks(self) -> None:
        sha = "99999999" + "0" * 32
        comment = "Closed by commit `99999999` pushed to `main`."
        cases = [
            ("comment heading", "<!--\nFixes #123\n### Example\n    -->\nFixes #124", 124),
            ("list heading", "1. Context\n   ### Fix\n    Fixes #123\n\n       Fixes #124", 123),
            ("paragraph code span", "Use `example\n    ~~~\n    ~~~\nFixes #123` in tests. Fixes #124", 124),
            ("indented list item", "-     Fixes #123\n- Fixes #124", 124),
            ("unclosed block comment", "Fixes #124\n<!--\nFixes #123", 124),
            ("unclosed quoted comment", "> <!--\n> Fixes #123\n\nFixes #124", 124),
            ("unclosed inline comment", "Use the literal <!-- opener. Fixes #124", 124),
            ("ordered list continuation", "Use `example\n2. Fixes #123` in tests. Fixes #124", 124),
            ("ordered list interruption", "Use ` as an example.\n1. Fixes #124` in tests.", 124),
            ("ordered list after blank line", "Use ` as an example.\n\n2. Fixes #124` in tests.", 124),
        ]
        for name, markdown, expected_issue in cases:
            with self.subTest(markdown=name):
                message = f"fix: update examples\n\n{markdown}"
                event = {"ref": "refs/heads/main", "commits": [{"id": sha, "message": message}]}
                result, remaining = self._run_script(event, [pulls_call(sha, []), *close_calls(expected_issue, comment)])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, f"closed #{expected_issue}: {comment}\n")
                self.assertEqual(remaining, [])

    def test_quoted_heading_keeps_code_and_real_directives_separate(self) -> None:
        sha = "9999999900000000000000000000000000000000"
        message = (
            "fix: update examples\n\n"
            "> ### Rename the ` key\n"
            "> Example: `Fixes #123`\n\n"
            "> ### Rename the ` flag\n"
            "> Fixes #124. Run `ls` locally."
        )
        event: dict[str, object] = {"ref": "refs/heads/main", "commits": [{"id": sha, "message": message}]}
        result, remaining = self._run_script(event, [
            pulls_call(sha, []),
            *close_calls(124, "Closed by commit `99999999` pushed to `main`."),
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(remaining, [])

    def test_foreign_issue_link_does_not_close_the_local_issue_of_the_same_number(self) -> None:
        sha = "4242424200000000000000000000000000000000"
        message = "fix: follow upstream\n\nFixes [#42](https://github.com/other/project/issues/42). Fixes #43."
        event: dict[str, object] = {"ref": "refs/heads/main", "commits": [{"id": sha, "message": message}]}
        result, remaining = self._run_script(event, [
            pulls_call(sha, []),
            *close_calls(43, "Closed by commit `42424242` pushed to `main`."),
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(remaining, [])

    def test_direct_push_uses_a_local_link_only_after_a_closing_keyword(self) -> None:
        sha = "42434243" + "0" * 32
        url = f"https://github.com/{REPO}/issues"
        message = f"fix: update examples\n\nFixes [#42]({url}/42). See [#43]({url}/43)."
        event = {"ref": "refs/heads/main", "commits": [{"id": sha, "message": message}]}
        comment = "Closed by commit `42434243` pushed to `main`."
        result, remaining = self._run_script(event, [pulls_call(sha, []), *close_calls(42, comment)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"closed #42: {comment}\n")
        self.assertEqual(remaining, [])

    def test_push_writes_only_to_issues_named_by_valid_references(self) -> None:
        sha = "12345678" + "0" * 32
        url = f"https://github.com/{REPO}/issues"
        message = (
            "fix: update examples (#100)\n\n"
            "Fixes [#42](https://github.com/other/project/issues/42).\n"
            "Fixes #43.\n"
            f"Fixes {REPO}#44.\n"
            f"Fixes https://github.com/{REPO}/issues/45.\n"
            f"Fixes [#99](https://github.com/{REPO}/issues/46).\n"
            f"Fixes [related notes]({url}/42-notes).\n"
            f"Fixes [#48]({url}/48.extra).\n"
            f"Fixes [#49]({url}/49%2Fnotes).\n"
            f"Fixes [#50]({url}/50/events).\n"
            f"Fixes [query]({url}/51?view=all).\n"
            f"Fixes [fragment]({url}/52#issuecomment-5).\n"
            f"Fixes <{url}/53-notes>."
        )
        event: dict[str, object] = {"ref": "refs/heads/main", "commits": [{"id": sha, "message": message}]}
        comment = "Closed by #100 (`12345678`) merged into `main`."
        expected = [pulls_call(sha, [merged_pr(100, sha)]), graphql_call(100, [])]
        for number in (43, 44, 45, 46, 51, 52):
            expected.extend(close_calls(number, comment))
        # The backend also serves open issues with numbers from rejected links.
        rejected = [call for number in (42, 48, 49, 50, 53, 99) for call in close_calls(number, comment)]
        calls = [*expected, *rejected]
        responses = {tuple(call["argv"][1:]): call for call in calls}

        def respond(*args: str) -> subprocess.CompletedProcess[str]:
            call = responses[args]
            return subprocess.CompletedProcess(call["argv"], call["exit"], call["stdout"], call["stderr"])

        client = close_linked_issues.GhClient(REPO)
        with mock.patch.object(client, "_run", side_effect=respond) as api, mock.patch("sys.stdout"):
            self.assertEqual(close_linked_issues.process_push(event, REPO, client), 0)
        self.assertEqual(api.call_args_list, [mock.call(*call["argv"][1:]) for call in expected])

    def test_mergify_squash_message_closes_its_issue_and_sidebar_links(self) -> None:
        sha = "49a9c54300000000000000000000000000000000"
        event: dict[str, object] = {"ref": "refs/heads/main", "commits": [{"id": sha, "message": MERGIFY_SQUASH}]}
        sidebar: list[dict[str, object]] = [{"number": 760, "state": "OPEN", "repository": {"nameWithOwner": REPO}}]
        result, remaining = self._run_script(event, [
            pulls_call(sha, [merged_pr(758, sha)]),
            graphql_call(758, sidebar),
            *close_calls(756, "Closed by #758 (`49a9c543`) merged into `main`."),
            *close_calls(760, "Closed by #758 (`49a9c543`) merged into `main`."),
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(remaining, [])

    def test_pr_body_edited_after_merge_does_not_change_targets(self) -> None:
        sha = "49a9c54300000000000000000000000000000000"
        event: dict[str, object] = {"ref": "refs/heads/main", "commits": [{"id": sha, "message": MERGIFY_SQUASH}]}
        edited = merged_pr(758, sha, body="Fixes #900. Closes #901.")
        result, remaining = self._run_script(event, [
            pulls_call(sha, [edited]),
            graphql_call(758, []),
            *close_calls(756, "Closed by #758 (`49a9c543`) merged into `main`."),
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(remaining, [])

    def test_open_and_speculative_prs_on_the_same_commit_are_ignored(self) -> None:
        sha = "49a9c54300000000000000000000000000000000"
        event: dict[str, object] = {"ref": "refs/heads/main", "commits": [{"id": sha, "message": MERGIFY_SQUASH}]}
        speculative: dict[str, object] = {
            "number": 779, "state": "open", "merged_at": None, "merge_commit_sha": sha, "draft": True,
            "title": "merge queue: checking #764 on main", "body": "Fixes #888",
        }
        open_pr: dict[str, object] = {"number": 764, "state": "open", "merged_at": None,
                                      "merge_commit_sha": "f" * 40, "body": "Fixes #889"}
        other_merge = merged_pr(700, "e" * 40, body="Fixes #890")
        result, remaining = self._run_script(event, [
            # Two pages: the merged PR is on the second page, after open PRs.
            pulls_call(sha, [speculative, open_pr], [other_merge, merged_pr(758, sha)]),
            graphql_call(758, []),
            *close_calls(756, "Closed by #758 (`49a9c543`) merged into `main`."),
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(remaining, [])

    def test_push_with_several_commits_handles_each_commit(self) -> None:
        sha1 = "aaaaaaaa00000000000000000000000000000000"
        sha2 = "bbbbbbbb00000000000000000000000000000000"
        sha3 = "cccccccc00000000000000000000000000000000"
        event: dict[str, object] = {
            "ref": "refs/heads/main",
            "commits": [
                {"id": sha1, "message": "fix: one (#801)\n\nFixes #800."},
                {"id": sha2, "message": "fix: direct push\n\nCloses #802."},
                {"id": sha3, "message": "feat: three (#804)\n\nResolves #803."},
            ],
            "head_commit": {"id": sha3, "message": "feat: three (#804)\n\nResolves #803."},
        }
        result, remaining = self._run_script(event, [
            pulls_call(sha1, [merged_pr(801, sha1)]),
            graphql_call(801, []),
            pulls_call(sha2, []),
            pulls_call(sha3, [merged_pr(804, sha3)]),
            graphql_call(804, []),
            *close_calls(800, "Closed by #801 (`aaaaaaaa`) merged into `main`."),
            *close_calls(802, "Closed by commit `bbbbbbbb` pushed to `main`."),
            *close_calls(803, "Closed by #804 (`cccccccc`) merged into `main`."),
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(remaining, [])

    def test_skips_closed_issues_pull_requests_missing_issues_and_reverts(self) -> None:
        sha1 = "1111111100000000000000000000000000000000"
        sha2 = "2222222200000000000000000000000000000000"
        event: dict[str, object] = {
            "ref": "refs/heads/main",
            "commits": [
                {"id": sha1, "message": "fix: direct push\n\nFixes #10, closes #11, resolves #12, fixes #13."},
                {"id": sha2, "message": 'Revert "feat: something (#99)"\n\nFixes #14.'},
            ],
        }
        result, remaining = self._run_script(event, [
            pulls_call(sha1, []),
            pulls_call(sha2, []),
            # #10 is already closed.
            gh_call(["api", f"repos/{REPO}/issues/10"], stdout=json.dumps({"number": 10, "state": "closed"})),
            # #11 is a pull request, not an issue.
            gh_call(["api", f"repos/{REPO}/issues/11"], stdout=json.dumps({"number": 11, "state": "open", "pull_request": {}})),
            # #12 does not exist (404).
            gh_call(["api", f"repos/{REPO}/issues/12"], stderr="gh: Not Found (HTTP 404)\n", exit_code=1),
            # #13 is open and gets closed with commit attribution.
            gh_call(["api", f"repos/{REPO}/issues/13"], stdout=json.dumps({"number": 13, "state": "open"})),
            gh_call(["api", "--method", "POST", f"repos/{REPO}/issues/13/comments",
                     "-f", "body=Closed by commit `11111111` pushed to `main`."]),
            gh_call(["api", "--method", "PATCH", f"repos/{REPO}/issues/13", "-f", "state=closed", "-f", "state_reason=completed"]),
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("issue #12: not found, skipping", result.stderr)
        self.assertEqual(remaining, [])

    def test_ignores_non_main_ref_without_api_calls(self) -> None:
        event: dict[str, object] = {
            "ref": "refs/heads/dist",
            "commits": [{"id": "abcdef1200000000", "message": "dist: main@49a9c543\n\nFixes #756"}],
        }
        result, remaining = self._run_script(event, [])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(remaining, [])

    def test_continues_after_single_issue_error_and_exits_nonzero(self) -> None:
        sha = "3333333300000000000000000000000000000000"
        event: dict[str, object] = {
            "ref": "refs/heads/main",
            "commits": [{"id": sha, "message": "fix: two issues\n\nFixes #20 and fixes #21."}],
        }
        result, remaining = self._run_script(event, [
            pulls_call(sha, []),
            gh_call(["api", f"repos/{REPO}/issues/20"], stdout=json.dumps({"number": 20, "state": "open"})),
            gh_call(["api", "--method", "POST", f"repos/{REPO}/issues/20/comments",
                     "-f", "body=Closed by commit `33333333` pushed to `main`."],
                    stderr="HTTP 500\n", exit_code=1),
            gh_call(["api", f"repos/{REPO}/issues/21"], stdout=json.dumps({"number": 21, "state": "open"})),
            gh_call(["api", "--method", "POST", f"repos/{REPO}/issues/21/comments",
                     "-f", "body=Closed by commit `33333333` pushed to `main`."]),
            gh_call(["api", "--method", "PATCH", f"repos/{REPO}/issues/21", "-f", "state=closed", "-f", "state_reason=completed"]),
        ])
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue #20: comment failed", result.stderr)
        self.assertEqual(remaining, [])

    def test_failed_close_after_comment_exits_nonzero_and_reports_issue(self) -> None:
        sha = "4444444400000000000000000000000000000000"
        event: dict[str, object] = {
            "ref": "refs/heads/main",
            "commits": [{"id": sha, "message": "fix: one issue\n\nFixes #30."}],
        }
        result, remaining = self._run_script(event, [
            pulls_call(sha, []),
            gh_call(["api", f"repos/{REPO}/issues/30"], stdout=json.dumps({"number": 30, "state": "open"})),
            gh_call(["api", "--method", "POST", f"repos/{REPO}/issues/30/comments",
                     "-f", "body=Closed by commit `44444444` pushed to `main`."]),
            gh_call(["api", "--method", "PATCH", f"repos/{REPO}/issues/30", "-f", "state=closed", "-f", "state_reason=completed"],
                    stderr="HTTP 500\n", exit_code=1),
        ])
        self.assertEqual(result.returncode, 1)
        self.assertIn("issue #30: close failed", result.stderr)
        self.assertEqual(remaining, [])

    def _assert_rejected_event(self, event: object) -> None:
        result, remaining = self._run_script(event, [])
        self.assertEqual(result.returncode, 1)
        self.assertIn("close_linked_issues: GITHUB_EVENT_PATH must hold a push event object", result.stderr)
        self.assertEqual(remaining, [])

    def test_rejects_non_object_event(self) -> None:
        self._assert_rejected_event([])

    def test_rejects_event_with_non_string_ref(self) -> None:
        self._assert_rejected_event({"ref": 5})

    def test_gone_issue_is_skipped_like_not_found(self) -> None:
        sha = "5555555500000000000000000000000000000000"
        event: dict[str, object] = {
            "ref": "refs/heads/main",
            "commits": [{"id": sha, "message": "fix: deleted\n\nFixes #40."}],
        }
        result, remaining = self._run_script(event, [
            pulls_call(sha, []),
            gh_call(["api", f"repos/{REPO}/issues/40"], stderr="gh: Gone (HTTP 410)\n", exit_code=1),
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("issue #40: not found, skipping", result.stderr)
        self.assertEqual(remaining, [])

    def test_conventional_revert_commit_closes_nothing(self) -> None:
        sha = "6666666600000000000000000000000000000000"
        event: dict[str, object] = {
            "ref": "refs/heads/main",
            "commits": [{"id": sha, "message": "revert: undo x (#99)\n\nFixes #14."}],
        }
        result, remaining = self._run_script(event, [
            pulls_call(sha, []),
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(remaining, [])

    def test_revert_commit_ignores_message_keywords_but_keeps_sidebar_links(self) -> None:
        sha = "7777777700000000000000000000000000000000"
        event: dict[str, object] = {
            "ref": "refs/heads/main",
            "commits": [{"id": sha, "message": "Revert(core)!: undo y (#77)\n\nfixes #756"}],
        }
        sidebar: list[dict[str, object]] = [{"number": 761, "state": "OPEN", "repository": {"nameWithOwner": REPO}}]
        result, remaining = self._run_script(event, [
            pulls_call(sha, [merged_pr(77, sha, body="fixes #756")]),
            graphql_call(77, sidebar),
            gh_call(["api", f"repos/{REPO}/issues/761"], stdout=json.dumps({"number": 761, "state": "closed"})),
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(remaining, [])

    def _run_without_env(self, *names: str) -> subprocess.CompletedProcess[str]:
        env = {key: value for key, value in os.environ.items() if key not in names}
        return subprocess.run([sys.executable, str(SCRIPT)], env=env, capture_output=True, text=True, check=False)

    def test_main_rejects_missing_repo(self) -> None:
        result = self._run_without_env("GH_REPO", "GITHUB_REPOSITORY")
        self.assertEqual(result.returncode, 1)
        self.assertIn("GH_REPO or GITHUB_REPOSITORY must be owner/repo", result.stderr)

    def test_main_rejects_missing_event_path(self) -> None:
        env = os.environ | {"GH_REPO": REPO}
        _ = env.pop("GITHUB_EVENT_PATH", None)
        result = subprocess.run([sys.executable, str(SCRIPT)], env=env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn("GITHUB_EVENT_PATH is required", result.stderr)


if __name__ == "__main__":
    _ = unittest.main()
