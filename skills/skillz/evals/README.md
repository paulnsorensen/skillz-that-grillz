# Checking the tag-counter cases

The task gate runs only for the notes fixture. It launches the command in the delivered skill from outside its directory.
It checks repeated tags in immediate Markdown files, ignores nested notes, and tests tied counts and empty input. Other tasks go to the judge as before.

Before a live baseline, check the runtime in the **grader sandbox**.
It needs Python 3.11 or later, `uv` and the wheels for `fromargs>=0.2,<0.3` and its dependencies, without network access.
For a Claude sandbox with a system-only path, prepare a dedicated directory with the executable at `/opt/skillz-evals/uv`
and only the required wheels in `/opt/skillz-evals/wheels/`. Use `--sandbox-read /opt/skillz-evals`.
Do not mount a personal cache. A harness that already exposes `uv` with its offline dependencies needs no extra mount.
If the trusted import probe fails, the runner records an unscored `evaluation-failed` outcome and skips the judge.
Restore the offline runtime and resume to retry the missing slot. A broken helper still scores zero.
The live runner stages fresh fixtures and captured files in a separate sandbox.
Do not share holdout results with a candidate or optimizer.

Only a live run tests the skill's instructions. Do not write fake transcripts.
Move fixed work into `scripts/` (see [fromargs](../references/fromargs.md)) and test that code offline.
