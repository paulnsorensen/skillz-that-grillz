# Checking delivered helpers

The task gate runs the delivered helper in the grader sandbox before model judgment.
A failed check scores zero and skips the judge. Other tasks go straight to the judge.

- **Catalog:** Only the task with `evals/files/catalog.csv` as input requires the Python helper.
  The gate checks the command in the edited skill and runs the helper from the skill directory.
  It checks the counts on the original, changed and header-only files. It also checks both streams
  and the exit status: 0 for success, 2 for no argument and 3 for a missing region column.
  The task needs Python 3.11 or later, not `uv`. The separate `declined-fromargs` case still permits a shell pipeline.
- **Notes:** The gate runs the command from outside the skill directory. It checks repeated tags in
  immediate Markdown files, ignores nested notes, and tests tied counts and empty input.

Before a live baseline for the **uv notes case**, check the runtime in the **grader sandbox**.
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
