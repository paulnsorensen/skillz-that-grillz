"""Shared inputs and synchronization for the `CheckMemo` tests."""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import TypeVar, final, overload

import pytest
from typing_extensions import override

from skillz_experiments._cases import Case, load_cases
from skillz_experiments._contract import Contract, parse
from skillz_experiments.evaluation import CheckMemo, CheckResult

SKILL = "echo-skill"
HELPER = {"path": "scripts/echo.py", "input": "input.md",
          "fixtures": [{"input": "hi", "returncode": 0, "output": {"ok": True}}]}


def contract(*, helper: bool = False) -> Contract:
    data: dict[str, object] = {"schema_version": 1, "status": "approved", "skill": SKILL,
                               "invocation": f"${SKILL} run", "kinds": {"echo": {"grader": "exact-json"}}}
    if helper:
        data["helper"] = HELPER
    return parse(data, "skill")


def cases(tmp_path: Path, rules: Contract) -> list[Case]:
    items = [{"id": name, "family": name, "split": "train", "kind": "echo", "request": "Echo.", "files": {},
              "expected": {"echo": "hello"}, "provenance": "test", "provider_approved": True} for name in ("a", "b", "c")]
    path = tmp_path / "cases.json"
    _ = path.write_text(json.dumps({"schema_version": 1, "cases": items}))
    return load_cases(path, rules.grader_types())


_RESULT = TypeVar("_RESULT")


@final
class CheckRace:
    """Hold a real memo check until every competing thread has read the empty cache."""

    def __init__(self, memo: CheckMemo, monkeypatch: pytest.MonkeyPatch, *, parties: int, wait: float) -> None:
        self._wait = wait
        self._gate = threading.Event()
        self._ready = threading.Event()
        self._arrived = threading.Event()
        readers: set[int] = set()
        tracking = threading.Lock()
        arrived = self._arrived

        class ObservedCache(dict[str, CheckResult]):
            @overload
            def get(self, key: str, default: None = None, /) -> CheckResult | None: ...
            @overload
            def get(self, key: str, default: CheckResult, /) -> CheckResult: ...
            @overload
            def get(self, key: str, default: _RESULT, /) -> CheckResult | _RESULT: ...

            @override
            def get(self, key: str, default: _RESULT | None = None, /) -> CheckResult | _RESULT | None:
                result = super().get(key, default)
                if result is None:
                    with tracking:
                        readers.add(threading.get_ident())
                        if len(readers) == parties:
                            arrived.set()
                return result

        monkeypatch.setattr(memo, "_results", ObservedCache())

    def hold_check(self) -> None:
        self._ready.set()
        assert self._gate.wait(2 * self._wait), "the checker was not released"

    def wait_for_checker(self) -> None:
        assert self._ready.wait(self._wait), "the checker did not start"

    def release(self) -> None:
        self.wait_for_checker()
        assert self._arrived.wait(self._wait), "competing checkers did not all read the empty cache"
        self._gate.set()
