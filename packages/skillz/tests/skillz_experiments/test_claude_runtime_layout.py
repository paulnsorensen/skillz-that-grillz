"""Host runtime layouts at the Claude command sandbox boundary."""

from pathlib import Path

import pytest

from skillz_experiments.harness._claude import _sandbox


@pytest.mark.ac("gh-975:AC-1")
def test_intermediate_link_into_a_separate_lib_stops_before_launch(merged_runtime: Path) -> None:
    share = merged_runtime / "usr/local/share"
    share.mkdir(parents=True)
    _ = (share / "approved").write_text("host")
    _ = (share / "other").write_text("substitute")
    (share / "grader").symlink_to("../../../lib/marker")
    (merged_runtime / "lib").unlink()
    (merged_runtime / "lib").mkdir()
    (merged_runtime / "lib/marker").symlink_to("../usr/local/share/approved")
    (merged_runtime / "usr/lib/marker").symlink_to("../local/share/other")
    assert (share / "grader").read_text() == "host"
    assert (merged_runtime / "usr/lib/marker").read_text() == "substitute"

    with pytest.raises(_sandbox.SandboxUnavailable, match="/lib") as stop:
        _ = _sandbox.sandbox_argv("linux", "bwrap", Path("/work"), ["/usr/local/share/grader"], {},
                                  capture=Path("/capture"))
    assert stop.value.code == "sandbox-unavailable"
    assert "/usr/lib" in stop.value.fix


@pytest.mark.ac("gh-975:AC-1")
@pytest.mark.parametrize("name", ["bin", "lib", "lib64"])
@pytest.mark.parametrize("target", [None, "elsewhere"])
def test_refuse_separate_directories_and_unrelated_links(merged_runtime: Path, name: str, target: str | None) -> None:
    path = merged_runtime / name
    path.unlink()
    if target is None:
        path.mkdir()
    else:
        path.symlink_to(target)
    with pytest.raises(_sandbox.SandboxUnavailable, match=f"/{name}"):
        _ = _sandbox.sandbox_argv("linux", "bwrap", Path("/work"), ["true"], {})


@pytest.mark.ac("gh-975:AC-1")
def test_indirect_lib_alias_is_rejected_even_if_it_resolves_to_usr_lib(merged_runtime: Path) -> None:
    alias = merged_runtime / "lib"
    alias.unlink()
    alias.symlink_to("lib-alias")
    (merged_runtime / "lib-alias").symlink_to("usr/lib")
    assert alias.resolve(strict=True) == (merged_runtime / "usr/lib").resolve(strict=True)

    with pytest.raises(_sandbox.SandboxUnavailable, match="unsupported runtime link at /lib"):
        _ = _sandbox.sandbox_argv("linux", "bwrap", Path("/work"), ["true"], {})


@pytest.mark.ac("gh-975:AC-1")
def test_missing_bin_cannot_supply_the_command_shell(merged_runtime: Path) -> None:
    (merged_runtime / "bin").unlink()
    with pytest.raises(_sandbox.SandboxUnavailable, match="/bin"):
        _ = _sandbox.sandbox_argv("linux", "bwrap", Path("/work"), ["true"], {})


@pytest.mark.ac("gh-975:AC-2")
def test_merged_layout_preserves_links_and_only_mounts_the_runtime_read_only(merged_runtime: Path) -> None:
    (merged_runtime / "lib64").unlink()
    (merged_runtime / "lib64").symlink_to("/usr/lib64")
    argv = _sandbox.sandbox_argv("linux", "bwrap", Path("/work"), ["true"], {})
    assert argv[argv.index("--ro-bind"):argv.index("--proc")] == [
        "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib",
        "--symlink", "/usr/lib64", "/lib64"]
    assert "--unshare-all" in argv
    assert argv[argv.index("--bind"):argv.index("--chdir")] == [
        "--bind", "/work", "/work", "--ro-bind", "/work/.agents", "/work/.agents"]


@pytest.mark.ac("gh-975:AC-2")
def test_absent_library_aliases_stay_absent(merged_runtime: Path) -> None:
    (merged_runtime / "lib").unlink()
    (merged_runtime / "lib64").unlink()
    argv = _sandbox.sandbox_argv("linux", "bwrap", Path("/work"), ["true"], {})
    assert "/lib" not in argv and "/lib64" not in argv
