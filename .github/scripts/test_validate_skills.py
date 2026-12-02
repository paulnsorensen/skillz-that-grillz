#!/usr/bin/env python3
"""Unit tests for validate_skills.py."""
from __future__ import annotations

import io
import os
import re
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import cast

import pytest
from skillz_experiments._facts import ALLOWED_KEYS as FACTS_KEYS
from skillz_experiments._facts import audit_facts
from typing_extensions import override

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import validate_skills  # noqa: E402

LAYOUT = SCRIPT_DIR.parents[1] / "skills/skillz/references/harness-layout.md"


def matrix_keys() -> set[str]:
    """Return the frontmatter keys that the first column of the harness-layout matrix lists."""
    matrix = re.search(r"^## Frontmatter matrix.*?(?=^## )", LAYOUT.read_text(encoding="utf-8"), re.M | re.S)
    assert matrix is not None
    keys: set[str] = set()
    for row in [line for line in matrix[0].splitlines() if line.startswith("|")][2:]:
        spans: list[str] = re.findall(r"`([^`]+)`", row.strip("|").split("|")[0])
        keys |= {span.split(":")[0].split(" ")[0] for span in spans if not span.startswith("$")}
    return keys

VALID_BODY = """---
name: {name}
description: a test skill
license: MIT
---

body
"""


class ValidateSkillsTest(unittest.TestCase):
    # unittest assigns these in setUp before it calls each test.
    _cwd: Path  # pyright: ignore[reportUninitializedInstanceVariable]
    tmpdir: Path  # pyright: ignore[reportUninitializedInstanceVariable]

    @override
    def setUp(self) -> None:
        self._cwd = Path.cwd()
        self.tmpdir = Path(tempfile.mkdtemp(prefix="validate-skills-"))
        self.addCleanup(self._restore)
        os.chdir(self.tmpdir)

    def _restore(self) -> None:
        os.chdir(self._cwd)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _write(self, rel: str, content: str) -> None:
        path = self.tmpdir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text(content, encoding="utf-8")

    def _write_skill(self, name: str, parent: str = "skills") -> None:
        self._write(f"{parent}/{name}/SKILL.md", VALID_BODY.format(name=name))

    def _run(self) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = validate_skills.main()
        return rc, out.getvalue(), err.getvalue()

    def test_valid_skill_passes(self) -> None:
        self._write_skill("foo")
        rc, out, _ = self._run()
        self.assertEqual(rc, 0)
        self.assertIn("validated 1", out)

    def test_no_skills_at_all_fails(self) -> None:
        # No skills/ and no .agents/skills/ — nothing to validate is an error,
        # not a silent pass.
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("no SKILL.md files found", err)

    def test_empty_skills_dir_fails(self) -> None:
        (self.tmpdir / "skills").mkdir()
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("no SKILL.md files found", err)

    def test_skills_dir_absent_but_agents_skills_present_passes(self) -> None:
        # A repo with only repo-local skills under .agents/skills/ (no
        # published skills/ tree) still validates.
        self._write_skill("foo", parent=".agents/skills")
        rc, out, _ = self._run()
        self.assertEqual(rc, 0)
        self.assertIn("validated 1", out)

    def test_agents_skills_name_mismatch_fails(self) -> None:
        # .agents/skills/<name>/SKILL.md is validated exactly like a
        # published skill — a name/directory mismatch still fails.
        self._write(".agents/skills/foo/SKILL.md", VALID_BODY.format(name="bar"))
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("does not match parent directory", err)

    def test_stray_outside_skills_fails(self) -> None:
        # Guard against a copy-pasted plugin tree silently passing validation.
        self._write_skill("foo")
        self._write_skill("bar", parent="plugins/other-plugin/skills")
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("plugins/other-plugin/skills/bar/SKILL.md", err)
        self.assertIn("not at the documented path", err)

    def test_nested_subskill_fails(self) -> None:
        self._write("skills/foo/bar/SKILL.md", VALID_BODY.format(name="bar"))
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("nested sub-skills are not supported", err)

    def test_hidden_dirs_skipped(self) -> None:
        # .agents/skills/ is the one hidden root that IS validated; every
        # other dot-prefixed directory stays excluded.
        self._write_skill("foo")
        self._write_skill("bar", parent=".agents/skills")
        self._write(".github/SKILL.md", VALID_BODY.format(name="github"))
        self._write(".cache/plugins/x/skills/y/SKILL.md", VALID_BODY.format(name="y"))
        self._write(".claude/skills/z/SKILL.md", VALID_BODY.format(name="z"))
        rc, out, _ = self._run()
        self.assertEqual(rc, 0)
        self.assertIn("validated 2", out)

    def test_missing_frontmatter(self) -> None:
        self._write("skills/foo/SKILL.md", "no frontmatter here\n")
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("missing or malformed YAML frontmatter", err)

    def test_invalid_yaml(self) -> None:
        # Unterminated quoted string -> YAMLError.
        self._write(
            "skills/foo/SKILL.md",
            '---\nname: foo\ndescription: "unterminated\n---\n',
        )
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("invalid YAML frontmatter", err)

    def test_frontmatter_not_a_mapping(self) -> None:
        self._write(
            "skills/foo/SKILL.md",
            "---\n- just\n- a\n- list\n---\n",
        )
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("must be a YAML mapping", err)

    def test_name_dir_mismatch(self) -> None:
        self._write("skills/foo/SKILL.md", VALID_BODY.format(name="bar"))
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("does not match parent directory", err)

    def test_invalid_kebab_case(self) -> None:
        self._write("skills/Foo_Bar/SKILL.md", VALID_BODY.format(name="Foo_Bar"))
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("not kebab-case", err)

    def test_missing_description(self) -> None:
        self._write("skills/foo/SKILL.md", "---\nname: foo\n---\n\nbody\n")
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("missing required key 'description'", err)

    def test_disallowed_keys(self) -> None:
        self._write(
            "skills/foo/SKILL.md",
            "---\nname: foo\ndescription: x\nbogus: 1\n---\n",
        )
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("disallowed frontmatter keys", err)
        self.assertIn("bogus", err)

    def test_mixed_frontmatter_keys_fail_without_crash(self) -> None:
        self._write(
            "skills/foo/SKILL.md",
            "---\nname: foo\ndescription: x\nbogus: 1\ntrue: 2\n---\n",
        )
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("disallowed frontmatter keys", err)
        self.assertIn("bogus", err)
        self.assertIn("True", err)

    def test_description_at_limit_passes(self) -> None:
        desc = "a" * validate_skills.DESCRIPTION_MAX_LEN
        self._write(
            "skills/foo/SKILL.md",
            f"---\nname: foo\ndescription: {desc}\n---\n",
        )
        rc, out, _ = self._run()
        self.assertEqual(rc, 0)
        self.assertIn("validated 1", out)

    def test_description_over_limit_fails(self) -> None:
        desc = "a" * (validate_skills.DESCRIPTION_MAX_LEN + 1)
        self._write(
            "skills/foo/SKILL.md",
            f"---\nname: foo\ndescription: {desc}\n---\n",
        )
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("'description' is 1025 characters", err)
        self.assertIn("Codex limit", err)

    def test_allowed_optional_keys_pass(self) -> None:
        self._write(
            "skills/foo/SKILL.md",
            "---\nname: foo\ndescription: x\nlicense: MIT\nallowed-tools: Read,Write\n---\n",
        )
        rc, out, _ = self._run()
        self.assertEqual(rc, 0)
        self.assertIn("validated 1", out)

    def test_model_and_effort_pass(self) -> None:
        self._write(
            "skills/foo/SKILL.md",
            "---\nname: foo\ndescription: x\nmodel: sonnet\neffort: medium\n---\n",
        )
        rc, out, err = self._run()
        self.assertEqual(rc, 0, err)
        self.assertIn("validated 1", out)


class AllowedKeysTest(unittest.TestCase):
    """Both frontmatter validators accept exactly the keys that the harness-layout matrix lists."""

    def _verdicts(self, key: str, value: str | None = "x") -> tuple[list[str], dict[str, str]]:
        """Return the CI errors and the status of each audit-facts check for one extra frontmatter line.

        The line is `key: value`, or the bare `key` text when `value` is None. A required key keeps its valid value.
        """
        fields = {"name": "foo", "description": "x"}
        extra = key if value is None else f"{key}: {fields.get(key, value)}"
        lines = [f"{name}: {fields[name]}" for name in fields if name != key] + [extra]
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / "skills/foo"
            package.mkdir(parents=True)
            _ = (package / "SKILL.md").write_text("---\n" + "\n".join(lines) + "\n---\n", encoding="utf-8")
            errors = validate_skills.validate_frontmatter(package / "SKILL.md")
            checks = cast(list[dict[str, object]], audit_facts(package)["checks"])
            return errors, {str(c["id"]): str(c["status"]) for c in checks}

    @pytest.mark.ac("frontmatter-harness-neutral:AC-1")
    def test_both_validators_equal_the_matrix(self) -> None:
        self.assertEqual(set(validate_skills.ALLOWED_KEYS), matrix_keys())
        self.assertEqual(set(FACTS_KEYS), matrix_keys())

    @pytest.mark.ac("frontmatter-harness-neutral:AC-2")
    def test_every_matrix_key_passes_both_validators(self) -> None:
        for key in sorted(matrix_keys()):
            with self.subTest(key=key):
                errors, facts = self._verdicts(key)
                self.assertEqual(errors, [])
                self.assertEqual((facts["frontmatter.known-keys"], facts["frontmatter.syntax"]), ("pass", "pass"))

    @pytest.mark.ac("frontmatter-harness-neutral:AC-3")
    def test_a_key_outside_the_matrix_fails_both_validators(self) -> None:
        for key in ("invented", "version"):
            with self.subTest(key=key):
                self.assertNotIn(key, matrix_keys())
                errors, facts = self._verdicts(key)
                self.assertEqual(len(errors), 1)
                self.assertTrue(errors[0].endswith(f"disallowed frontmatter keys: ['{key}']"), errors)
                self.assertEqual(facts["frontmatter.known-keys"], "fail")

    @pytest.mark.ac("frontmatter-harness-neutral:AC-7")
    def test_a_quoted_key_reads_as_its_bare_key_in_both_validators(self) -> None:
        for key in ('"version"', "'version'"):
            with self.subTest(key=key):
                errors, facts = self._verdicts(key)
                self.assertEqual(len(errors), 1)
                self.assertIn("disallowed frontmatter keys: ['version']", errors[0])
                self.assertEqual(facts["frontmatter.known-keys"], "fail")
        for key in ('"hide"', "'hide'"):
            with self.subTest(key=key):
                # `true` makes the read key observable: a dropped key leaves the skill model-invoked.
                errors, facts = self._verdicts(key, "true")
                self.assertEqual(errors, [])
                self.assertEqual(facts["frontmatter.known-keys"], "pass")
                self.assertEqual(facts["user-only.canonical-flag"], "fail")

    @pytest.mark.ac("frontmatter-harness-neutral:AC-8")
    def test_a_line_that_is_not_a_supported_key_fails_both_validators(self) -> None:
        for key, value in (("foo.bar", "x"), ("123", "x"), ('"ver\\"sion"', "x"), ("'foo''bar'", "x"),
                           ("license:MIT", None), ("? version", None)):
            with self.subTest(key=key):
                errors, facts = self._verdicts(key, value)
                self.assertEqual(len(errors), 1)
                self.assertEqual(facts["frontmatter.syntax"], "fail")


BODY_SKILL = """---
name: {name}
description: a test skill
---

{body}
"""


class ValidateBodyTest(unittest.TestCase):
    """Cover the body-portability gate (validate_skills.validate_body).

    Curd 3 added validate_body() to flag Claude-only tool names and
    harness-coupled CLI fragments baked into a skill BODY as instruction
    logic — they silently no-op on Codex / opencode. The gate is scope-aware:
    a token is allowed only under an explicitly Claude-Code-scoped heading (or
    on a line carrying the same explicit label), and the `/plugin` matcher
    must not fire on documentation paths like `/plugin-dev` or
    `/reference/plugins/`. These tests lock that contract — without them a
    regression that drops the gate, broadens it to false-positive on doc
    paths, or loses the scope exemption would pass CI silently.
    """

    def _body_errors(self, body: str, name: str = "foo") -> list[str]:
        path = Path("skills") / name / "SKILL.md"
        with tempfile.TemporaryDirectory() as tmp:
            full = Path(tmp) / path
            full.parent.mkdir(parents=True, exist_ok=True)
            _ = full.write_text(BODY_SKILL.format(name=name, body=body), encoding="utf-8")
            return validate_skills.validate_body(full)

    def test_body_violation_fails(self) -> None:
        # Each Claude-coupled token in unscoped body logic must be flagged.
        cases = {
            "Ask via AskUserQuestion to confirm.": "AskUserQuestion",
            "Track steps with TodoWrite.": "TodoWrite",
            "Run claude mcp add context7 to wire it.": "claude mcp add",
            "Then run /plugin to install.": "/plugin",
        }
        for body, label in cases.items():
            with self.subTest(token=label):
                errors = self._body_errors(body)
                self.assertEqual(
                    len(errors), 1, f"{label!r} body should yield exactly one error, got {errors}"
                )
                self.assertIn("harness-neutral", errors[0])
                self.assertIn(label, errors[0])

    def test_per_harness_scoped_heading_passes(self) -> None:
        # A token under an explicitly Claude-Code-scoped heading is deliberate.
        body = (
            "Default portable instructions here.\n\n"
            "## Claude Code only\n\n"
            "Ask via AskUserQuestion and track with TodoWrite.\n"
        )
        self.assertEqual(self._body_errors(body), [])

    def test_per_harness_scoped_inline_passes(self) -> None:
        # The exemption also applies when the offending line itself carries the
        # explicit Claude-Code label, not only via a preceding heading.
        body = "On Claude Code, ask via AskUserQuestion; elsewhere ask in plain text.\n"
        self.assertEqual(self._body_errors(body), [])

    def test_inline_scope_lead_in_list_item_passes(self) -> None:
        # A bulleted per-harness clause is a legitimate lead-in too — the
        # leading "- " must not defeat the inline-scope exemption.
        body = "- On Claude Code, track steps with TodoWrite.\n"
        self.assertEqual(self._body_errors(body), [])

    def test_incidental_claude_code_substring_does_not_exempt(self) -> None:
        # The inline exemption is anchored to a scope LEAD-IN, not any
        # appearance of the substring "claude-code". A line that mentions
        # `claude-code` for an unrelated reason — here the Serena CONTEXT name,
        # exactly the serena-config:50 shape that motivated tightening this —
        # must NOT exempt a coupled token planted on the same line. Without the
        # anchor a future edit that drops AskUserQuestion onto such a line would
        # pass CI silently — the whitewash this gate exists to stop.
        body = (
            "Pick a Serena context (`claude-code`, `ide`); "
            "then ask via AskUserQuestion.\n"
        )
        errors = self._body_errors(body)
        self.assertEqual(len(errors), 1, f"incidental substring must not exempt, got {errors}")
        self.assertIn("AskUserQuestion", errors[0])

    def test_trailing_scope_mention_does_not_exempt(self) -> None:
        # Only a lead-in scopes the line. A scope label that appears AFTER the
        # coupled token is not a deliberate per-harness clause and must not
        # whitewash it.
        errors = self._body_errors("Use AskUserQuestion (Claude Code only).\n")
        self.assertEqual(len(errors), 1, f"trailing scope must not exempt, got {errors}")
        self.assertIn("AskUserQuestion", errors[0])

    def test_scope_resets_after_unscoped_heading(self) -> None:
        # A Claude-scoped section must NOT leak its exemption into the next,
        # unscoped section — otherwise one labelled heading whitewashes the
        # whole rest of the file.
        body = (
            "## Claude Code only\n\n"
            "Use AskUserQuestion here — fine.\n\n"
            "## General usage\n\n"
            "Use AskUserQuestion here too — should fail.\n"
        )
        errors = self._body_errors(body)
        self.assertEqual(len(errors), 1, f"expected one error from the unscoped section, got {errors}")
        self.assertIn("AskUserQuestion", errors[0])

    def test_token_in_unscoped_heading_fails(self) -> None:
        # A coupled token planted in an UNSCOPED heading is still body text and
        # must be flagged — the heading branch exempts only headings whose own
        # text scopes to Claude Code. Regression guard for the bypass where the
        # token scan was skipped on every heading line.
        for body in ("## Use AskUserQuestion to confirm\n", "## Install via /plugin\n"):
            with self.subTest(body=body):
                errors = self._body_errors(body)
                self.assertEqual(len(errors), 1, f"token in unscoped heading must fail, got {errors}")
                self.assertIn("harness-neutral", errors[0])

    def test_token_in_scoped_heading_passes(self) -> None:
        # The flip side: a coupled token in a heading whose own text scopes to
        # Claude Code is deliberate and must still pass.
        self.assertEqual(self._body_errors("## Claude Code only: AskUserQuestion\n"), [])

    def test_doc_paths_not_false_positive(self) -> None:
        # The `/plugin` matcher uses a negative lookahead so documentation
        # references do not trip the gate; only the bare command does.
        body = (
            "See the /plugin-dev skill and /reference/plugins/ docs.\n"
            "The /plugins marketplace lists everything.\n"
        )
        self.assertEqual(self._body_errors(body), [])

    def test_bare_plugin_command_fails(self) -> None:
        # Guard the other side of the lookahead: a bare /plugin command (here
        # followed by end-of-line) is a real Claude-Code coupling and must fail,
        # so the doc-path exclusion can't be widened into a blanket pass.
        errors = self._body_errors("Install it by running /plugin\n")
        self.assertEqual(len(errors), 1, f"bare /plugin should fail, got {errors}")
        self.assertIn("/plugin", errors[0])

    def test_clean_body_passes(self) -> None:
        body = "Ask via your harness's interactive-prompt mechanism; if none, ask in plain text.\n"
        self.assertEqual(self._body_errors(body), [])

    @pytest.mark.ac("validation-harness-neutral:AC-1")
    def test_non_claude_token_outside_scope_fails(self) -> None:
        # No host is the default: a token that only another host understands is
        # as coupled as a Claude Code tool name.
        cases = {
            "Dispatch the reviewer with spawn_agent.": "spawn_agent",
            "Record the steps with update_plan.": "update_plan",
            "Fan out with task(reviewer) calls.": "task(...)",
            "Run it with run_shell_command.": "run_shell_command",
            "Confirm with ask_user first.": "ask_user",
            "Load it with /skill:review.": "/skill:<name>",
        }
        for body, label in cases.items():
            with self.subTest(token=label):
                errors = self._body_errors(body)
                self.assertEqual(len(errors), 1, f"{label!r} body should yield one error, got {errors}")
                self.assertIn(label, errors[0])
                self.assertIn("harness-neutral", errors[0])

    @pytest.mark.ac("validation-harness-neutral:AC-2")
    def test_token_scoped_to_its_host_passes(self) -> None:
        cases = (
            "## Codex only\n\nDispatch the reviewer with spawn_agent.\n",
            "### Zed\n\nDispatch the reviewer with spawn_agent.\n",
            "On Codex, dispatch the reviewer with spawn_agent.\n",
            "- Gemini CLI: run it with run_shell_command.\n",
            "## OMP fallback\n\nFan out with task(reviewer) calls.\n",
            "On Pi coding agent, load it with /skill:review.\n",
            "## Codex: update_plan\n",
        )
        for body in cases:
            with self.subTest(body=body):
                self.assertEqual(self._body_errors(body), [])

    @pytest.mark.ac("validation-harness-neutral:AC-2")
    def test_scope_of_another_host_does_not_exempt(self) -> None:
        # A section scoped to one host exempts only the tokens that host owns.
        cases = {
            "## Claude Code only\n\nDispatch with spawn_agent.\n": "spawn_agent",
            "## Codex only\n\nAsk via AskUserQuestion.\n": "AskUserQuestion",
            "On Codex, run it with run_shell_command.\n": "run_shell_command",
            "Use the Gemini model to run_shell_command.\n": "run_shell_command",
            "Then run copilot plugin install x.\n": "copilot plugin",
        }
        for body, label in cases.items():
            with self.subTest(token=label):
                errors = self._body_errors(body)
                self.assertEqual(len(errors), 1, f"{body!r} should yield one error, got {errors}")
                self.assertIn(label, errors[0])

    @pytest.mark.ac("validation-harness-neutral:AC-5")
    def test_line_scope_replaces_section_scope(self) -> None:
        # A line that addresses another host is not covered by the section.
        errors = self._body_errors("## Codex only\n\nOn Gemini CLI, dispatch with spawn_agent.\n")
        self.assertEqual(len(errors), 1, f"line scope must replace section scope, got {errors}")
        self.assertIn("spawn_agent", errors[0])
        self.assertEqual(self._body_errors("## Codex only\n\nOn Zed, dispatch with spawn_agent.\n"), [])

    @pytest.mark.ac("validation-harness-neutral:AC-6")
    def test_fenced_comment_does_not_scope_a_section(self) -> None:
        body = "## General instructions\n\n```sh\n# Codex example\necho example\n```\n\nUse update_plan.\n"
        errors = self._body_errors(body)
        self.assertEqual(len(errors), 1, f"a fenced comment must not grant scope, got {errors}")
        self.assertIn("update_plan", errors[0])

    @pytest.mark.ac("validation-harness-neutral:AC-6")
    def test_fenced_lines_keep_the_enclosing_scope(self) -> None:
        fenced = "```sh\n# General\nspawn_agent reviewer\n```\n"
        self.assertEqual(self._body_errors(f"## Codex only\n\n{fenced}\nThen spawn_agent again.\n"), [])
        errors = self._body_errors(f"## General\n\n{fenced}")
        self.assertEqual(len(errors), 1, f"an unscoped fenced token must fail, got {errors}")
        self.assertIn("spawn_agent", errors[0])

    @pytest.mark.ac("validation-harness-neutral:AC-7")
    def test_subheading_inherits_parent_scope(self) -> None:
        self.assertEqual(self._body_errors("## Codex only\n\n### Planning\n\nRecord steps with update_plan.\n"), [])
        cases = {
            "## Codex only\n\n### Planning\n\n## General usage\n\nUse update_plan.\n": "update_plan",
            "## Codex only\n\n### Claude Code\n\nUse update_plan.\n": "update_plan",
            "### Codex\n\n# Overview\n\nUse update_plan.\n": "update_plan",
        }
        for body, label in cases.items():
            with self.subTest(body=body):
                errors = self._body_errors(body)
                self.assertEqual(len(errors), 1, f"{body!r} should yield one error, got {errors}")
                self.assertIn(label, errors[0])

    @pytest.mark.ac("validation-harness-neutral:AC-8")
    def test_python_task_declaration_is_not_a_host_tool(self) -> None:
        body = "```python\ndef task():\n    return 1\n\nasync def task(x):\n    pass\n```\n"
        self.assertEqual(self._body_errors(body), [])
        errors = self._body_errors("```python\nresult = task(reviewer)\n```\n")
        self.assertEqual(len(errors), 1, f"a task(...) call must still fail, got {errors}")

    @pytest.mark.ac("validation-harness-neutral:AC-3")
    def test_every_host_in_the_table_can_scope_a_section_and_a_line(self) -> None:
        # The test keeps its own host names and samples, so a host or a token
        # that the table adds without a test fails here.
        self.assertEqual(set(validate_skills.HOST_LABELS), set(HOST_NAMES))
        owners = {host for _, _, hosts in validate_skills.HOST_TOKENS for host in hosts}
        self.assertLessEqual(owners, set(HOST_NAMES))
        for pattern, _, hosts in validate_skills.HOST_PATTERNS:
            for host in hosts:
                name = HOST_NAMES[host]
                with self.subTest(token=pattern.pattern, host=host):
                    line = f"uses {self._sample(pattern)}."
                    self.assertEqual(len(self._body_errors(line)), 1)
                    self.assertEqual(self._body_errors(f"## {name} only\n\nIt {line}\n"), [])
                    self.assertEqual(self._body_errors(f"- On {name}, it {line}\n"), [])

    @staticmethod
    def _sample(pattern: re.Pattern[str]) -> str:
        return next(sample for sample in TOKEN_SAMPLES if pattern.search(sample))

    @pytest.mark.ac("validation-harness-neutral:AC-13")
    def test_a_shared_token_passes_under_each_owner(self) -> None:
        # The expected owners are written here, not read from the table, so a
        # dropped owner fails this test.
        for sample, owner, other in SHARED_TOKENS:
            with self.subTest(sample=sample, owner=owner):
                self.assertEqual(self._body_errors(f"## {owner} only\n\nRun {sample} now.\n"), [])
                self.assertEqual(self._body_errors(f"On {owner}, run {sample} now.\n"), [])
                errors = self._body_errors(f"## {other} only\n\nRun {sample} now.\n")
                self.assertEqual(len(errors), 1, f"{sample!r} under {other} should fail, got {errors}")

    @pytest.mark.ac("validation-harness-neutral:AC-12")
    def test_new_host_tokens_need_their_host_scope(self) -> None:
        for sample, owner in NEW_TOKENS:
            with self.subTest(sample=sample):
                errors = self._body_errors(f"Run {sample} now.\n")
                self.assertEqual(len(errors), 1, f"{sample!r} outside a scope should fail, got {errors}")
                self.assertIn("harness-neutral", errors[0])
                self.assertEqual(self._body_errors(f"## {owner} only\n\nRun {sample} now.\n"), [])

    @pytest.mark.ac("validation-harness-neutral:AC-8")
    def test_task_word_that_is_not_a_host_call_passes(self) -> None:
        bodies = (
            "Split the work into task(s) first.\n",
            "```python\nself.task()\n@app.task()\ndef  task():\n    pass\n```\n",
            "```rust\nfn task() {}\n```\n",
            "```js\nfunction task() {}\n```\n",
            "```js\nconst queue = {\n  task() {},\n};\n```\n",
            "```js\nclass Queue {\n  async task(item) {\n    return item;\n  }\n}\n```\n",
            "```ts\nclass Queue {\n  task(): void {}\n}\n```\n",
            "```ts\nclass Queue {\n  async task(item: Item): Promise<Map<string, Item[]>> {\n    return item;\n  }\n  task(): ns.Result | null {},\n}\n```\n",
            "```php\n$queue->task($item);\n```\n",
            "```rust\nQueue::task();\n```\n",
        )
        for body in bodies:
            with self.subTest(body=body):
                self.assertEqual(self._body_errors(body), [])

    @pytest.mark.ac("validation-harness-neutral:AC-14")
    def test_indented_task_call_fails_and_spaced_declaration_passes(self) -> None:
        failing = (
            "```python\nif pending:\n    task(reviewer)\n```\n",
            "```python\nif pending:\n\ttask(reviewer)\n```\n",
            "Run  task(reviewer) now.\n",
            "```python\nresult =  task(reviewer)\n```\n",
            "```js\n  task({ agent: \"reviewer\" });\n```\n",
            "1. task(reviewer)\n",
            "Plan the work -> task(reviewer) -> merge.\n",
            "Run task(reviewer): pass {\"agent\": \"reviewer\"} as input.\n",
            "```js\nconst result = pending ? task(reviewer) : { status: \"skipped\" };\n```\n",
        )
        for body in failing:
            with self.subTest(body=body):
                errors = self._body_errors(body)
                self.assertEqual(len(errors), 1, f"{body!r} should yield one error, got {errors}")
                self.assertIn("task(...)", errors[0])
        passing = (
            "```python\ndef  task():\n    pass\ndef\ttask():\n    pass\n```\n",
            "```rust\nfn  task() {}\n```\n",
            "```go\nfunc \t task() {}\n```\n",
            "```kotlin\nfun   task() {}\n```\n",
            "```js\nfunction\ttask() {}\n```\n",
        )
        for body in passing:
            with self.subTest(body=body):
                self.assertEqual(self._body_errors(body), [])

    @pytest.mark.ac("validation-harness-neutral:AC-15")
    def test_heading_in_a_container_scopes_only_that_container(self) -> None:
        # Each failing body has exactly one token outside its scope.
        failing = (
            "## General\n\n> ## Codex only\n> Use update_plan.\n\nUse update_plan.\n",
            "## General\n\n- ## Codex only\n  Use update_plan.\n\nUse update_plan.\n",
            "## Codex only\n\n> ## General\n> Use update_plan.\n\nUse update_plan.\n",
            "## General\n\n> - ## Codex only\n>   Use update_plan.\n>\n> Use update_plan.\n",
        )
        for body in failing:
            with self.subTest(body=body):
                errors = self._body_errors(body)
                self.assertEqual(len(errors), 1, f"{body!r} should yield one error, got {errors}")
                self.assertIn("update_plan", errors[0])
        passing = (
            "## Codex only\n\n> ## General\n> A note.\n\nUse update_plan.\n",
            "## Codex only\n\n- ## General\n  A note.\n\nUse update_plan.\n",
            "## General\n\n> ## Codex only\n> Use update_plan.\n>\n> ### Details\n> Use update_plan.\n",
        )
        for body in passing:
            with self.subTest(body=body):
                self.assertEqual(self._body_errors(body), [])

    @pytest.mark.ac("validation-harness-neutral:AC-9")
    def test_block_structure_follows_commonmark(self) -> None:
        # Each body is one CommonMark rule that a line pattern got wrong.
        passing = (
            # A line that opens with a complete code span is a paragraph, not a fence.
            "```npm test``` runs the suite.\n\n## Codex only\n\nRecord steps with update_plan.\n",
            # A setext heading is a heading.
            "Codex only\n==========\n\nRecord steps with update_plan.\n",
        )
        for body in passing:
            with self.subTest(body=body):
                self.assertEqual(self._body_errors(body), [])
        failing = (
            # A backtick fence info string has no backtick, so this line opens no fence.
            "## Codex only\n\n```x``` here\n\n## General\n\nUse update_plan.\n",
            # A fence that opens on a list marker closes on its indented closer.
            "## General\n\n- ```sh\n  # Codex example\n  ```\n\nUse update_plan.\n",
            # A setext heading and an empty ATX heading end the section.
            "## Codex only\n\nGeneral usage\n-------------\n\nUse update_plan.\n",
            "## Codex only\n\n##\n\nUse update_plan.\n",
            # A tab-indented line is indented code, not a heading or a fence.
            "## General\n\n\t# Codex\n\nUse update_plan.\n",
            "## Codex only\n\n\t```\n\n## General\n\nUse update_plan.\n",
        )
        for body in failing:
            with self.subTest(body=body):
                errors = self._body_errors(body)
                self.assertEqual(len(errors), 1, f"{body!r} should yield one error, got {errors}")
                self.assertIn("update_plan", errors[0])

    @pytest.mark.ac("validation-harness-neutral:AC-10")
    def test_code_uses_only_the_section_scope(self) -> None:
        errors = self._body_errors('## General\n\n```sh\ncodex exec "call spawn_agent"\n```\n')
        self.assertEqual(len(errors), 1, f"a fenced line must not scope itself, got {errors}")
        self.assertIn("spawn_agent", errors[0])
        self.assertEqual(self._body_errors("## Codex only\n\n```python\npi = update_plan()\n```\n"), [])
        self.assertEqual(self._body_errors("## Codex only\n\n    Pi: update_plan()\n"), [])

    @pytest.mark.ac("validation-harness-neutral:AC-11")
    def test_only_an_explicit_scope_form_scopes(self) -> None:
        failing = (
            "## Fallback when Codex is unavailable\n\nCall update_plan.\n",
            "## Codex is not required\n\nCall update_plan.\n",
            "Codex is not required. Call update_plan.\n",
            "## Raspberry Pi setup\n\nLoad it with /skill:x.\n",
            "Pi values are logged; load it with /skill:x.\n",
            "## Pi\n\nLoad it with /skill:x.\n",
        )
        for body in failing:
            with self.subTest(body=body):
                errors = self._body_errors(body)
                self.assertEqual(len(errors), 1, f"{body!r} should yield one error, got {errors}")
        passing = (
            "## Pi coding agent only\n\nLoad it with /skill:x.\n",
            "Pi-only: load it with /skill:x.\n",
            "1. On Codex, call update_plan.\n",
            "2) Codex: call update_plan.\n",
            "- **Codex**: call update_plan.\n",
            "**On Codex**, call update_plan.\n",
            "> - Codex only: call update_plan.\n",
            "## For Codex\n\nCall update_plan.\n",
            "## Codex (CLI)\n\nCall update_plan.\n",
        )
        for body in passing:
            with self.subTest(body=body):
                self.assertEqual(self._body_errors(body), [])

    @pytest.mark.ac("validation-harness-neutral:AC-11")
    def test_oh_my_pi_scopes_omp_not_pi(self) -> None:
        self.assertEqual(validate_skills.heading_scope("oh-my-pi"), {"OMP"})
        self.assertEqual(validate_skills.line_scope("oh-my-pi: load it"), {"OMP"})


# The display name that each host's tests write. Pi needs its product name:
# a bare "Pi" also names a number and a Raspberry Pi.
HOST_NAMES = {
    "Antigravity": "Antigravity",
    "Claude Code": "Claude Code",
    "Codex": "Codex",
    "Copilot CLI": "Copilot CLI",
    "Gemini CLI": "Gemini CLI",
    "OMP": "OMP",
    "Pi": "Pi coding agent",
    "Zed": "Zed",
}

TOKEN_SAMPLES = (
    "AskUserQuestion", "TodoWrite", "TaskCreate", "ExitPlanMode", "claude mcp add", "/plugin",
    "spawn_agent", "wait_agent", "update_plan", "request_user_input", "task(x)", "/skill:x", "ask_user",
    "read_bash", "copilot mcp", "write_todos", "run_shell_command", "gemini extensions install",
    "activate_skill", "enter_plan_mode", "invoke_agent", "tracker_create_task", "gemini skills list",
    "invoke_subagent", "ask_question", "agy plugin list",
)

# (sample, owner, a host that does not own it) for each token with two owners.
SHARED_TOKENS = (
    ("/plugin", "Claude Code", "Codex"),
    ("/plugin", "Antigravity", "Codex"),
    ("spawn_agent", "Codex", "OMP"),
    ("spawn_agent", "Zed", "OMP"),
    ("task(reviewer)", "OMP", "Codex"),
    ("task(reviewer)", "Copilot CLI", "Codex"),
    ("/skill:review", "Pi coding agent", "Codex"),
    ("/skill:review", "OMP", "Codex"),
    ("ask_user", "Copilot CLI", "Codex"),
    ("ask_user", "Gemini CLI", "Codex"),
)

# Tokens that the review found missing, with one owner each.
NEW_TOKENS = (
    ("wait_agent", "Codex"),
    ("request_user_input_async", "Codex"),
    ("activate_skill", "Gemini CLI"),
    ("enter_plan_mode", "Gemini CLI"),
    ("exit_plan_mode", "Gemini CLI"),
    ("invoke_agent", "Gemini CLI"),
    ("tracker_create_task", "Gemini CLI"),
    ("tracker_update_task", "Gemini CLI"),
    ("tracker_get_task", "Gemini CLI"),
    ("tracker_list_tasks", "Gemini CLI"),
    ("gemini skills install x", "Gemini CLI"),
    ("invoke_subagent", "Antigravity"),
    ("ask_question", "Antigravity"),
    ("agy plugin install x", "Antigravity"),
)


if __name__ == "__main__":
    _ = unittest.main()
