"""The `run` entry point for tests that do not compare harnesses. It names the `claude` harness, because `run` has no default.

A test of the harness selection imports `run` from `skillz_experiments.run` instead.
"""
from __future__ import annotations

from functools import partial

from skillz_experiments.run import run as _run

run = partial(_run, adapter="claude")
