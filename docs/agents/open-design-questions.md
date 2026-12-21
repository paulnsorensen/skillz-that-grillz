# Open design questions

Seven design questions about skillz are open. No record in `decisions/` settles any of them. This page lists each question in one line and gives no recommendation. Docs and code describe the current behavior only. Where they say "currently", the owner may still change it.

- #822: A journey run can measure a failure without finding an edit, and a search can find an edit without proving a better user result. The question is what shared test says that a multi-skill journey improved reliably.
- #749: A run without `--search` currently measures the baseline and makes no search call (#756); the search is an opt-in. The issue also lists modes that the search cannot use. The question is which of those modes to cut.
- #809: The quality search refuses the whole suite when one visible family averages 0.90 or more. The question is whether one passing family may block a search on a different failing rule.
- #810: By default, the unchanged skill stays selected unless another version passes the two-standard-error rule on validation. With `--nominate-on`, an eligible repair of one required journey criterion can be selected for confirmation while that verdict is inconclusive (ADR-049, experimental). The question is whether a gain confined to one validation case may displace the unchanged skill.
- #811: A valid family split can train on one branch of a rule and validate on another. PR #854 added a preview to `plan --multi-pass`: before a baseline, it counts the training and validation families that require each journey criterion ID, and the validation cases with no required criterion. The preview counts exact criterion IDs; it does not infer shared rules and does not change the split. The question is how a run shows that a journey decision is untested in validation.
- #747: The family split can leave train and validation with no headroom, and the run searches anyway. The question is what the run does in that case.
- #860: On hosts that honor its user-only flags, the skill loads only when a user types `/skillz`. Gemini CLI reads neither flag, and its model can load the skill when a task matches the description. The question is whether the skill may load without an explicit command.

The measured facts behind each question are in the issue of the same number. The rules in force are in `decisions/`, mainly `decisions/skillz-autoimprove.md`.
