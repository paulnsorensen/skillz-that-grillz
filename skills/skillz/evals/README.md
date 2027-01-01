# Checking the tag-counter cases

The task gate runs only for the notes fixture. It launches the command in the delivered skill from outside its directory.
It checks repeated tags in immediate Markdown files, ignores nested notes, and tests tied counts and empty input. Other tasks go to the judge as before.

Both deployments have Python 3.11 or later without uv. One permits a runtime. The other requires the standard library.
The gate runs with site packages disabled and no tools on PATH. It needs no extra mounts or package cache.
The task must deliver its own runtime when the case requires one.
The runner carries an exact copy of a frozen `scripts/*.pyz` into the grader, not into the judge prompt.
A missing or changed runtime fails the delivery. The grader never fills in a missing archive.
Replay both paths offline with `test_skillz_tag_counter.py` before a live baseline.
Do not share holdout results with a candidate or optimizer.

Only a live run tests the skill's instructions. Do not write fake transcripts.
Move fixed work into `scripts/` (see [fromargs](../references/fromargs.md)) and test that code offline.
