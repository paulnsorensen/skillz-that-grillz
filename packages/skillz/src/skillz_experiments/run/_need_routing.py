"""The routing probe of `need`: the skill catalog, the trials of each routing prompt, and the record."""
from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import cast

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import CodedError, digest
from skillz_experiments._frontmatter import Field, read_fields
from skillz_experiments._records import read_text
from skillz_experiments._redact import redact
from skillz_experiments.run._need_report import ROUTE_SETTINGS, ROUTE_TRIALS, rate
from skillz_experiments.run._need_suite import FILE_LIMIT, Suite
from skillz_experiments.run._need_trials import NeedHarness, run_pool

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
DISABLED = "the skill declares disable-model-invocation: true"


@dataclass(frozen=True)
class Probe:
    candidate: Candidate
    prompts: tuple[tuple[str, str], ...]
    stubs: Mapping[str, str]
    """The description of each sibling skill, by name."""
    skipped: tuple[str, ...]
    """The directory of each sibling that the catalog leaves out."""
    disabled: bool

    @property
    def calls(self) -> int:
        return 0 if self.disabled else ROUTE_TRIALS * len(self.prompts)

    @property
    def identity(self) -> str | None:
        """Return the catalog hash, or None when the probe runs no trial."""
        if self.disabled:
            return None
        return digest({"stubs": sorted(self.stubs.items()), "skill": self.candidate.identity})


def build(target: Path, candidate: Candidate, suite: Suite) -> Probe:
    """Read the catalog of the skill at `target`. It makes no model call."""
    fields = _fields(candidate.files["SKILL.md"])
    disabled = "disable-model-invocation" in fields and fields["disable-model-invocation"].is_true()
    stubs, skipped = _siblings(Path(os.path.abspath(target)), candidate.skill)
    return Probe(candidate, suite.routing, stubs, skipped, disabled)


def _fields(text: str) -> Mapping[str, Field]:
    lines = text.splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        return {}
    return read_fields(lines, lines.index("---", 1))[0]


def _scalar(field: Field) -> str:
    """Return the text of a field with its quoting read. Raise `ValueError` for a double-quoted value that JSON cannot read.

    The stub of a sibling is a JSON string, so a description must come back as the same text.
    """
    text = field.text()
    if field.value[:1] == "'":
        return text.replace("''", "'")
    return cast(str, json.loads(f'"{text}"', strict=False)) if field.value[:1] == '"' else text


def _siblings(target: Path, skill: str) -> tuple[dict[str, str], tuple[str, ...]]:
    """Return the stubs and the skipped directories beside `target`, only when its parent is named `skills`."""
    stubs: dict[str, str] = {}
    skipped: list[str] = []
    parent = target.parent
    if parent.name != "skills":
        return stubs, ()
    for path in sorted(parent.iterdir()):
        if path.name == target.name or not os.path.lexists(path / "SKILL.md"):
            continue
        try:
            if path.is_symlink():
                raise ValueError("the sibling directory is a symlink")
            fields = _fields(read_text(parent, f"{path.name}/SKILL.md", FILE_LIMIT))
            name, description = _scalar(fields["name"]), _scalar(fields["description"])
            if not _NAME.fullmatch(name) or not description or name == skill or name in stubs:
                raise ValueError("the sibling has no usable name and description")
        except (KeyError, ValueError, OSError):
            skipped.append(path.name)
            continue
        stubs[name] = description
    return stubs, tuple(skipped)


def run_probe(harness: NeedHarness, probe: Probe) -> dict[str, object]:
    """Send each prompt `ROUTE_TRIALS` times and return the `routing` object of the record.

    A probe fault returns a `failed` object with no rate: the routing line never changes the answer of the arms.
    """
    if probe.disabled:
        return {"status": "not-applicable", "reason": DISABLED}
    catalog = (probe.candidate, probe.stubs)

    def trial(kind: str, prompt: str) -> tuple[str, bool]:
        return kind, harness.route(prompt, catalog)["started"] is True

    jobs: list[Callable[[], tuple[str, bool]]] = [partial(trial, kind, prompt) for kind, prompt in probe.prompts
                                                  for _ in range(ROUTE_TRIALS)]
    done: list[tuple[str, bool]] = []
    try:
        run_pool(jobs, done)
    except Exception as error:
        reason = error.code if isinstance(error, CodedError) else type(error).__name__
        return {"status": "failed", "reason": reason, "message": redact(str(error))}
    counts = {kind: [started for found, started in done if found == kind] for kind in ("trigger", "near-miss")}
    return {"status": "measured", "trials_per_prompt": ROUTE_TRIALS,
            "recall": rate(sum(counts["trigger"]), len(counts["trigger"])),
            "false_start": rate(sum(counts["near-miss"]), len(counts["near-miss"])),
            "catalog_size": 1 + len(probe.stubs), "catalog_hash": probe.identity,
            "prompt_hash": digest({"prompts": sorted(probe.prompts), "settings": ROUTE_SETTINGS}),
            "skipped_siblings": list(probe.skipped)}
