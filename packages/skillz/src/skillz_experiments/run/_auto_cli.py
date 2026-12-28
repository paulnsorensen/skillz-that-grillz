"""Build the first fromargs target from a standalone, locked project."""
from __future__ import annotations

import hashlib
import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import lru_cache, partial
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

from wedge import (ConfigError, SiteLayer, WedgeConfig, build_from_layer, bundle_path, layer_import_names,
                   open_site_layer, populate_site_layer)

from skillz_experiments._candidate import NEW_CLI, Candidate
from skillz_experiments._cases import CodedError, digest, mapping
from skillz_experiments._new_cli import NewCli, parse_value, validate_cli
from skillz_experiments.run._record_fields import field, text_field
from skillz_experiments.run._resume import implicit_token_policy
from skillz_experiments.run._wedge_targets import BuildFailed, Rebuilder, mcp_text, reopen

_PROJECT_FILES = ("pyproject.toml", "uv.lock")


def available(root: Path) -> bool:
    """Do not replace or inherit user build configuration."""
    return not any(os.path.lexists(root / name) for name in (*_PROJECT_FILES, "wedge.toml", "uv.toml")) and not (
        os.path.lexists(root.parent / "wedge.toml"))


def project_files() -> dict[str, str]:
    resources = files("skillz_experiments").joinpath("run")
    return {name: resources.joinpath(f"offload-{name}").read_text(encoding="utf-8") for name in _PROJECT_FILES}


def _target(cli: NewCli) -> WedgeConfig:
    return WedgeConfig(cli.name, f"{cli.package}:main", f"src/{cli.package}")


def expansion(cli: NewCli, project: dict[str, str]) -> dict[str, str]:
    config = _target(cli)
    manifest = "".join(f'{key} = "{value}"\n' for key, value in (
        ("name", config.name), ("entry", config.entry), ("source", config.source),
        ("project", config.project)))
    return project | {"wedge.toml": manifest, cli.path: cli.module}


def _build(layer: SiteLayer, cli: NewCli) -> bytes:
    try:
        with TemporaryDirectory(prefix="skillz-auto-cli-") as scratch:
            root = Path(scratch)
            module = root / "source" / cli.package / "__init__.py"
            module.parent.mkdir(parents=True)
            _ = module.write_text(cli.module, encoding="utf-8")
            return build_from_layer(layer, root / "source", _target(cli), root / "out").read_bytes()
    except (ConfigError, ValueError, OSError, subprocess.SubprocessError) as error:
        raise BuildFailed(cli.name, str(error)) from None


def saved_project(directory: Path, recorded: object) -> dict[str, str]:
    """Read the exact approved project bytes, including for export by a newer engine."""
    try:
        paths = [directory / name for name in _PROJECT_FILES]
        if directory.is_symlink() or any(path.is_symlink() or not path.is_file() for path in paths):
            raise ValueError
        project = {path.name: path.read_bytes().decode("utf-8") for path in paths}
        if digest(project) != recorded:
            raise ValueError
    except (OSError, ValueError):
        raise CodedError("site-layer-drift", "the automatic fromargs project changed") from None
    return project


def _layer_seal(directory: Path, run_id: str) -> str:
    """Fingerprint the installed files and reject symlinks or other special entries."""
    root, key = directory / "layer", directory / "layer.key"
    if root.is_symlink() or not root.is_dir() or key.is_symlink() or not key.is_file():
        raise ValueError("the automatic fromargs layer or key is not a plain artifact")
    entries: dict[str, str] = {}
    for path in (key, *root.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError(f"unexpected automatic fromargs layer entry: {path.name}")
        fingerprint = "/"
        if path.is_file():
            with path.open("rb") as stream:
                fingerprint = hashlib.file_digest(stream, "sha256").hexdigest()
        entries[path.relative_to(directory).as_posix()] = fingerprint
    return digest({"run_id": run_id, "entries": entries})


def _open_layer(directory: Path, run_id: str) -> SiteLayer:
    seal = directory / "layer.seal"
    expected = {*_PROJECT_FILES, "layer", "layer.key", "layer.seal"}
    if {entry.name for entry in directory.iterdir()} != expected or seal.is_symlink() or not seal.is_file():
        raise ValueError("unexpected automatic fromargs project artifacts")
    if seal.read_text(encoding="utf-8") != _layer_seal(directory, run_id):
        raise ValueError("the automatic fromargs layer changed")
    return open_site_layer(directory, (), directory / "layer")


def prepare(directory: Path, root: Path, run_id: str) -> str:
    """Populate the sealed project after search approval, not while measuring the baseline."""
    if not available(root):
        raise CodedError("new-cli-unavailable", "an existing project or wedge configuration prevents automatic setup")
    project = project_files()
    recorded = digest(project)
    if os.path.lexists(directory):
        _ = saved_project(directory, recorded)
        try:
            _ = _open_layer(directory, run_id)
        except (ConfigError, OSError, ValueError) as error:
            raise CodedError("site-layer-drift", str(error)) from None
        return recorded
    try:
        with TemporaryDirectory(dir=directory.parent, prefix="auto-cli-") as scratch:
            stage = Path(scratch) / "project"
            stage.mkdir()
            for name, text in project.items():
                _ = (stage / name).write_text(text, encoding="utf-8")
            layer = populate_site_layer(stage, (), stage / "layer")
            if not {"fromargs", "cyclopts"} <= layer_import_names(layer):
                raise ValueError("the locked layer lacks fromargs or cyclopts")
            _ = (stage / "layer.seal").write_text(_layer_seal(stage, run_id), encoding="utf-8")
            if os.path.lexists(directory):
                raise FileExistsError(directory)
            _ = stage.rename(directory)
    except InterruptedError as error:
        raise CodedError("new-cli-unavailable", f"automatic fromargs setup was interrupted: {error}") from None
    except (subprocess.CalledProcessError, ConfigError, OSError, ValueError) as error:
        if isinstance(error, subprocess.CalledProcessError) and error.returncode < 0:
            raise CodedError("new-cli-unavailable", "automatic fromargs setup was interrupted") from None
        if isinstance(error, subprocess.CalledProcessError) or (
                isinstance(error, OSError) and cast(object, error.filename) == "uv"):
            raise CodedError("new-cli-unavailable", "cannot install pinned dependencies for automatic fromargs setup. "
                             + "No search started. To request a quality-only estimate, run --search --objective quality "
                             + "without --live or --approve-budget, then get fresh approval. "
                             + "If the frozen edit requires a CLI, start a new baseline with --edit prose. "
                             + "A saturated baseline may not support a quality search.") from None
        raise CodedError("new-cli-unavailable", "cannot prepare the automatic fromargs project") from None
    return recorded


@dataclass(frozen=True)
class AutoCli:
    root: Path
    seed: Candidate
    imports: frozenset[str]
    project: dict[str, str]
    build: Callable[[NewCli], bytes]

    def apply(self, candidate: Candidate) -> Candidate:
        value = candidate.files.get(NEW_CLI, "")
        if not value.strip():
            return candidate
        cli = parse_value(value)
        validate_cli(cli, (), self.seed.files.keys() | self.seed.frozen.keys(), self.imports)
        if os.path.lexists((self.root / cli.path).parent):
            raise CodedError("new-cli-package-collision", f"the generated package {cli.package} already exists")
        added = expansion(cli, self.project)
        archive = bundle_path(Path(), cli.name).as_posix()
        paths = (*added, archive)
        self._check_paths(paths)
        built = replace(candidate, files=candidate.files | added)
        return built.with_frozen({archive: self.build(cli)})

    def _check_paths(self, paths: tuple[str, ...]) -> None:
        contract = self.seed.contract
        mcp = mcp_text(self.seed.files, contract)
        for name in paths:
            if contract.read_only(name, mcp):
                raise CodedError("contract-surface", f"the generated path {name} is read-only")
            path = self.root / name
            parents = (part for part in path.parents if part != self.root and part.is_relative_to(self.root))
            if (name in self.seed.files or name in self.seed.frozen or os.path.lexists(path)
                    or any(part.is_symlink() or (part.exists() and not part.is_dir()) for part in parents)):
                raise CodedError("new-cli-package-collision", f"the generated path {name} collides with an existing path")


def _reopen_auto(directory: Path, root: Path, seed: Candidate, recorded: object, run_id: str) -> AutoCli:
    project = saved_project(directory, recorded)
    try:
        if recorded != digest(project_files()) or not available(root):
            raise ValueError("the automatic fromargs project changed")
        layer = _open_layer(directory, run_id)
        imports = layer_import_names(layer)
        if not {"fromargs", "cyclopts"} <= imports:
            raise ValueError("the sealed layer lacks fromargs or cyclopts")
    except (OSError, ValueError) as error:
        raise CodedError("site-layer-drift", str(error)) from None
    return AutoCli(root, seed, imports, project, lru_cache(maxsize=4)(partial(_build, layer)))


def open_rebuilder(record: dict[str, object], seed: Candidate, out: Path) -> Rebuilder | AutoCli | None:
    root = Path(text_field(record, "target_root"))
    policy = implicit_token_policy(record)
    automatic_setup = policy is not None and "setup" in policy
    if "auto_cli" in record:
        if (not automatic_setup or record.get("edit") != "prose+cli"
                or seed.files.get(NEW_CLI) != "" or NEW_CLI not in seed.editable):
            raise CodedError("run-record-tampered", "the automatic CLI edit differs from the approved setup; create a new run")
        return _reopen_auto(out / "auto-cli", root, seed, record["auto_cli"], text_field(record, "run_id"))
    owned = mapping(field(record, "own_targets"))
    missing_builder = NEW_CLI in seed.editable and owned.get("new_cli") is None
    if automatic_setup or missing_builder:
        raise CodedError("run-record-tampered", "the approved automatic fromargs project identity is missing; create a new run")
    return reopen(root, owned, seed, out / "site")
