"""audit-facts reads only the frontmatter forms that it supports, and it fails closed on every other form."""
from __future__ import annotations

from pathlib import Path

import pytest
from test_facts import SIDECAR, find, make, run, skill

UNREADABLE = [
    ("escaped double-quoted key", '"ver\\"sion": 1\n'),
    ("escaped single-quoted key", "'foo''bar': 1\n"),
    ("unicode escape in a key", '"h\\u0069de": true\n'),
    ("dotted key", "foo.bar: 1\n"),
    ("numeric key", "123: 1\n"),
    ("explicit key", "? version\n: 1\n"),
    ("no space after the colon", "license:MIT\n"),
]


@pytest.mark.ac("frontmatter-harness-neutral:AC-8")
@pytest.mark.parametrize("front", [case[1] for case in UNREADABLE], ids=[case[0] for case in UNREADABLE])
def test_an_unreadable_top_level_line_fails_the_syntax_check(front: str, tmp_path: Path,
                                                            capsys: pytest.CaptureFixture[str]) -> None:
    checks = run(make(tmp_path, skill(front)), capsys)
    hit = find(checks, "frontmatter.syntax")
    assert (hit["status"], hit["line"]) == ("fail", 4)
    assert [c["id"] for c in checks if c["status"] == "fail"] == ["frontmatter.syntax"]


@pytest.mark.ac("frontmatter-harness-neutral:AC-8")
def test_children_of_an_unreadable_key_do_not_join_the_previous_field(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    text = skill("", description=">\n  Does a demo thing.\nfoo.bar:\n  child: " + "d" * 1100)
    checks = run(make(tmp_path, text), capsys)
    assert find(checks, "description.length")["detail"] == "19 of at most 1024 characters"
    hit = find(checks, "frontmatter.syntax")
    assert (hit["status"], hit["line"]) == ("fail", 5)


@pytest.mark.ac("frontmatter-harness-neutral:AC-8")
def test_supported_forms_pass_the_syntax_check(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    front = ("# a comment\n\"license\": MIT\n'compatibility' : any\nmetadata:\n  author: x\n"
             "allowed-tools:\n- Read\n- Bash\nargument-hint:\n")
    checks = run(make(tmp_path, skill(front)), capsys)
    hit = find(checks, "frontmatter.syntax")
    assert (hit["status"], hit["line"]) == ("pass", None)
    assert [c["id"] for c in checks if c["status"] == "fail"] == []


QUOTED_FLAGS = ['hide: "true"\n', "disable-model-invocation: 'true'\n", "hide: \"true\" # quoted\n"]


@pytest.mark.ac("frontmatter-harness-neutral:AC-9")
@pytest.mark.parametrize("front", QUOTED_FLAGS)
def test_a_quoted_true_is_a_string_and_not_a_user_only_flag(front: str, tmp_path: Path,
                                                           capsys: pytest.CaptureFixture[str]) -> None:
    checks = run(make(tmp_path, skill(front)), capsys)
    assert find(checks, "user-only.canonical-flag")["status"] == "not-applicable"
    assert find(checks, "model-policy.model-invoked")["status"] == "pass"
    assert [c["id"] for c in checks if c["status"] == "fail"] == []


@pytest.mark.ac("frontmatter-harness-neutral:AC-9")
@pytest.mark.parametrize("value", ["true", "True", "TRUE", "true # plain"])
def test_a_plain_true_is_the_user_only_flag(value: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    checks = run(make(tmp_path, skill(f"disable-model-invocation: {value}\n"), {"agents/openai.yaml": SIDECAR}), capsys)
    assert find(checks, "user-only.canonical-flag")["status"] == "pass"


SIDECARS = [
    ("under interface", "interface:\n  allow_implicit_invocation: false\n", "fail", None),
    ("top level", "allow_implicit_invocation: false\n", "fail", None),
    ("nested below policy", "policy:\n  products:\n    allow_implicit_invocation: false\n", "fail", None),
    ("quoted false", "policy:\n  allow_implicit_invocation: 'false'\n", "fail", None),
    ("under policy", "interface:\n  display_name: x\npolicy:\n  allow_implicit_invocation: false\n", "pass", 4),
]


@pytest.mark.ac("frontmatter-harness-neutral:AC-10")
@pytest.mark.parametrize(("sidecar", "status", "line"), [case[1:] for case in SIDECARS], ids=[case[0] for case in SIDECARS])
def test_the_implicit_invocation_flag_counts_only_as_a_child_of_policy(
        sidecar: str, status: str, line: int | None, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    checks = run(make(tmp_path, skill("disable-model-invocation: true\n"), {"agents/openai.yaml": sidecar}), capsys)
    hit = find(checks, "sidecar.implicit-invocation-off")
    assert (hit["status"], hit["line"]) == (status, line)


@pytest.mark.ac("frontmatter-harness-neutral:AC-11")
def test_the_user_only_model_policy_reports_the_flag_that_applies(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    checks = run(make(tmp_path, skill("disable-model-invocation: false\nhide: true\n")), capsys)
    hit = find(checks, "model-policy.user-only")
    assert (hit["status"], hit["line"]) == ("pass", 5)


@pytest.mark.ac("frontmatter-harness-neutral:AC-6")
def test_omp_hide_with_the_canonical_flag_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    text = skill("hide: true\ndisable-model-invocation: true\n")
    checks = run(make(tmp_path, text, {"agents/openai.yaml": SIDECAR}), capsys)
    hit = find(checks, "user-only.canonical-flag")
    assert (hit["status"], hit["line"]) == ("pass", 5)
    assert [c["id"] for c in checks if c["status"] == "fail"] == []
