from __future__ import annotations

import os
import pwd
import shutil
import stat
import sys
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import cast, final, Literal

from skillz_experiments._cases import CodedError, loads_untrusted, mapping
from skillz_experiments._records import write_bytes
from skillz_experiments.harness._check import MISSING_CREDENTIAL, SUBSCRIPTION_LOGIN, UNVERIFIED_CREDENTIAL
from skillz_experiments.harness._claude._constants import AUTH_FAILED, CONFIG_PREFIX, LOGIN_HINT

CLAUDE_MEMORY = ("CLAUDE.md", "CLAUDE.local.md")
SHARED_TMP = Path("/tmp")
ALTERNATE_TMP = Path("/var/tmp")
CREDENTIALS = ".credentials.json"
CREDENTIAL_LIMIT = 1_000_000


def host_config_dir() -> Path:
    configured = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(configured).expanduser().absolute() if configured else Path.home() / ".claude"


CredentialState = Literal["held", "rotated", "refreshed", "lost"]


def _load(path: Path) -> tuple[bytes, dict[str, object]] | None:
    """Read a regular login file of at most `CREDENTIAL_LIMIT` bytes without following a symlink.

    Return None unless the file holds a JSON object.
    """
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            return None
        data = stream.read(CREDENTIAL_LIMIT + 1)
    if len(data) > CREDENTIAL_LIMIT:
        return None
    try:
        return data, mapping(loads_untrusted(data.decode("utf-8")))
    except ValueError:
        return None


def _signed_in(document: dict[str, object], keys: set[str] | None = None) -> bool:
    """Check that `claudeAiOauth` holds nonempty `accessToken` and `refreshToken` strings, and that the top-level keys equal `keys`."""
    oauth = document.get("claudeAiOauth")
    if not isinstance(oauth, dict):
        return False
    tokens = cast(dict[str, object], oauth)
    if not all(isinstance(tokens.get(name), str) and tokens.get(name) for name in ("accessToken", "refreshToken")):
        return False
    return keys is None or set(document) == keys


@dataclass(frozen=True)
class _Credential:
    """The linked login file and its metadata at the start of the run."""
    path: Path
    original: os.stat_result

    @classmethod
    def find(cls) -> _Credential:
        source = host_config_dir() / CREDENTIALS
        try:
            target = source.resolve(strict=True)
            info = target.stat()
        except OSError:
            raise CodedError("login-missing", f"no Claude login at {source}; {LOGIN_HINT}") from None
        if not stat.S_ISREG(info.st_mode):
            raise CodedError("login-missing", f"no Claude login at {source}; {LOGIN_HINT}")
        return cls(target, info)

    def _matches(self, info: os.stat_result) -> bool:
        return stat.S_ISREG(info.st_mode) and os.path.samestat(self.original, info)

    def unchanged(self) -> bool:
        """For a restore, also reject in-place writes to the original file."""
        try:
            current = self.path.lstat()
            return (self._matches(current) and current.st_size == self.original.st_size
                    and current.st_mtime_ns == self.original.st_mtime_ns and current.st_ctime_ns == self.original.st_ctime_ns)
        except OSError:
            return False

    def state(self, link: Path) -> CredentialState:
        """Classify the config-directory entry `link` when the run closes.

        `held`: a symlink to this same file, including writes through the link. `rotated`: a symlink to the login path, where another
        process put a new login file that has the login shape. `refreshed`: Claude Code replaced the symlink
        with a regular file. `lost`: any other state, including a new real file that is not a login.
        """
        try:
            info = link.lstat()
            if stat.S_ISREG(info.st_mode):
                return "refreshed"
            if not stat.S_ISLNK(info.st_mode) or Path(os.readlink(link)) != self.path:
                return "lost"
            current = self.path.lstat()
            if self._matches(current):
                return "held"
            loaded = _load(self.path) if stat.S_ISREG(current.st_mode) else None
        except OSError:
            return "lost"
        return "rotated" if loaded is not None and _signed_in(loaded[1]) else "lost"

    def restore(self, refreshed: Path) -> bool:
        """Copy a refreshed login over the real file with mode 0600. Return False when the copy cannot happen.

        The source must be a regular JSON-object file of at most `CREDENTIAL_LIMIT` bytes, opened without
        following a symlink. It must hold the login shape and the top-level keys of the real file. The copy
        checks the real file before reading it and again just before replacing it.
        Any `OSError` also returns False.
        """
        try:
            return self._restore(refreshed)
        except OSError:
            return False

    def _restore(self, refreshed: Path) -> bool:
        source = _load(refreshed)
        if source is None or not self.unchanged():
            return False
        original = _load(self.path)
        if original is None or not _signed_in(source[1], set(original[1])):
            return False
        return write_bytes(self.path, source[0], guard=self.unchanged)


def login_credential_kind() -> str:
    """Return the credential kind from the login file alone, without a Claude executable. It reads no file content."""
    if sys.platform == "darwin":
        return UNVERIFIED_CREDENTIAL
    try:
        _ = _Credential.find()
    except (CodedError, OSError):
        return MISSING_CREDENTIAL
    return SUBSCRIPTION_LOGIN


@final
class ClaudeLogin:
    """The one config directory and login link that every Claude role of a run shares.

    The owner closes it once. Close deletes the directory, then reports what happened to the login.
    """

    def __init__(self) -> None:
        self.credential: _Credential | None = None
        self._temporary: Path | None = None
        if sys.platform == "darwin":
            self.config_dir = host_config_dir()
            return
        self.credential = _Credential.find()
        self.config_dir = self._temporary = Path(tempfile.mkdtemp(prefix=CONFIG_PREFIX))
        try:
            (self.config_dir / CREDENTIALS).symlink_to(self.credential.path)
        except OSError:
            shutil.rmtree(self.config_dir, ignore_errors=True)
            raise

    def close(self) -> None:
        """Delete the temporary config directory, then report what happened to the login.

        `rotated` and `refreshed` are warnings: the run stays resumable. Claude Code can replace the symlink with a
        refreshed login; the runner copies that file back while the real file is unchanged, before the directory goes.
        Any other change stops the run with `credential-changed`. A second call does nothing.
        """
        directory, self._temporary = self._temporary, None
        if directory is None or self.credential is None:
            return
        restored = False
        try:
            state = self.credential.state(directory / CREDENTIALS)
            if state == "refreshed":
                restored = self.credential.restore(directory / CREDENTIALS)
        finally:
            shutil.rmtree(directory, ignore_errors=True)
        if state == "rotated":
            raise CodedError("credential-rotated", "another process replaced the Claude login file during the run")
        if restored:
            raise CodedError("credential-refreshed", "the runner restored the login refreshed by Claude Code")
        if state != "held":
            reason = ("refresh-not-restored: the runner could not safely restore the replacement Claude login file"
                      if state == "refreshed" else
                      "login-unverified: the runner could not verify the Claude login link or its target")
            raise CodedError("credential-changed", f"{reason}. Log in again with `claude` before the next run")


def keychain_environment() -> dict[str, str]:
    """Return the environment parts that let a macOS Claude Code child find the Keychain login (#131).

    Claude Code keys the Keychain entry to the config directory and looks it up for the login user. A changed `HOME`,
    an explicit `CLAUDE_CONFIG_DIR` that the user did not set, or a missing `USER` each hide the login. So the child
    gets the real home and user name, and `CLAUDE_CONFIG_DIR` only when the host sets it.
    """
    user = pwd.getpwuid(os.getuid()).pw_name
    configured = os.environ.get("CLAUDE_CONFIG_DIR")
    return {"HOME": str(Path.home()), "USER": user, "LOGNAME": user} | ({} if configured is None else {"CLAUDE_CONFIG_DIR": configured})


def listed_memory(listing: str, config_dir: Path, found: list[str]) -> list[str]:
    """Return the entries of `found` that the `/context` text `listing` shows as loaded.

    A path in `config_dir` names an entry: the given, resolved, or `~/` form. A `User` row that names no entry names
    all of them, so a changed path format stops the run instead of passing it.
    """
    roots = {name: _path_forms(config_dir / name) for name in found}
    named = [name for name in found if any(root in listing for root in roots[name])]
    user_row = any(line.replace(" ", "").startswith("|User|") for line in listing.splitlines())
    return named or (found if user_row else [])


def _path_forms(path: Path) -> set[str]:
    """Return the given and resolved forms of `path`, and their `~/` forms when they lie in the home directory."""
    forms = {str(path), str(path.resolve())}
    home = str(Path.home())
    return forms | {"~" + form[len(home):] for form in forms if form.startswith(home + "/")}


def user_memory(config_dir: Path) -> list[str]:
    """Return the user memory entries in `config_dir` that Claude Code would load: `CLAUDE.md` and `rules` with `.md` files."""
    rules = config_dir / "rules"
    found = ["CLAUDE.md"] if os.path.lexists(config_dir / "CLAUDE.md") else []
    try:
        if os.path.lexists(rules) and (not rules.is_dir() or any(path.is_file() for path in rules.rglob("*.md"))):
            found.append("rules")
    except OSError as error:
        raise preflight_leak(f"the user memory directory {rules} cannot be scanned ({error.strerror or error})") from None
    return found


def preflight_leak(detail: str) -> CodedError:
    return CodedError("preflight-leak", f"Claude Code isolation preflight fails: {detail}; no unsafe fallback")


def login_failed(fix: str) -> CodedError:
    return CodedError("login-missing", f"Claude Code isolation preflight fails: {AUTH_FAILED}; no unsafe fallback; fix: {fix}")


def workspace_directory(prefix: str) -> tempfile.TemporaryDirectory[str]:
    """Keep Linux Claude workspaces away from /tmp/.git, which can appear between model calls.

    A private TMPDIR below /tmp still inherits that entry. Prefer /var/tmp for these workspaces only, when it is usable.
    Every launch still checks its actual ancestors.
    """
    with suppress(OSError, RuntimeError):  # `Path.resolve` raises RuntimeError on a symlink loop before Python 3.13.
        if _prefers_alternate():
            return tempfile.TemporaryDirectory(prefix=prefix, dir=ALTERNATE_TMP)
    return tempfile.TemporaryDirectory(prefix=prefix)


def _prefers_alternate() -> bool:
    root = Path(tempfile.gettempdir()).resolve()
    if sys.platform != "linux" or not root.is_relative_to(SHARED_TMP):
        return False

    def marked(directory: Path) -> bool:
        return any(os.path.lexists(directory / name) for name in (*CLAUDE_MEMORY, ".git"))

    def protected(directory: Path) -> bool:
        # A shared parent needs the sticky bit so others cannot replace a workspace by name.
        info = directory.stat()
        writable = info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
        return info.st_uid in (0, os.geteuid()) and (not writable or bool(info.st_mode & stat.S_ISVTX))

    # Keep a caller's own repository or memory file visible to the normal isolation check.
    if any(marked(d) for d in (root, *ancestors(root)) if d != SHARED_TMP and d.is_relative_to(SHARED_TMP)):
        return False
    return (ALTERNATE_TMP.resolve(strict=True) == ALTERNATE_TMP
            and all(protected(d) and not marked(d) for d in (ALTERNATE_TMP, *ancestors(ALTERNATE_TMP))))


def ancestors(directory: Path) -> tuple[Path, ...]:
    """Return every directory above `directory`, nearest first, up to the filesystem root."""
    return tuple(directory.resolve().parents)


def check_ancestors(workspace: Path) -> None:
    """Stop when Claude Code would load a `CLAUDE.md` or `CLAUDE.local.md` from an ancestor of `workspace`.

    Also stop when an ancestor holds a `.git` entry of any kind (gh-700). Claude Code takes the nearest such ancestor as
    the repository of the workspace, and its sandbox then creates git protection entries in that `.git` on the host.
    A shared `/tmp/.git` above the workspaces grew that way, and it kept the next Claude process on the same root.
    """
    for directory in ancestors(workspace):
        for name in CLAUDE_MEMORY:
            if os.path.lexists(directory / name):
                raise preflight_leak(f"Claude Code would load {directory / name}, an ancestor of the workspace; "
                                      + "move it out, or set TMPDIR to a directory without one")
        if os.path.lexists(directory / ".git"):
            raise preflight_leak(f"Claude Code would take {directory} as the git repository of the workspace and write "
                                  + f"its sandbox git protections into {directory / '.git'}; remove that entry when no "
                                  + "repository needs it, or set TMPDIR to a directory without a .git ancestor")
