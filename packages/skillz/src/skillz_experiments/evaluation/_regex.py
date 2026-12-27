"""Search text with the regular expression of an author, in a child process with a deadline.

Only the main thread of a process can stop a running match, so an unlucky pattern on a long reply could otherwise hang a paid run.
"""
from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Sequence
from typing import cast

SECONDS, EACH = 10.0, 2.0  # The limit for all the texts of one search, and for one text.
# After the limit for all the texts, each text left still gets a moment, so a slow text does not hide a match in the next one.
_SEARCH = """
import json, re, signal, sys, time

def stop(*_):
    raise TimeoutError

pattern, texts, seconds, each = json.load(sys.stdin)
signal.signal(signal.SIGALRM, stop)
end, answers = time.monotonic() + seconds, []
for text in texts:
    try:
        signal.setitimer(signal.ITIMER_REAL, max(0.01, min(each, end - time.monotonic())))
        match = re.search(pattern, text, re.MULTILINE)
        signal.setitimer(signal.ITIMER_REAL, 0)
        answers.append(match and match.group(0))
    except TimeoutError:
        answers.append(False)
json.dump(answers, sys.stdout)
"""


def search(pattern: str, texts: Sequence[str]) -> tuple[dict[int, str], list[int]]:
    """Return the first match of each text by its place, and the places of the texts whose search did not finish.

    `^` and `$` match at each line.
    """
    if not texts:
        return {}, []
    try:
        done = subprocess.run([sys.executable, "-I", "-S", "-c", _SEARCH], input=json.dumps([pattern, list(texts), SECONDS, EACH]),
                              capture_output=True, text=True, timeout=SECONDS + 5 + len(texts) / 50, check=True)
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
        return {}, list(range(len(texts)))
    answers = cast(list[str | bool | None], json.loads(done.stdout))
    return ({place: answer for place, answer in enumerate(answers) if isinstance(answer, str)},
            [place for place, answer in enumerate(answers) if answer is False])
