#!/usr/bin/env python3
"""Validate every SKILL.md in the repository.

Per-file checks:
- Lives at exactly skills/<name>/SKILL.md (published) or
  .agents/skills/<name>/SKILL.md (repo-local) — no other scope, no nested
  sub-skills.
- Begins with a YAML frontmatter block (--- ... ---). CRLF and missing
  trailing newline are tolerated.
- Frontmatter parses as a YAML mapping.
- Required keys present and non-empty: name, description.
- Only spec-allowed keys (plus Claude Code extensions) are present.
- name is kebab-case, 1-64 chars, no leading/trailing/consecutive hyphens.
- name matches the parent directory name.
- description is at most 1024 characters (Codex enforces this limit).
- Body carries no host-specific tool name or CLI fragment (HOST_TOKENS) outside
  a section or line scoped to a host that owns it — skill bodies are portable.

Exit 0 on success, 1 on any failure.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import cast

import yaml

ALLOWED_KEYS = {
    "name",
    "description",
    "license",
    "compatibility",
    "metadata",
    "allowed-tools",
    "version",
    "argument-hint",
    "disable-model-invocation",
    "user-invocable",
    # model, effort, and context are Claude-Code-only frontmatter keys; tolerated here
    # because frontmatter is harness-scoped metadata, not portable body logic.
    # The /skillz rubric requires model + effort on model-invoked skills.
    "model",
    "effort",
    "context",
    "agent",
    "hooks",
}

NAME_RE = re.compile(r"^(?!-)(?!.*--)[a-z0-9-]{1,64}(?<!-)$")
FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\s*(\r?\n|\Z)", re.DOTALL)
DESCRIPTION_MAX_LEN = 1024

# Host scope labels. A markdown heading whose TEXT carries a host's label scopes
# its section to that host — e.g. "## Claude Code only", "### Codex fallback".
# A label must be unambiguous: a bare "Claude" or "Gemini" names a model, not a
# host, so those labels need the product name ("Claude Code", "Gemini CLI") or
# an "-only" suffix.
HOST_LABELS = {
    "Claude Code": r"claude[ -](?:code|only)",
    "Codex": r"codex",
    "Copilot CLI": r"copilot[ -](?:cli|only)|github[ -]copilot",
    "Gemini CLI": r"gemini[ -](?:cli|only)",
    "OMP": r"omp|oh-my-pi",
    "Pi": r"pi",
    "Zed": r"zed",
}

# Host-specific tool names and CLI fragments that break portability when baked
# into a skill BODY as instruction logic: another host has no such tool, so the
# instruction silently no-ops there. Each entry is (pattern, label, owning hosts).
# A token is allowed only where the section or line scopes to one of its owners.
# No host is the default. Only names unique to the listed hosts belong here; a
# generic word (`task`, `bash`, `question`, `shell`) would flag plain prose.
# Sources (checked 2026-11-29): code.claude.com/docs/en/tools-reference,
# github.com/openai/codex codex-rs/core/src/tools/handlers, zed.dev/docs/ai/tools,
# geminicli.com/docs/reference/tools, the GitHub Copilot CLI command reference,
# and the oh-my-pi and pi-mono skill docs.
#   - `/plugin`: the negative lookahead keeps documentation paths like
#     `/reference/plugins/` and `/plugin-dev` from matching — only the bare
#     command does.
#   - `task(`: the negative lookbehind keeps a Python `def task(` declaration
#     from matching — only a call does.
HOST_TOKENS = [
    (r"\bAskUserQuestion\b", "AskUserQuestion (Claude Code tool)", ("Claude Code",)),
    (r"\bTodoWrite\b", "TodoWrite (Claude Code tool)", ("Claude Code",)),
    (r"\bTask(?:Create|Get|List|Update)\b", "TaskCreate/TaskUpdate (Claude Code tools)", ("Claude Code",)),
    (r"\b(?:Enter|Exit)PlanMode\b", "EnterPlanMode/ExitPlanMode (Claude Code tools)", ("Claude Code",)),
    (r"claude\s+mcp\s+add", "`claude mcp add` (Claude Code CLI)", ("Claude Code",)),
    (r"/plugin(?![\w/-])", "`/plugin` (Claude Code slash command)", ("Claude Code",)),
    (r"\bspawn_agent\b", "spawn_agent (Codex and Zed tool)", ("Codex", "Zed")),
    (r"\bupdate_plan\b", "update_plan (Codex tool)", ("Codex",)),
    (r"\brequest_user_input\b", "request_user_input (Codex tool)", ("Codex",)),
    (r"(?<!\bdef\s)\btask\(", "`task(...)` (OMP and Copilot CLI tool)", ("OMP", "Copilot CLI")),
    (r"/skill:", "`/skill:<name>` (Pi and OMP command)", ("Pi", "OMP")),
    (r"\bask_user\b", "ask_user (Copilot CLI and Gemini CLI tool)", ("Copilot CLI", "Gemini CLI")),
    (r"\b(?:read|write|stop|list)_bash\b", "read_bash/write_bash (Copilot CLI tools)", ("Copilot CLI",)),
    (r"\bcopilot\s+(?:mcp|plugin)\b", "`copilot mcp`/`copilot plugin` (Copilot CLI)", ("Copilot CLI",)),
    (r"\bwrite_todos\b", "write_todos (Gemini CLI tool)", ("Gemini CLI",)),
    (r"\brun_shell_command\b", "run_shell_command (Gemini CLI tool)", ("Gemini CLI",)),
    (r"gemini\s+extensions\s+install", "`gemini extensions install` (Gemini CLI)", ("Gemini CLI",)),
]

HOST_SCOPE_HEADING = {host: re.compile(rf"\b(?:{label})\b", re.IGNORECASE) for host, label in HOST_LABELS.items()}

# The per-LINE exemption (a token allowed because the line itself scopes to a
# host) is anchored to a lead-in phrase: the host label must OPEN the line —
# "On Codex, ...", "Claude Code only: ...", "Gemini-only fallback,". An optional
# leading list marker / blockquote (`- `, `* `, `> `) is tolerated so a bulleted
# per-host clause still qualifies. The anchor matters: without it a bare
# `claude-code` substring appearing for an UNRELATED reason — e.g. the Serena
# context NAME `claude-code` in a config table — would silently exempt that line
# from the body gate, the exact whitewash class this gate exists to stop.
HOST_SCOPE_LINE = {
    host: re.compile(rf"(?i)^\s{{0,3}}(?:[-*>]\s+)?(?:on\s+)?(?:{label})\b[ ,:-]")
    for host, label in HOST_LABELS.items()
}
HOST_PATTERNS = [(re.compile(pattern), label, hosts) for pattern, label, hosts in HOST_TOKENS]
HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*)$")
FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")


def validate_path_shape(path: Path) -> str | None:
    parts = path.parts
    is_published = len(parts) == 3 and parts[0] == "skills" and parts[2] == "SKILL.md"
    is_repo_local = (
        len(parts) == 4
        and parts[0] == ".agents"
        and parts[1] == "skills"
        and parts[3] == "SKILL.md"
    )
    if not is_published and not is_repo_local:
        return (
            f"{path}: file is not at the documented path skills/<name>/SKILL.md "
            f"or .agents/skills/<name>/SKILL.md (nested sub-skills are not supported)"
        )
    return None


def _under_hidden_dir(path: Path) -> bool:
    """True when a hidden directory component hides `path` from discovery.

    `.agents/skills/` is the one hidden root that carries real, validated
    skills (repo-local tooling); every other dot-prefixed directory (`.github`,
    `.cache`, a `plugins/.../skills` copy, ...) stays excluded.
    """
    parts = path.parts
    for i, part in enumerate(parts[:-1]):
        if part == ".agents" and i + 1 < len(parts) - 1 and parts[i + 1] == "skills":
            return False
        if part.startswith("."):
            return True
    return False


def validate_frontmatter(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    match = FRONTMATTER_RE.match(text)
    if not match:
        return [f"{path}: missing or malformed YAML frontmatter (expected leading --- ... ---)"]

    try:
        fm = cast(object, yaml.safe_load(match.group(1)))
    except yaml.YAMLError as exc:
        return [f"{path}: invalid YAML frontmatter: {exc}"]

    if not isinstance(fm, dict):
        return [f"{path}: frontmatter must be a YAML mapping"]

    mapping = cast(dict[object, object], fm)
    errors: list[str] = []
    name = mapping.get("name")
    description = mapping.get("description")

    if not name:
        errors.append(f"{path}: missing required key 'name'")
    elif not isinstance(name, str):
        errors.append(f"{path}: 'name' must be a string")
    else:
        if not NAME_RE.match(name):
            errors.append(
                f"{path}: name '{name}' is not kebab-case (1-64 chars, lowercase a-z 0-9, no leading/trailing/consecutive hyphens)"
            )
        if name != path.parent.name:
            errors.append(
                f"{path}: name '{name}' does not match parent directory '{path.parent.name}'"
            )

    if not description:
        errors.append(f"{path}: missing required key 'description'")
    elif not isinstance(description, str) or not description.strip():
        errors.append(f"{path}: 'description' must be a non-empty string")
    elif len(description) > DESCRIPTION_MAX_LEN:
        errors.append(
            f"{path}: 'description' is {len(description)} characters; max is {DESCRIPTION_MAX_LEN} (Codex limit)"
        )

    extra = set(mapping) - ALLOWED_KEYS
    if extra:
        errors.append(f"{path}: disallowed frontmatter keys: {sorted(extra, key=str)}")

    return errors


def _scoped_hosts(patterns: dict[str, re.Pattern[str]], text: str) -> set[str]:
    return {host for host, pattern in patterns.items() if pattern.search(text)}


def _closes_fence(line: str, fence: str) -> bool:
    match = FENCE_RE.match(line)
    if not match:
        return False
    marker, rest = match.group(1), match.group(2)
    return marker[0] == fence[0] and len(marker) >= len(fence) and not rest.strip()


def _enter_heading(sections: list[tuple[int, set[str]]], level: int, text: str) -> None:
    """Update the heading stack for one heading.

    A heading ends every open section at its level or deeper. A heading that
    names no host inherits the scope of its parent section.
    """
    while sections and sections[-1][0] >= level:
        _ = sections.pop()
    own = _scoped_hosts(HOST_SCOPE_HEADING, text)
    sections.append((level, own or (sections[-1][1] if sections else set())))


def validate_body(path: Path) -> list[str]:
    """Reject host-specific tools and CLI fragments in the body.

    A skill body is portable instruction text consumed by every harness.
    Naming one host's tool or CLI there silently breaks on the others. Such a
    token is allowed only inside a section whose heading scopes to a host that
    owns it, or on a line whose leading text scopes to such a host (an "On
    Codex, ..." / "Claude Code only: ..." lead-in — not a bare `claude-code`
    substring elsewhere on the line, which may be an unrelated config name).
    A line lead-in replaces the section scope for that line. A heading-like
    line inside a fenced code block does not change the section scope.
    """
    text = path.read_text(encoding="utf-8")
    match = FRONTMATTER_RE.match(text)
    body = text[match.end():] if match else text

    errors: list[str] = []
    sections: list[tuple[int, set[str]]] = []
    fence: str | None = None
    for line in body.splitlines():
        if fence is not None:
            if _closes_fence(line, fence):
                fence = None
        elif opener := FENCE_RE.match(line):
            fence = opener.group(1)
        elif heading := HEADING_RE.match(line):
            # A heading is body text too: its own scope covers it, and a token in
            # an unscoped heading (e.g. "## Use AskUserQuestion") is flagged.
            _enter_heading(sections, len(heading.group(1)), heading.group(2))
        section: set[str] = sections[-1][1] if sections else set()
        scoped = _scoped_hosts(HOST_SCOPE_LINE, line) or section
        for pattern, label, hosts in HOST_PATTERNS:
            if pattern.search(line) and not scoped.intersection(hosts):
                errors.append(
                    f"{path}: body uses {label} outside a section or line scoped to {' or '.join(hosts)}"
                    + " — skill bodies must be harness-neutral"
                )
    return errors


def validate(path: Path) -> list[str]:
    shape_error = validate_path_shape(path)
    if shape_error:
        return [shape_error]
    return validate_frontmatter(path) + validate_body(path)


def main() -> int:
    skill_files = sorted(
        p for p in Path(".").rglob("SKILL.md")
        if not _under_hidden_dir(p)
    )
    if not skill_files:
        print(
            "ERROR: no SKILL.md files found under skills/ or .agents/skills/",
            file=sys.stderr,
        )
        return 1

    all_errors: list[str] = []
    for sf in skill_files:
        all_errors.extend(validate(sf))

    if all_errors:
        for e in all_errors:
            print(f"ERROR: {e}", file=sys.stderr)
        print(
            f"\nFAIL: {len(all_errors)} error(s) across {len(skill_files)} SKILL.md file(s)",
            file=sys.stderr,
        )
        return 1

    print(f"OK: validated {len(skill_files)} SKILL.md file(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
