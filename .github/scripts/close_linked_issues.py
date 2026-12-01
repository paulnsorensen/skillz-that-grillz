#!/usr/bin/env python3
"""Close same-repo issues that commits pushed to `main` reference.

GitHub auto-closes issues only on merges into the default branch (`dist`).
This script runs on pushes to `main`, including GitHub and Mergify squash
merges. The pushed commit message is the closing authority: its GitHub
closing keywords name the issues to close. The merged pull request whose
`merge_commit_sha` is the pushed commit adds its Development sidebar links.
The script never reads a pull request body, so a body edit after the merge
cannot change what closes.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import cast

from markdown_it import MarkdownIt
from markdown_it.common.html_re import HTML_OPEN_CLOSE_TAG_STR
from markdown_it.rules_inline import StateInline

MAX_MESSAGE_BYTES = 256 * 1024
BOUNDARY = "\x00"
# Inline HTML that ends at its first closer (CommonMark 0.31.2): opener, closer,
# and the offset where the closer search starts (`<!-->` is a whole comment).
HTML_SPANS = (("<!--", "-->", 2), ("<![CDATA[", "]]>", 9), ("<?", "?>", 2))
HTML_DECLARATION = re.compile(r"<![A-Za-z]")
HTML_TAG = re.compile(HTML_OPEN_CLOSE_TAG_STR.removeprefix("^"))
CODERABBIT_START = re.compile(
    r"<!--\s*This is an auto-generated comment:\s*release notes by coderabbit\.ai\s*-->", re.IGNORECASE,
)
CODERABBIT_END = re.compile(
    r"<!--\s*end of auto-generated comment:\s*release notes by coderabbit\.ai\s*-->", re.IGNORECASE,
)
CONVENTIONAL_REVERT = re.compile(r"revert(\([^)]*\))?!?:", re.IGNORECASE)
ISSUE_URL = r"https://github\.com/(?P<url_repo>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/issues/(?P<url_num>\d+)(?![A-Za-z0-9_/])"
# A link destination is a whole URL, so only its end, a query, or a fragment may follow the number.
LINKED_ISSUE_URL = re.compile(ISSUE_URL + r"(?=[?#]|\Z)", re.IGNORECASE)
CLOSING_KEYWORD = re.compile(
    r"(?<![A-Za-z0-9_-])"
    + r"(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)"
    + r"(?::[ \t]*|[ \t]+)"
    + r"(?:"
    + r"#(?P<local>\d+)"
    + r"|(?P<full_repo>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#(?P<full_num>\d+)"
    + r"|" + ISSUE_URL
    + r")"
    + r"(?![0-9A-Za-z_])",
    re.IGNORECASE,
)
LINKED_ISSUES_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      closingIssuesReferences(first: 50) {
        nodes {
          number
          state
          repository { nameWithOwner }
        }
      }
    }
  }
}
""".strip()


class GhError(RuntimeError):
    """Raised when a `gh api` request fails."""


def _next_closer(state: StateInline, closer: str, start: int) -> int:
    """Return the first index of `closer` at or after `start` in the inline source, or -1.

    Each answer is cached, so many openers without a closer cost one scan.
    """
    cache = cast(dict[tuple[str, str], tuple[int, int]], state.env.setdefault("close_linked_issues.closers", {}))
    key = (state.src, closer)
    cached = cache.get(key)
    if cached is not None and cached[0] <= start and (cached[1] == -1 or cached[1] >= start):
        return cached[1]
    index = state.src.find(closer, start)
    cache[key] = (start, index)
    return index


def _html_inline(state: StateInline, silent: bool) -> bool:
    """Match inline HTML like markdown-it's `html_inline` rule, in linear time.

    The library rule rescans to the end of the paragraph for each `<!--`,
    `<?`, `<!X`, or `<![CDATA[` opener without a closer. That is quadratic.
    """
    src, pos = state.src, state.pos
    if src[pos] != "<" or pos + 2 >= state.posMax:
        return False
    end = -1
    span = next((item for item in HTML_SPANS if src.startswith(item[0], pos)), None)
    if span is None and HTML_DECLARATION.match(src, pos):
        span = ("<!", ">", 2)
    if span is not None:
        index = _next_closer(state, span[1], pos + span[2])
        end = -1 if index == -1 else index + len(span[1])
    elif (tag := HTML_TAG.match(src, pos)) is not None:
        end = tag.end()
    if end == -1:
        return False
    if not silent:
        token = state.push("html_inline", "", 0)
        token.content = src[pos:end]
    state.pos = end
    return True


MARKDOWN = MarkdownIt("commonmark")
MARKDOWN.inline.ruler.at("html_inline", _html_inline)


def _in_coderabbit_block(html: str, inside: bool) -> bool:
    """Return whether a CodeRabbit release-notes block is open after the HTML in `html`."""
    index = 0
    while (marker := (CODERABBIT_END if inside else CODERABBIT_START).search(html, index)) is not None:
        inside = not inside
        index = marker.end()
    return inside


def strip_ignored_markdown(text: str) -> str:
    """Return the prose of a CommonMark message without code, HTML, or CodeRabbit blocks.

    Only the text of inline content stays. Fenced code, indented code, and
    HTML blocks hold no inline content, so they drop out. Code spans, inline
    HTML, images, and link labels become a NUL boundary so a keyword and its
    number cannot join across them. A label does not name the target of its
    link, so a link to an issue URL gives that URL in place of its label. An
    autolink shows its own URL, so its text stays. Each block ends with a
    newline. Text between CodeRabbit release-notes markers drops out; a start
    marker without an end hides the rest.
    """
    parts: list[str] = []
    in_coderabbit = False
    for block in MARKDOWN.parse(text):
        if block.type == "html_block":
            in_coderabbit = _in_coderabbit_block(block.content, in_coderabbit)
        if block.type != "inline":
            continue
        in_link = False
        for child in block.children or []:
            if child.type == "html_inline":
                in_coderabbit = _in_coderabbit_block(child.content, in_coderabbit)
            elif child.type in ("link_open", "link_close"):
                in_link = child.type == "link_open" and child.markup != "autolink"
                issue = LINKED_ISSUE_URL.match(str(child.attrGet("href") or "")) if in_link else None
                if issue is not None and not in_coderabbit:
                    parts.append(issue.group(0))
            if in_coderabbit or in_link or child.type in ("code_inline", "html_inline", "image"):
                parts.append(BOUNDARY)
            elif child.type == "text":
                parts.append(child.content)
            elif child.type in ("softbreak", "hardbreak"):
                parts.append("\n")
        parts.append("\n")
    return "".join(parts)


def extract_closing_issues(text: str, repo: str) -> list[int]:
    """Return unique same-repo issue numbers referenced by GitHub closing keywords."""
    cleaned = strip_ignored_markdown(text)
    target = repo.lower()
    found: dict[int, None] = {}
    for match in CLOSING_KEYWORD.finditer(cleaned):
        local = match.group("local")
        if local is not None:
            found[int(local)] = None
            continue
        full_repo = match.group("full_repo")
        full_num = match.group("full_num")
        if full_repo is not None and full_num is not None:
            if full_repo.lower() == target:
                found[int(full_num)] = None
            continue
        url_repo = match.group("url_repo")
        url_num = match.group("url_num")
        if url_repo is not None and url_num is not None and url_repo.lower() == target:
            found[int(url_num)] = None
    return list(found)


def is_revert_commit(message: str) -> bool:
    """Return True for a git revert subject or a Conventional Commit `revert:` subject."""
    first_line = message.splitlines()[0] if message else ""
    return first_line.startswith('Revert "') or CONVENTIONAL_REVERT.match(first_line) is not None


def _as_dict(value: object) -> dict[str, object]:
    return cast(dict[str, object], value) if isinstance(value, dict) else {}


def _as_list(value: object) -> list[object]:
    return cast(list[object], value) if isinstance(value, list) else []


class GhClient:
    """Minimal wrapper around `gh api` for issue closing."""

    def __init__(self, repo: str) -> None:
        self.repo: str = repo
        self.owner: str
        self.name: str
        self.owner, self.name = repo.split("/", 1)

    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["gh", "api", *args], capture_output=True, text=True, check=False)

    def _json(self, *args: str) -> object:
        result = self._run(*args)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            raise GhError(f"gh api {' '.join(args)} failed: {detail}")
        return cast(object, json.loads(result.stdout))

    def merged_pr(self, sha: str) -> int | None:
        """Return the number of the merged pull request whose merge commit is `sha`.

        The endpoint also lists open and speculative merge-queue pull requests
        that contain `sha`. Only a merged pull request with `merge_commit_sha`
        equal to `sha` counts.
        """
        pages = self._json("--paginate", "--slurp", f"repos/{self.repo}/commits/{sha}/pulls?per_page=100")
        for page in _as_list(pages):
            for item in _as_list(page):
                pr = _as_dict(item)
                number = pr.get("number")
                if pr.get("merged_at") and pr.get("merge_commit_sha") == sha and type(number) is int:
                    return number
        return None

    def manually_linked_issues(self, pr_number: int) -> list[int]:
        """Return open same-repo issues linked in the PR Development sidebar."""
        data = self._json(
            "graphql",
            "-f", f"query={LINKED_ISSUES_QUERY}",
            "-f", f"owner={self.owner}",
            "-f", f"name={self.name}",
            "-F", f"number={pr_number}",
        )
        root = _as_dict(data)
        pr_node = _as_dict(_as_dict(_as_dict(root.get("data")).get("repository")).get("pullRequest"))
        nodes = _as_list(_as_dict(pr_node.get("closingIssuesReferences")).get("nodes"))
        issues: list[int] = []
        for raw in nodes:
            node = _as_dict(raw)
            node_repo = _as_dict(node.get("repository")).get("nameWithOwner")
            number = node.get("number")
            if (
                node.get("state") == "OPEN"
                and isinstance(node_repo, str)
                and node_repo.lower() == self.repo.lower()
                and type(number) is int
            ):
                issues.append(number)
        return issues

    def fetch_issue(self, number: int) -> dict[str, object] | None:
        """Fetch an issue by number, or return None on HTTP 404 or 410 (deleted)."""
        result = self._run(f"repos/{self.repo}/issues/{number}")
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            if any(marker in detail for marker in ("HTTP 404", "Not Found", "HTTP 410", "Gone")):
                return None
            raise GhError(f"issue #{number}: lookup failed: {detail}")
        return _as_dict(cast(object, json.loads(result.stdout)))

    def close_issue(self, number: int, comment: str) -> None:
        """Add a linking comment, then close the issue as completed.

        A failed close leaves the issue open, so a rerun finishes the job.
        The rerun can post the comment a second time.
        """
        comment_res = self._run(
            "--method", "POST",
            f"repos/{self.repo}/issues/{number}/comments",
            "-f", f"body={comment}",
        )
        if comment_res.returncode != 0:
            detail = (comment_res.stderr or comment_res.stdout).strip()
            raise GhError(f"issue #{number}: comment failed: {detail}")
        close_res = self._run(
            "--method", "PATCH",
            f"repos/{self.repo}/issues/{number}",
            "-f", "state=closed",
            "-f", "state_reason=completed",
        )
        if close_res.returncode != 0:
            detail = (close_res.stderr or close_res.stdout).strip()
            raise GhError(f"issue #{number}: close failed: {detail}")


def _push_commits(event: dict[str, object]) -> list[tuple[str, str]]:
    raw_commits = _as_list(event.get("commits"))
    head_commit = _as_dict(event.get("head_commit"))
    commits: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw in raw_commits:
        item = _as_dict(raw)
        sha = item.get("id")
        message = item.get("message")
        if isinstance(sha, str) and sha and sha not in seen:
            seen.add(sha)
            commits.append((sha, message if isinstance(message, str) else ""))
    head_sha = head_commit.get("id")
    if isinstance(head_sha, str) and head_sha and head_sha not in seen:
        head_msg = head_commit.get("message")
        commits.append((head_sha, head_msg if isinstance(head_msg, str) else ""))
    return commits


def _message_issues(sha: str, message: str, repo: str) -> list[int]:
    """Return the closing issues in `message`, or none when it is over the size cap."""
    size = len(message.encode("utf-8", "surrogatepass"))
    if size > MAX_MESSAGE_BYTES:
        print(
            f"::warning::commit {sha}: message is {size} bytes, over the {MAX_MESSAGE_BYTES}-byte cap;"
            + " no issues closed from it"
        )
        return []
    return extract_closing_issues(message, repo)


def collect_targets(
    event: dict[str, object], repo: str, client: GhClient,
) -> tuple[dict[int, tuple[int | None, str]], list[str]]:
    """Collect issue numbers to close and any lookup errors from a push event."""
    if event.get("ref") != "refs/heads/main":
        return {}, []
    targets: dict[int, tuple[int | None, str]] = {}
    errors: list[str] = []
    for sha, message in _push_commits(event):
        pr_number: int | None = None
        try:
            pr_number = client.merged_pr(sha)
        except GhError as error:
            errors.append(str(error))
        issues = [] if is_revert_commit(message) else _message_issues(sha, message, repo)
        if pr_number is not None:
            try:
                issues.extend(client.manually_linked_issues(pr_number))
            except GhError as error:
                errors.append(str(error))
        for issue_num in issues:
            if issue_num != pr_number:
                _ = targets.setdefault(issue_num, (pr_number, sha[:8]))
    return targets, errors


def process_push(event: dict[str, object], repo: str, client: GhClient) -> int:
    """Close each open same-repo issue linked to a push on `main`. Return 0 or 1."""
    targets, errors = collect_targets(event, repo, client)
    failed = 1 if errors else 0
    for message in errors:
        print(message, file=sys.stderr)
    for number, (pr_number, short_sha) in sorted(targets.items()):
        try:
            issue = client.fetch_issue(number)
        except GhError as error:
            print(error, file=sys.stderr)
            failed = 1
            continue
        if issue is None:
            print(f"issue #{number}: not found, skipping", file=sys.stderr)
            continue
        if "pull_request" in issue:
            continue
        if issue.get("state") != "open":
            continue
        comment = (
            f"Closed by #{pr_number} (`{short_sha}`) merged into `main`."
            if pr_number is not None
            else f"Closed by commit `{short_sha}` pushed to `main`."
        )
        try:
            client.close_issue(number, comment)
            print(f"closed #{number}: {comment}")
        except GhError as error:
            print(error, file=sys.stderr)
            failed = 1
    return failed


def _load_event(event_path: str) -> dict[str, object] | None:
    """Return the push event object, or None when the file is not one."""
    try:
        data = cast(object, json.loads(Path(event_path).read_text(encoding="utf-8")))
    except (ValueError, OSError):
        return None
    if not isinstance(data, dict):
        return None
    event = cast(dict[str, object], data)
    return event if isinstance(event.get("ref"), str) else None


def main() -> int:
    repo = os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY", "")
    event_path = os.environ.get("GITHUB_EVENT_PATH", "")
    if not repo or "/" not in repo:
        print("close_linked_issues: GH_REPO or GITHUB_REPOSITORY must be owner/repo", file=sys.stderr)
        return 1
    if not event_path:
        print("close_linked_issues: GITHUB_EVENT_PATH is required", file=sys.stderr)
        return 1
    event = _load_event(event_path)
    if event is None:
        print("close_linked_issues: GITHUB_EVENT_PATH must hold a push event object", file=sys.stderr)
        return 1
    return process_push(event, repo, GhClient(repo))


if __name__ == "__main__":
    sys.exit(main())
