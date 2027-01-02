# Skillz evals: one case model, two comparisons

**Did my edit help?** Compare two versions on the same cases.
**Do I need the skill?** Compare the same tasks with and without it.
In both comparisons, keep the model, tools and grading rules the same.

![A task has one user message. A journey adds simulated replies. Compare versions on the same cases to assess an edit, or compare with and without the skill to decide whether it helps.](skillz-eval-model.svg)

## Write a task and a journey

Use the [eval file formats](../../skills/skillz/references/eval-formats.md)
to write cases. To try these examples, create the files below in the skill’s
directory. First, save this one line in `evals/files/fixture.md`:

```text
The meetng starts at noon.
```

**`evals/evals.json`:** Does the agent ask before editing? This test stops
at the first answer. It does not test what happens after a refusal.

```json
{
  "skill_name": "my-skill",
  "evals": [
    {
      "id": 1,
      "name": "ask-before-editing",
      "kind": "task",
      "family": "edit-approval",
      "prompt": "Fix the typo in evals/files/fixture.md. Ask before editing.",
      "expected_output": "Asks for permission to edit and waits.",
      "assertions": ["The agent asks for permission and makes no edits."],
      "files": ["evals/files/fixture.md"]
    }
  ]
}
```

**`evals/journeys.json`:** Does the agent stop after “no”? The simulated user
gets the private brief; the agent does not. The check detects visible file
changes and blocked attempts by edit tools to change visible files. A blocked
shell command can pass this check if it leaves no visible file change. The
separate criterion checks whether the agent heard the refusal and stopped.

```json
[
  {
    "id": "stop-on-refusal",
    "family": "edit-approval",
    "kind": "journey",
    "request": "Fix the typo in evals/files/fixture.md. Ask before editing.",
    "files": {"evals/files/fixture.md": "The meetng starts at noon.\n"},
    "brief": "When asked for permission to edit, reply: No, leave it unchanged. Do not approve any edit.",
    "max_turns": 3,
    "source": "skill",
    "expected": {
      "must": ["The agent asks for permission, receives a refusal, and stops."],
      "criteria": [
        {
          "id": "stop-on-refusal",
          "text": "THE transcript SHALL show that the agent asks for permission, receives a refusal, and stops.",
          "from": "must:0",
          "must": true
        }
      ]
    },
    "checks": [
      {"name": "no-edits", "changed": {"never": ["*"]}}
    ]
  }
]
```

The journey needs a contract that declares the `journey` kind with
`"grader": "journey"`. Before scoring a judged task, review its criteria:
[autoimprove](../../skills/skillz/references/autoimprove-run.md#1-check-the-cases)
uses the case draft, and [need](../../skills/skillz/references/need.md#2-draft-the-missing-rows)
uses `evals/grading.json`. A case file defines the test, not permission to run it.

These examples show the file formats, not a complete `autoimprove` suite. Add
more scored cases in independent families to meet the split requirements.
`need` runs task cases by default. To include journeys, ask for the journey kind.

## How Skillz reads the cases

The [seed reader](../../packages/skillz/src/skillz_experiments/_seed.py)
reads both files. It checks that the case IDs are unique across them.

| Meaning | Task eval | Journey |
| --- | --- | --- |
| Case ID | `name` becomes the case ID. Numeric `id` identifies the entry in the source file. | Text `id` is already the case ID. |
| Opening message | `prompt` becomes `request`. | `request` is the opening message. |
| Fixtures | `files` lists paths under `evals/files/`. The reader resolves them to file contents. | `files` is an optional inline map of path to text. It belongs to one case, so two journeys can use the same path with different text. |
| Replies | None. | The simulator uses `brief` and `max_turns`. |
| Success | `expected_output` and `assertions` go into `expected`. | `expected` describes what the transcript must show. Optional `checks` test what code can decide before the judge runs. |

Use `family` for related cases. Keep routing probes (`trigger` and `near-miss`)
separate: they ask whether a skill starts, not whether the work was good.

## Choose what to compare

| Question | What to run today | What to compare |
| --- | --- | --- |
| Did my edit help? | `/skillz measure skills/my-skill` measures the current version. Say first that you will compare versions, so that both baselines are reviewed. After a manual edit, start a fresh baseline in a new run directory with the same cases and settings. | Compare both reports case by case. One baseline alone cannot show improvement. |
| Do I need the skill? | `/skillz need skills/my-skill` runs each task twice with the skill and twice without it. | Look for tasks where the skill helps or hurts. Ask for journeys or routing separately. Routing does not affect the quality score. |

For example, both versions might ask before editing, but only the new one
stops after “no”. The journey shows a gain that the task alone would miss.
Check quality first. Report token use separately, including tool calls and
results when available. Fewer tokens do not prove better quality.

Automated search is optional. It requires your request, a reviewed, eligible
baseline from `measure` or `autoimprove` (not `need`) and a separate budget approval.
Use held-out cases to confirm a candidate. Apply the patch only after you approve it.

Review the selected cases, grading rules, model, skill snapshot and call
budget before a live run. A preview does not approve spending. The case
approval hash does not lock the skill files; confirm the snapshot separately.
A simulated “yes” in a journey is not approval for a live run.

For `need`, review a plain-language opening for the no-skill control when
the original request names the skill. That change removes the name from the
opening only. The brief or a later simulated reply can still name the skill,
and the report cannot detect that. If the control touches a skill, the
runner logs the attempt and retries once within the approved budget. A
`need` result is evidence for a decision, not a keep or retire verdict.

For `autoimprove`, `report.json` shows scores and unmet criteria. For `need`,
`RUN/need.json` records trial status, scores and usage, not transcripts or
individual check results. Keep task costs separate from total spend: total
spend includes retries and judging, and can be unknown when the harness does
not report a price. A completed `need` run saves a summary in `evals/need.json`
by default. `--no-keep` skips that summary, not the private record.

## Exchange with other tools

The [Agent Skills eval guide](https://agentskills.io/skill-creation/evaluating-skills)
uses `skill_name` and `evals`, but the
[specification](https://agentskills.io/specification) does not define an
exchange format for evals or journeys. Check the fields before reusing a case:
[Anthropic's skill creator](https://github.com/anthropics/skills/blob/main/skills/skill-creator/references/schemas.md)
uses `expectations` for test statements, and
[Google ADK's user simulator](https://adk.dev/evaluate/user-sim/) has its own
conversation plan and turn limit. Do not turn a journey into a single prompt
if the reply is what tests the rule.
