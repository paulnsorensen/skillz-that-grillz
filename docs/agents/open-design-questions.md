# Open design questions

Seven design questions about skillz are open. No record in `decisions/` settles any of them. This page lists each question in one line and gives no recommendation. Docs and code describe the current behavior only. Where they say "currently", the owner may still change it.

- #822: A journey run can measure a failure without finding an edit, and a search can find an edit without proving a better user result. The question is what shared test says that a multi-skill journey improved reliably.
- #749: A default run does the work of a search that it often cannot use. The question is whether measurement should be the default and the search an opt-in, and which modes to cut.
- #809: The quality search refuses the whole suite when one visible family averages 0.90 or more. The question is whether one passing family may block a search on a different failing rule.
- #810: The unchanged skill stays selected unless another version passes the two-standard-error rule on validation. The question is whether a gain confined to one validation case may displace it.
- #811: A valid family split can train on one branch of a rule and validate on another. The question is how a run shows that a journey decision is untested in validation.
- #747: The family split can leave train and validation with no headroom, and the run searches anyway. The question is what the run does in that case.
- #860: The skill loads only when a user types `/skillz`. The question is whether it may load without an explicit command.

The measured facts behind each question are in the issue of the same number. The rules in force are in `decisions/skillz-autoimprove.md`.
