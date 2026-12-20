from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._cases import mapping
from skillz_experiments._cli import main
from skillz_experiments.search import Progress, request

STEPS = """Choose the best findings.
1. Count the rows per region.
2. Write a Python snippet that counts the records.
- Sort the selected IDs by priority.
Run python3 scripts/totals.py
Parse the JSON with scripts/parse.py
Never filter the rows.
~~~python
Filter these rows.
~~~
```
Count the rows.
```
Validate the design.
"""


def test_plan_flags_fixed_work_even_if_editing_helpers_is_disabled(
        tmp_path: Path, make_target: Callable[..., Path], capsys: pytest.CaptureFixture[str]) -> None:
    target = make_target(tmp_path, helper=True)
    skill = target / "SKILL.md"
    with skill.open("a") as handle:
        _ = handle.write("\n" + STEPS)
    start = skill.read_text().splitlines().index("Choose the best findings.") + 1
    for args, sources in [([], ["scripts/echo.py"]), (["--edit", "prose"], [])]:
        assert main(["plan", "--target", str(target), *args]) == 0
        report = mapping(cast(object, json.loads(capsys.readouterr().out)))
        hints = mapping(mapping(report["preview"])["offload"])
        assert hints == {"sites": [{"path": "SKILL.md", "line": start + offset, "operation": op}
                                   for offset, op in enumerate(("count", "count", "sort"), 1)],
                         "new_cli": False, "helper_sources": sources}


def test_reflection_gives_bounded_pointers_not_instructions_or_new_permissions() -> None:
    name = "references/untrusted.md"
    for helper in ("@new-cli", "@wedge/pkg/commands.py", "scripts/echo.py"):
        parts = {name: "Filter the records.\n" * 10, "SKILL.md": "Parse the JSON.", helper: ""}
        prompt, schema = request("prose+cli", parts | {"hidden.md": STEPS}, {}, list(parts),
                                 progress=Progress(spent=0, planned=100, proposal=1))
        head, label, data = prompt.splitlines()
        assert label == "UNTRUSTED DATA (JSON):" and name not in head
        assert "Reuse" in head and "approval" in head and "offload_sites" in head
        assert ("@app.default" in head) == helper.startswith("@")
        assert ("@new-cli" in head) == (helper == "@new-cli")
        assert json.loads(data)["offload_sites"] == [{"path": "SKILL.md", "line": 1, "operation": "parse"},
            *[{"path": name, "line": i, "operation": "filter"} for i in range(1, 5)]]
        assert "offload_sites" not in mapping(schema["properties"])
    prose, _ = request("prose", {"SKILL.md": STEPS}, {}, ["SKILL.md"], progress=Progress(spent=0, planned=100, proposal=1))
    assert "offload_sites" not in prose and "@app.default" not in prose


def test_bundled_init_wraps_the_documented_selection_without_a_host_project(tmp_path: Path) -> None:
    skill = Path(__file__).resolve().parents[4] / "skills/skillz"
    archive = skill / "scripts/fromargs.pyz"
    source = (skill / "references/fromargs.md").read_text().split("```python\n", 1)[1].split("```", 1)[0]
    handler, out = tmp_path / "pick.py", tmp_path / "selected.py"
    _ = handler.write_text(source)
    init = subprocess.run([sys.executable, "-I", str(archive), "init", str(out), "--handler", str(handler)],
                          capture_output=True, text=True, cwd=tmp_path, timeout=15)
    assert init.returncode == 0 and not init.stderr, init.stderr
    assert json.loads(init.stdout)["entry"] == "selected:main"
    assert '# dependencies = ["fromargs>=0.2,<0.3"]' in out.read_text()
    data = tmp_path / "findings.json"
    for content, status, expected in [
        ('{"other":["excluded"],"ship":["threshold","boundary"]}', 0, ["threshold", "boundary"]),
        ('{"ship":[]}', 0, []), ('{"other":["excluded"]}', 2, []),
        ('{"ship":"oops"}', 3, []), ('{"ship":[1]}', 3, []), ('{', 3, []),
    ]:
        _ = data.write_text(content)
        results = [subprocess.run([sys.executable, "-I", str(out), str(data), "--key", "ship"],
                                  capture_output=True, text=True, cwd=tmp_path.parent, timeout=15) for _ in range(2)]
        first, second = results
        assert first.returncode == second.returncode == status, first.stderr
        assert (first.stdout, first.stderr) == (second.stdout, second.stderr)
        if status == 0:
            assert json.loads(first.stdout) == expected and not first.stderr
        else:
            assert not first.stdout and json.loads(first.stderr)["exit_code"] == status
