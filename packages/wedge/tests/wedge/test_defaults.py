"""AC-W10: a ``wedge.toml`` in a discovery root supplies defaults for every skill beside it."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import pytest

from wedge._config import ConfigError, defaults_path, load_config
from wedge._key import compute_key

SKILLS = Path("skills")


def _split_defaults(consumer: Path) -> Path:
    """Move ``hello``'s ``project`` into ``skills/wedge.toml``."""
    skill = consumer / SKILLS / "hello"
    lines = (skill / "wedge.toml").read_text().splitlines()
    own = [line for line in lines if line.startswith(("name =", "entry =", "source ="))]
    shared = [line for line in lines if line.startswith("project =")]
    assert len(own) == 3 and len(shared) == 1, lines
    _ = (skill / "wedge.toml").write_text("\n".join(own) + "\n")
    _ = (consumer / SKILLS / "wedge.toml").write_text("\n".join(shared) + "\n")
    return skill


@pytest.mark.ac("wedge-skill-packaging:AC-W10")
def test_shared_defaults_fill_in_what_a_skill_omits(
    tmp_path: Path, copy_consumer: Callable[[Path], Path]
) -> None:
    consumer = copy_consumer(tmp_path / "consumer")
    before = load_config(consumer / SKILLS / "hello")

    skill = _split_defaults(consumer)

    assert load_config(skill) == before


@pytest.mark.ac("wedge-skill-packaging:AC-W10")
def test_a_skill_overrides_a_shared_default(
    tmp_path: Path, copy_consumer: Callable[[Path], Path]
) -> None:
    consumer = copy_consumer(tmp_path / "consumer")
    skill = _split_defaults(consumer)
    shared = consumer / SKILLS / "wedge.toml"
    _ = shared.write_text(shared.read_text() + 'groups = ["shared"]\n')
    assert load_config(skill).groups == ("shared",)
    own = skill / "wedge.toml"
    _ = own.write_text(own.read_text() + 'groups = ["own"]\n')

    assert load_config(skill).groups == ("own",)


@pytest.mark.ac("wedge-skill-packaging:AC-W10")
def test_shared_defaults_may_not_name_a_skill(
    tmp_path: Path, copy_consumer: Callable[[Path], Path]
) -> None:
    consumer = copy_consumer(tmp_path / "consumer")
    _ = (consumer / SKILLS / "wedge.toml").write_text('name = "hello"\nentry = "hello:main"\n')

    with pytest.raises(ConfigError, match="must not set entry, name"):
        _ = load_config(consumer / SKILLS / "hello")


@pytest.mark.ac("wedge-skill-packaging:AC-W10")
def test_a_cli_nested_in_a_skill_ignores_the_skills_own_manifest(
    tmp_path: Path, copy_consumer: Callable[[Path], Path]
) -> None:
    """``skills/hello/tool/`` sits in a skill, so ``skills/hello/wedge.toml`` is not its defaults."""
    consumer = copy_consumer(tmp_path / "consumer")
    hello = consumer / SKILLS / "hello"
    _ = (hello / "SKILL.md").write_text("---\nname: hello\n---\n")
    nested = hello / "tool"
    nested.mkdir()
    manifest = [
        'name = "tool"',
        'entry = "hello:main"',
        'source = "../hello.py"',
        'project = "../../.."',
    ]
    _ = (nested / "wedge.toml").write_text("\n".join(manifest) + "\n")

    assert defaults_path(nested) is None
    config = load_config(nested)
    assert (config.name, config.entry) == ("tool", "hello:main")


@pytest.mark.ac("wedge-skill-packaging:AC-W10")
def test_shared_defaults_are_part_of_the_key(
    tmp_path: Path, copy_consumer: Callable[[Path], Path]
) -> None:
    consumer = copy_consumer(tmp_path / "consumer")
    skill = _split_defaults(consumer)
    before = compute_key(skill, load_config(skill))

    shared = consumer / SKILLS / "wedge.toml"
    _ = shared.write_text(shared.read_text() + "# a comment changes the digest\n")

    assert compute_key(skill, load_config(skill)) != before


@pytest.mark.ac("wedge-skill-packaging:AC-W10")
def test_a_dot_skill_dir_reads_the_parent_directorys_defaults(
    tmp_path: Path, copy_consumer: Callable[[Path], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A relative skill_dir like ``.`` must not read its own file as its defaults."""
    consumer = copy_consumer(tmp_path / "consumer")
    skill = _split_defaults(consumer)
    monkeypatch.chdir(skill)

    assert load_config(Path(".")) == load_config(skill)


@pytest.mark.ac("wedge-skill-packaging:AC-W10")
def test_a_symlinked_skill_reads_the_real_parents_defaults(
    tmp_path: Path, copy_consumer: Callable[[Path], Path]
) -> None:
    consumer = copy_consumer(tmp_path / "consumer")
    skill = _split_defaults(consumer)
    alias = tmp_path / "alias"
    alias.symlink_to(skill, target_is_directory=True)

    assert load_config(alias) == load_config(skill)
