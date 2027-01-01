"""Offline command adapter. One instruction benefits one task and hurts another."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import cast

from command import respond
from vendor_common import USAGE, execute, untrusted_payload, verdicts


def main() -> None:
    request = cast(dict[str, object], json.load(sys.stdin))
    log = Path(sys.argv[1]) / "vendor.jsonl"
    response: dict[str, object]
    if request["operation"] != "infer":
        response = respond(request)
        role = request["operation"]
    else:
        prompt = str(request["prompt"])
        response = {"schema_version": 1, "operation": "infer", "trace": [], "usage": USAGE}
        if "load_marker" in cast(dict[str, list[str]], request["response_schema"])["required"]:
            role = "task"
            skill = Path(str(request["workspace"])) / ".agents/skills" / str(request["skill_name"])
            command = ["cat", f".agents/skills/{skill.name}/SKILL.md"]
            code, instructions, _ = execute(command, Path(str(request["workspace"])))
            response["trace"] = [{"argv": command, "exit_code": code}]
            upper = "Uppercase." in instructions
            text = "FIXED" if "constant" in prompt else "ABC" if upper else "abc"
            response["answer"] = {"load_marker": (skill / "EXPERIMENT_MARKER").read_text(),
                                  "result_json": json.dumps({"text": text})}
            if not upper:
                response["usage"] = None
        else:
            role = "judge"
            data = untrusted_payload(prompt)
            expected = cast(dict[str, object], data["reference"])
            assert expected["assertions"] == ["Preserve the data."]
            correct = cast(object, json.loads(str(data["answer"]))) == {"text": expected["expected_output"]}
            response["answer"] = verdicts(expected, 4 if correct else 1)
    with log.open("a") as stream:
        _ = stream.write(json.dumps({"role": role, "request": request}) + "\n")
    print(json.dumps(response))


if __name__ == "__main__":
    main()
