"""The `need` entry point for tests that do not compare harnesses. It names the `claude` harness, because `need` has no default.

A test of the harness selection calls `_need.need` directly instead.
"""
from __future__ import annotations

from functools import partial

from skillz_experiments.run import _need

need = partial(_need.need, adapter="claude")
