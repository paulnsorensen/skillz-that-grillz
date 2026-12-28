"""An explicit skillz contract for the tests whose subject does not read a target's own contract."""
from __future__ import annotations

from skillz_experiments._contract import Contract, Grader, Helper

HELPER_FIXTURES: tuple[dict[str, object], ...] = (
    {"input": "---\nname: contract\ndescription: Inspect\n---\n# Body\n[Guide](references/guide.md)\n",
     "returncode": 0,
     "output": {"schema_version": 4, "advisory_sentences": [], "frontmatter_keys": ["description", "name"],
                "body_line_count": 2,
                "local_link_targets": ["references/guide.md"], "long_sentences": []}},
    {"input": "---\nname: contract\n---\n[Escape](../secret)\n", "returncode": 3, "output": None,
     "error": {"error": "inspect: link escapes package", "exit_code": 3}},
)
SKILLZ_CONTRACT = Contract(
    "skillz", "$skillz audit", {"inspection": Grader("exact-json"), "audit": Grader("audit")},
    Helper("scripts/inspect-skill.pyz", "fixture.md", HELPER_FIXTURES))
KINDS = SKILLZ_CONTRACT.grader_types()
