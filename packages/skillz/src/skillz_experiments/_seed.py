"""Seed the draft inputs. Reject dropped or changed cases and missing fixtures before approval."""
from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from contextlib import suppress
from pathlib import Path, PurePosixPath
from typing import cast

from skillz_experiments._cases import Case, CodedError, Fixture, Journey, journey_of, loads_untrusted, mapping, relative, text_map
from skillz_experiments._contract import Contract
from skillz_experiments._evals_format import EVAL_FIELDS, EvalEntry, parse_evals, parse_journeys
from skillz_experiments._intake import DRAFT_LIMIT, PENDING_KINDS, DraftCase, IntakeCase, check_helper_input, projection
from skillz_experiments._records import approval_digest, fixture_from_bytes, grader_fingerprint, read_bytes, read_text, share_files, warn_legacy_proof

EVALS = "evals/evals.json"
JOURNEYS = "evals/journeys.json"
FIXTURES = "evals/files/"
SEED_NAME = "cases.seed.json"
SEED_LIMIT = DRAFT_LIMIT // 2
READ_LIMIT = SEED_LIMIT


def _case(entry: EvalEntry) -> dict[str, object]:
    case: dict[str, object] = {"id": entry.identifier, "request": entry.prompt, "kind": entry.kind, "source": "skill"}
    family = entry.family if entry.kind == "task" or entry.family is not None else entry.identifier
    return case if family is None else case | {"family": family}


def seed_family(case: Mapping[str, object]) -> str | None:
    """Return the family of a seed case, or None when it has none. A case with no family joins no split."""
    family = case.get("family")
    return None if family is None else str(family)


def _entries(target: Path, findings: list[dict[str, object]] | None = None, *, unreserved: bool = False) -> list[EvalEntry] | None:
    """Return the validated entries in file order, or None when the skill has no `evals.json`."""
    if not (target / EVALS).is_symlink() and not (target / EVALS).exists():
        return None
    try:
        document = loads_untrusted(read_text(target, EVALS, READ_LIMIT))
        if unreserved:
            rows = mapping(document).get("evals")
            if set(mapping(document)) - {"skill_name", "evals"} or not isinstance(rows, list) or any(
                    set(mapping(item)) - set(EVAL_FIELDS) or "kind" not in mapping(item) for item in cast(list[object], rows)):
                raise ValueError("comparison requires authored entries with explicit kinds and no split or extra metadata")
        parsed = parse_evals(document, strict=False)
        if isinstance(document, dict):
            warn_legacy_proof(cast(dict[str, object], document).get("evals"), EVALS, findings)
    except ValueError as error:
        raise CodedError("evals-unreadable", f"{EVALS} cannot seed the cases: {error}") from None
    if parsed.errors:
        raise CodedError("evals-unreadable", f"{EVALS} cannot seed the cases: {'; '.join(parsed.errors)}")
    return list(parsed.entries)


def _journeys(target: Path, indices: list[int] | None = None, findings: list[dict[str, object]] | None = None,
              family_fallback: str | None = None) -> list[dict[str, object]] | None:
    """Return the validated journey cases in file order, or None when the skill has no `journeys.json`."""
    if not (target / JOURNEYS).is_symlink() and not (target / JOURNEYS).exists():
        return None
    try:
        document = loads_untrusted(read_text(target, JOURNEYS, READ_LIMIT))
        warn_legacy_proof(document, JOURNEYS, findings)
        parsed = parse_journeys(document, strict=False, indices=indices, family_fallback=family_fallback)
    except ValueError as error:
        raise CodedError("evals-unreadable", f"{JOURNEYS} cannot seed the cases: {error}") from None
    if parsed.errors:
        raise CodedError("evals-unreadable", f"{JOURNEYS} cannot seed the cases: {'; '.join(parsed.errors)}")
    return [dict(case) for case in parsed.cases]


def _fixture(target: Path, path: str, cache: dict[str, Fixture], journeys: Sequence[Mapping[str, object]] | None) -> Fixture:
    """Return a fixture under `evals/files/`. Read each distinct path once."""
    if path not in cache:
        if not relative(path).startswith(FIXTURES):
            raise ValueError(f"{path} must be under {FIXTURES}")
        cache[path] = fixture_from_bytes(read_bytes(target, path, READ_LIMIT), path)
        subtotal = sum(_fixture_sizes(cache).values())
        if subtotal > SEED_LIMIT:
            raise ValueError(f"the seed is too large; at least {subtotal} fixture bytes exceed the {SEED_LIMIT}-byte limit "
                             + f"by at least {subtotal - SEED_LIMIT} bytes before serialized seed sizing; "
                             + _largest(_all_sizes(cache, journeys)))
    return cache[path]


def _fixture_sizes(fixtures: Mapping[str, Fixture]) -> dict[str, int]:
    return {path: len(value.encode("utf-8")) if isinstance(value, str) else len(value["base64"])
            for path, value in fixtures.items()}


def _all_sizes(cache: Mapping[str, Fixture], journeys: Sequence[Mapping[str, object]] | None) -> dict[str, int]:
    """Return the size of each distinct task fixture and each inline journey fixture."""
    sizes = _fixture_sizes(cache)
    for case in journeys or []:
        files = case.get("files")
        if isinstance(files, dict):
            for path, size in _fixture_sizes(cast(dict[str, Fixture], files)).items():
                sizes[path] = max(sizes.get(path, 0), size)
    return sizes


def _largest(sizes: Mapping[str, int]) -> str:
    shown = ", ".join(f"{path} ({size} bytes)" for path, size in
                      sorted(sizes.items(), key=lambda item: (-item[1], item[0]))[:5])
    return "largest unique fixtures: " + (shown or "none")


def check_unique(identifiers: Sequence[object]) -> None:
    """Raise `CodedError` `evals-unreadable` when a case id repeats across `evals.json` and `journeys.json`."""
    seen: set[object] = set()
    for identifier in identifiers:
        if identifier in seen:
            raise CodedError("evals-unreadable", f"{EVALS} and {JOURNEYS} cannot seed the cases: duplicate case id {identifier!r}")
        seen.add(identifier)


def seed_document(cases: Sequence[Mapping[str, object]]) -> dict[str, object]:
    """Return the seed file: the cases, which list fixture paths, and each fixture text once under `fixtures`."""
    fixtures: dict[str, Fixture] = {}
    return {"cases": share_files(cases, fixtures), "fixtures": fixtures}


def seed_size(cases: Sequence[Mapping[str, object]]) -> int:
    """Count the bytes that the run writes, including JSON indentation and its final newline."""
    return len((json.dumps(seed_document(cases), sort_keys=True, indent=2) + "\n").encode("utf-8"))


def seed_cases(target: Path, *, origins: dict[str, tuple[str, str]] | None = None, journey_family: str | None = None,
               findings: list[dict[str, object]] | None = None, unreserved: bool = False) -> list[dict[str, object]] | None:
    """Read both seed files, using `journey_family` for omitted journey families if set. None if both files are absent."""
    try:
        entries = _entries(target, findings, unreserved=unreserved)
    except CodedError:
        if findings is not None:
            # Collect journey warnings without masking the first blocking error.
            with suppress(CodedError):
                _ = _journeys(target, findings=findings)
        raise
    journey_indices: list[int] = []
    journeys = _journeys(target, journey_indices, findings, journey_family)
    if entries is None and journeys is None:
        return None
    cases: list[dict[str, object]] = []
    cache: dict[str, Fixture] = {}
    for header in entries or []:
        case = _case(header)
        if origins is not None:
            origins[header.identifier] = (EVALS, f"/evals/{header.index}")
        if header.kind == "task":
            try:
                case["files"] = text_map({path: _fixture(target, path, cache, journeys) for path in header.files})
            except ValueError as error:
                raise CodedError("evals-unreadable", f"{EVALS} cannot seed the cases: entry {header.identifier}: {error}") from None
            case["expected"] = {"expected_output": header.expected_output, "assertions": list(header.assertions)}
        cases.append(case)
    cases.extend(journeys or [])
    if origins is not None:
        for case, index in zip(journeys or [], journey_indices):
            origins[str(case["id"])] = (JOURNEYS, f"/{index}")
    check_unique([case["id"] for case in cases])
    size = seed_size(cases)
    if size > SEED_LIMIT:
        raise CodedError("evals-unreadable", f"{EVALS} and {JOURNEYS} cannot seed the cases: the seed is too large; "
                         + f"serialized seed is {size} bytes, limit {SEED_LIMIT} bytes, overage {size - SEED_LIMIT} bytes; "
                         + _largest(_all_sizes(cache, journeys)))
    return cases


def seed_projection(cases: Sequence[Mapping[str, object]], kinds: Collection[str],
                    journeys: Collection[str]) -> dict[str, object]:
    """Project the split minimums over the seed cases that a run of `kinds` scores.

    A non-journey case is scored when `kinds` holds a kind that does not use the journey grader. A journey
    case is scored when its own kind is in `kinds`. A trigger or near-miss case stays pending.
    """
    plain = any(kind not in journeys for kind in kinds)
    size = Counter(family for case in cases if (family := seed_family(case)) is not None
                   and case["kind"] not in PENDING_KINDS and (case["kind"] in kinds if "brief" in case else plain))
    return projection(size)


def seed_summary(cases: Sequence[dict[str, object]], inferred: Mapping[str, str] | None = None,
                 split: Mapping[str, object] | None = None) -> dict[str, object]:
    """Count the seed cases, the journeys, and the cases of each kind and of each family. A case with no family counts in no family.

    `inferred` maps the case id of each entry that had no `kind` to the kind that the reader chose.
    `split` is the projection of the minimums over the scored families, from `seed_projection`.
    """
    summary: dict[str, object] = {
        "cases": len(cases), "journeys": sum("brief" in case for case in cases),
        "kinds": dict(sorted(Counter(str(case["kind"]) for case in cases).items())),
        "families": dict(sorted(Counter(family for case in cases if (family := seed_family(case)) is not None).items())),
        "inferred": dict(inferred or {})}
    if split is not None:
        summary["split"] = dict(split)
    return summary


def seed_inferred(target: Path) -> dict[str, str]:
    """Return the kind that the reader chose for each entry with no `kind`, by case id. Read no fixture."""
    return {entry.identifier: entry.kind for entry in _entries(target) or [] if entry.inferred}


def check_coverage(target: Path, draft: Sequence[DraftCase]) -> None:
    """Raise `cases-uncovered` unless each seed entry is in the draft with its name, kind, and request.

    An entry of `journeys.json` must also keep its `brief` and each of its `checks`. The draft can add checks. This reads no fixture.
    """
    drafted = {case.identifier: case for case in draft}
    problems: list[str] = []
    wanted = [(header.identifier, header.kind, header.prompt, None) for header in _entries(target) or []]
    wanted += [(str(case["id"]), str(case["kind"]), str(case["request"]), journey_of(case, True)) for case in _journeys(target) or []]
    check_unique([identifier for identifier, *_ in wanted])
    for identifier, kind, request, journey in wanted:
        case = drafted.get(identifier)
        if case is None:
            problems.append(f"- {identifier}: missing from the draft")
            continue
        changed = [f"kind is {case.kind!r}, not {kind!r}"] if case.kind != kind else []
        changed += ["request changed"] if case.request != request else []
        if journey is not None:
            kept = case.journey or Journey("")
            changed += ["brief changed"] if kept.brief != journey.brief else []
            changed += [f"check {check.name} dropped or changed" for check in journey.checks if check not in kept.checks]
        if changed:
            problems.append(f"- {identifier}: {'; '.join(changed)}")
    if problems:
        raise CodedError("cases-uncovered", f"the draft drops or changes entries of {EVALS} or {JOURNEYS}:\n"
                         + "\n".join(problems) + f"\nrestore each entry in the draft, or remove it from {EVALS} or {JOURNEYS}"
                         + " to drop it on purpose, then call run again")


# The punctuation that can wrap a path in prose or Markdown. A trailing `.` ends a sentence.
_OPENERS = "`'\"([{<*"
_CLOSERS = "`'\")]}>,;:!?.*"
# A line reference after a path, such as `:3`, `:3:7`, or `#L3-L9`.
_LINE = re.compile(r"(?::\d+)+$|#L\d+(?:-L?\d+)?$")


def _named(request: str) -> list[str]:
    """Return each path word of `request` once, in order, with a leading `./` and a line reference removed.

    A Markdown link `[text](path)` yields its parts. A path word has a `/` or a file extension, so a bare word such as
    `Makefile` is prose. A word with `://` is a URL, and a word that starts with `/` or `~` is a host path. Neither counts.
    """
    named: dict[str, None] = {}
    for word in request.split():
        for part in word.split("]("):
            token = _LINE.sub("", part.lstrip(_OPENERS).rstrip(_CLOSERS)).rstrip(_CLOSERS)
            path = PurePosixPath(token)
            if (token and "://" not in token and not token.startswith(("/", "~"))
                    and ("/" in token or path.suffix)):
                named[path.as_posix()] = None
    return list(named)


def fixture_misses(target: Path, draft: Sequence[DraftCase | Case]) -> list[tuple[DraftCase | Case, str]]:
    """Return each case and known fixture that its request names and its own `files` do not stage.

    A known fixture is a file that a draft case stages or a file under the skill's `evals/files/`. The runner does not
    list the case files to the task, so the task cannot read a named fixture that its case does not stage, while the
    judge sees the case files. A name that is not a known fixture passes: an output, a rename target, or an absent file.
    """
    root = target / FIXTURES
    shipped = ({path.relative_to(target).as_posix() for path in root.rglob("*") if path.is_file()}
               if root.is_dir() and not root.is_symlink() else set[str]())
    known = {name for case in draft for name in case.files} | shipped
    return [(case, path) for case in draft for path in _named(case.request) if path in known and path not in case.files]


def fixture_error(misses: Sequence[tuple[DraftCase | Case, str]]) -> CodedError:
    """Return the `case-fixture-missing` error that lists each case and the fixture that it does not stage."""
    lines = "\n".join(f"- {case.identifier}: {path}" for case, path in misses)
    return CodedError("case-fixture-missing", "a request names a fixture that its case files do not stage, so the "
                      + f"task cannot read it:\n{lines}\nadd each file to the case files or the fixtures map, or fix "
                      + "the path in the request, then call run again; no model call ran")


def check_draft(contract: Contract, target: Path, draft: Sequence[DraftCase]) -> None:
    """Raise the first problem of `draft` before the case question: the helper input, the coverage, then the fixtures."""
    check_helper_input(contract, draft)
    check_coverage(target, draft)
    if misses := fixture_misses(target, draft):
        raise fixture_error(misses)


def reviewed_graders(contract: Contract, kinds: Iterable[str]) -> str | None:
    groups = {kind: contract.grader(kind).commands() for kind in dict.fromkeys(kinds)}
    if all(group.keys() <= {"argv"} for group in groups.values()):
        return grader_fingerprint({kind: group["argv"] for kind, group in groups.items() if group})
    return grader_fingerprint({f"{name}:{kind}": argv for kind, group in groups.items() for name, argv in group.items()})


def review_hash(contract: Contract, cases: Sequence[IntakeCase]) -> tuple[str, str | None]:
    """Bind the split, cases, contract and external grader files without running a command."""
    graders = reviewed_graders(contract, (case.kind for case in cases if case.scored))
    return approval_digest({"contract": contract.identity, "graders": graders, "cases": [c.data() for c in cases]}), graders
