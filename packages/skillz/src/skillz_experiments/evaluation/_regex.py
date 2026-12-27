"""Search text with the regular expression of an author, in a child process with a deadline.

Python cannot stop a running match, so an unlucky pattern on a long reply could otherwise hang a paid run.
"""
from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Sequence
from typing import cast

SECONDS = 10.0
_SEARCH = ("import json, re, sys\n"
           "pattern, texts = json.load(sys.stdin)\n"
           "found = [re.search(pattern, text, re.MULTILINE) for text in texts]\n"
           "json.dump([match and match.group(0) for match in found], sys.stdout)")


class Unproved(Exception):
    """The run does not prove the answer of a check. The text says why."""


def search(pattern: str, texts: Sequence[str]) -> list[str | None]:
    """Return the first match in each text, or None. `^` and `$` match at each line. Raise `Unproved` at the deadline."""
    if not texts:
        return []
    try:
        done = subprocess.run([sys.executable, "-I", "-S", "-c", _SEARCH], input=json.dumps([pattern, list(texts)]),
                              capture_output=True, text=True, timeout=SECONDS, check=True)
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
        raise Unproved(f"the search for {pattern!r} did not finish; the limit is {SECONDS:g} seconds") from None
    return cast(list[str | None], json.loads(done.stdout))
