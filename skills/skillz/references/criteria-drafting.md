# Draft the case criteria

Each judged case needs `expected.criteria`. The runner stops with `case-criteria-missing` when a judged case has none.
This reference gives the steps to draft them. It needs only the files that `skills/skillz` bundles.

## The criterion shape

`expected.criteria` is a list of objects with these fields:

- `id`: a unique name in the case.
- `text`: one EARS statement. It has at most one leading `WHEN`, `WHILE`, `IF`, or `WHERE` clause, then `THE <subject> SHALL <response>`.
- `must`: `true` for a dealbreaker. The default is `false`.
- `from`: an optional source item, such as `assertion:2`, `must:0`, `must_not:1`, `questions`, `final_stop`, or `expected_output`.

The runner stops with `case-criteria-invalid` when a `text` is not EARS or an `id` repeats. The stop names the case and the criterion.

```json
{
  "id": "asks-before-edit",
  "text": "WHEN the request names a file that does not exist THE skill SHALL ask the user for the path before it edits.",
  "must": true,
  "from": "assertion:2"
}
```

## Write criteria that the run can show

The judge grades only what it sees. It sees the request, the case files, the final answer, the output files, and the reference.
A judge of an ordinary case also sees shell commands from available completed command records, in event order, with their exit codes but no output.
A non-zero exit code reports an error, which may include a refusal. A null exit code means no usable status was recorded. Neither value alone distinguishes a failure from a refusal.
A missing command does not prove that it was never attempted. An `omitted_steps` entry counts records that the trace leaves out and does not show what ran.
A journey judge also sees the brief and the transcript.
On the `claude` and `codex` harnesses, it also sees the task trace: the task's messages and tool calls with their output, by turn.
A `command` harness journey has no trace.
A criterion about work that leaves no trace, no output file, and no reply text cannot pass. As a `must`, it scores the case 0.

A JSON answer does not create a workspace file. If a task criterion requires an output file, the task must create it with an available, permitted writer and verify that it exists.
Declare `Write` in the contract `surface.tools` when the task needs that tool. A task may use `Bash` for a workspace output only when that tool is available and the write is permitted.
Do not require an output file when the task can only reply with JSON text.

The task sandbox has no network. It also limits sub-agents:

- A task role starts a sub-agent only when the contract `surface` declares the `Agent` tool in `tools`.
- The Codex task role then runs sub-agents in a `journey` case only. It cannot run a named agent file from `surface.agents`.
  Without the declaration, the runner sets `agents.enabled=false` and `features.multi_agent=false`.
- The Claude task role also needs the agent files in `agents` to start a named agent.
  The runner has no live test of a Claude sub-agent in the sandbox yet.

Do not write a criterion that needs a sub-agent, such as a review round in a fresh agent, when the contract does not declare `Agent`.
Grade what the skill can show without one, such as a declared inline fallback and its result.
A criterion that needs a named agent file holds only on the Claude task role.

## Steps

1. **Convert the source fields.** Turn each `assertions` item, the `expected_output`, and each journey `must`, `must_not`, `questions`, and `final_stop` item into a criterion.
   Set `from` to the source item. Keep the source fields verbatim. Do not delete or reword them.
   For a journey, first write a check for each item that code can decide. The `Write the checks` section of the experiments reference explains the sort.
   Such an item needs no criterion, with two exceptions. Each scored journey needs at least one criterion.
   A rule that must hold needs a criterion or a gate file too.
   A check that the run cannot prove is `null`, and a `null` does not fail the case.
2. **Read the skill files.** Read `SKILL.md` and each reference that it routes to. Add a criterion for each rule that a case can refute.
3. **Mine past sessions for friction.** Follow the session-mining steps in the `Check the files offline` section of the experiments reference.
   Turn each correction, retry, or failed tool call into a criterion.
4. **Run an optional research pass.** If `/briesearch` is installed, you can use it to find how others judge this kind of skill.
   Without it, skip this step. The other steps do not depend on it.
5. **Ask the forks one at a time.** A fork is a design choice that changes the criteria. An example is a strict or a loose reading of a rule.
   Follow the eval design reference that `SKILL.md` lists. It says what each question must show.
   If one fork needs a longer discussion and `/mold` is installed, you can offer it for that fork.
6. **Record deferred picks as agent-decided.** When the user defers a fork, use your pick. Record it with `by: agent`, so that the review page lists it.
7. **Ask later forks too.** A fork can appear later, for example while you read the skill files. Ask it before you write the criteria that depend on it.
8. **Read the last run's `criteria_flags`.** When an earlier run has a `report.json`, read its `criteria_flags`.
   An entry has `criterion`, `reason`, and `case_id`, because a criterion `id` is unique only inside one case.
   A `spread` entry also has `arm` and `levels`: the level spreads by 2 or more across repeats of one arm and case.
   A `partly-met` entry also has `level_2` and `outcomes`: level 2 in at least half of the case outcomes for the criterion.
   Reword or split each flagged criterion. To find the cause, offer the user the session analytics that this skill bundles.
   If the user accepts, follow the analytics ceremony reference that `SKILL.md` lists, and look for the flagged behavior in past sessions of the target skill.
9. **Mark `must` only for dealbreakers.** A `must` criterion at level 1 or 2 scores the case 0. Leave `must` false for every other criterion.
   Keep each criterion to one EARS statement. Split a statement that holds two requirements.
