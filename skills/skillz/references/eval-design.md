# Design the eval set with the user

Read this before you add or change a case in `add`, `improve`, `wedge`, or `autoimprove`.
The user decides what the cases test. Then the user approves the whole set once, from one page.

## 1. Find the forks

A **fork** is an open choice that changes what a case tests or what counts as passing.
Test each open point: would two reasonable answers give different cases or different criteria?

- Yes, and the request, the skill, and the repo do not settle it: it is a fork. Ask the user.
- No: decide it yourself and record it (§ 3). Examples are the number of cases, the ids, and the fixture text.

With no forks, go to § 3. Do not invent a question.

## 2. Ask one fork at a time

Ask a fork before you write any case that depends on its answer. Ask first the fork that other forks depend on.
Put one fork in one message, then wait for the answer. Write full sentences that hold these four parts:

1. **Today**: what the skill does now, or what happens when nobody chooses.
2. **Example**: one real request, with real input.
3. **Options**: what the skill does with that example under each option, and which result the evals then mark down.
4. **Pick**: the option that you recommend, and its reason.

Example:

> Today the skill does not say what to do when one diff holds two unrelated changes, so runs differ.
> For example, a diff fixes a date bug and also renames a config key.
> The skill can stop and ask you to split the commit. The evals then mark down a run that writes one message.
> Or it can write one message that names both changes. The evals then mark down a run that stops.
> I recommend that it stops, because one message hides the rename from a person who reads the log.
> Which one do you want?

Do not send forks as a table or as a list of short labels. A label does not show the user what changes.
A question from the user is not an answer. Explain with another example, then ask the fork again.
When the user says that you can decide, use your pick and record it with `by: agent`.
An answer can open a new fork. Ask it before you write its cases.

**A delegated run** does not ask the user. It writes only the cases that no open fork changes.
It returns each fork to its parent with all four parts. The parent asks the user.

## 3. Record the choices and the wrong answers

Write them to `evals/design.json`. In an `autoimprove` run, write them to `RUN/cases.design.json`.
The eval format reference that `SKILL.md` lists gives the fields.

- `choices`: each fork with `by: user`, and each choice that you made with `by: agent`.
  Leave out a choice that the user would not notice in the cases, such as an id.
- `wrong_answers`: for each family, the plausible wrong answer that its cases must catch.
  Name what a careless run does, in one or two sentences. “The output is wrong” says nothing.

No judge and no task run reads this file. A wrong answer that no check or criterion rejects is a gap in the cases. Fix the cases.

## 4. Get one approval of the whole set

Skip this section when you add or change no case.

1. Build the page with a path outside the skill:

   ```bash
   python3 <this-skill-directory>/scripts/skillz-experiment.pyz review --target <skill-dir> --out <file>.html
   ```

2. Write the missing sentence for each family in `no_wrong_answer`. Then build the page again.
3. Give the user the path of the page and the full `case_hash` in one message. Name the families that you added or changed.
   Ask one question: does the user approve this whole set? Do not ask about each case or each family.
4. Wait for a clear yes. When the user asks for a change, make it, build the page again, and ask with the new hash.
5. Record the approval: run the same command with `--approve-cases HASH`. Use the hash that the user approved.
   It writes `approved` to `evals/design.json`. Make the `evals/` copy of `SKILL.md` § Evals first after this step.

On `cases-unapproved`, the hash does not match the set. The set changed after the user saw the page, or the hash has a typo. Nothing was recorded.
Give the user the `page` and the `case_hash` of the stop, and ask again. Never approve a hash for the user.

The hash covers each case, fixture, gate, grader script, rubric, wrong answer, and choice. A later change to one of them ends the approval.
`review` then reports `approval: changed`, and the page says so.
When a case proves wrong after the approval, fix it, tell the user, and get one approval of the new hash.

**In an `autoimprove` run**, do not run `review`. The `cases-unapproved` stop of `run` writes the page and names it in `page`.
The user approves its `case_hash` and the budget in one question, and `--approve-cases` takes that hash.
Until the baseline starts, a change to the draft, a choice, or a wrong answer ends that approval. `run` then stops again with a new page.

**A delegated run** returns the page path and the full hash to its parent. It never records an approval.
