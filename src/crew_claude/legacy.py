"""The Claude config directory of versions before 0.6.0, and what a project takes from it (SPEC §3).

Those versions mounted `claude/<context>/` in every jail of a context. A config directory copies its sessions from
there once, at the first start when no jail mounts that directory any more, and the first one of the context to
start without a login takes the login. Every project jail of the context could write the old directory, so it is
read without following a link, only the files of sessions and the login are taken from it, and it stays as it is.
The config directory is written the same way, because the project's jail writes it. Nothing here stops a start.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import stat
from collections.abc import Callable
from dataclasses import dataclass, field

from .paths import Home

LOGIN = ".credentials.json"
GIVEN = ".login-from-claude"
"""In `config/<context>/`, which no jail mounts: the name of the config directory that took the old login."""
DONE = ".sessions-from-claude"
"""In `config/<context>/`: a file for each config directory that has copied its sessions."""
KEY_LIMIT = 200
"""Claude Code shortens a longer session directory name with a hash that is not reproduced here."""
SESSION = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
"""A session ID. A session is `<id>.jsonl` and the directory `<id>/` (its subagents and tool results)."""
DEPTH_LIMIT = 8
FILE_LIMIT = 256 << 20
TOTAL_LIMIT = 4 << 30
LOGIN_LIMIT = 1 << 16
CHUNK = 1 << 20
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def session_key(cwd: str) -> str | None:
    """The name of the directory under `projects/` that Claude Code gives the sessions started in `cwd`: every
    UTF-16 unit other than an ASCII letter or digit becomes `-`."""
    key = "".join(c if c.isascii() and c.isalnum() else "-" * (2 if ord(c) > 0xFFFF else 1) for c in cwd)
    return key if len(key) <= KEY_LIMIT else None


@dataclass
class _Copy:
    copied: int = 0
    size: int = 0
    differ: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    """Left out for good: too large, too deep, or over the total."""
    failed: list[str] = field(default_factory=list)
    """Not copied this time because of an error; a later start tries again."""


def migrate(
    home: Home, context: str, name: str, cwd: str, users: Callable[[], list[str] | None], login: bool = True
) -> list[str]:
    """Take what belongs to the config directory `name` (a slug or `MAINTAIN_CONFIG`) from the old directory of the
    context. `cwd` is where its sessions run in the jail. `users` names the running jails that mount the old
    directory, or None when Docker cannot tell. Without `login`, the old login stays for another config directory.
    Returns what the user should know, and never raises."""
    old = home.legacy_config(context)
    try:
        return _migrate(home, context, name, cwd, users, login)
    except Exception as error:  # noqa: BLE001 - the old directory is untrusted, and the start goes on.
        return [f"Copying from {old} stopped ({type(error).__name__}: {error}). The start goes on."]


def _migrate(
    home: Home, context: str, name: str, cwd: str, users: Callable[[], list[str] | None], login: bool
) -> list[str]:
    old = home.legacy_config(context)
    new = home.config(context, name)
    root = home.config_root(context)
    try:
        old_fd = os.open(old, DIRECTORY)
    except FileNotFoundError:
        return []
    except OSError as error:
        return [f"{old} cannot be read ({error.strerror}), so nothing was taken from it."]
    try:
        new_fd = os.open(new, DIRECTORY)
    except OSError as error:
        os.close(old_fd)
        return [f"{new} cannot be opened ({error.strerror}), so nothing was taken from {old}."]
    try:
        sessions = not (root / DONE / name).exists()
        tokens = _tokens(_read(old_fd, LOGIN, LOGIN_LIMIT)) if login and not _exists(new_fd, LOGIN) else set()
        if not sessions and not tokens:
            return []
        running = users()
        if running is None:
            return [f"Docker could not tell whether a jail of a version before 0.6.0 uses {old}, so nothing was "
                    "taken from it this time."]
        if running:
            return [f"The jail {', '.join(running)} of a version before 0.6.0 uses {old}, so its sessions and "
                    "login are taken after it stops."]
        messages = _take_sessions(home, context, name, cwd, old_fd, new_fd) if sessions else []
        if tokens:
            messages += filter(None, [_take_login(home, context, name, old_fd, new_fd, tokens)])
        return messages
    finally:
        os.close(old_fd)
        os.close(new_fd)


def _take_sessions(home: Home, context: str, name: str, cwd: str, old_fd: int, new_fd: int) -> list[str]:
    old, new = home.legacy_config(context), home.config(context, name)
    key = session_key(cwd)
    if key is None:
        return [f"The sessions of {cwd} in {old} were not copied: the path is too long."]
    done = _Copy()
    src = _open_dir(old_fd, "projects")
    src_key = _open_dir(src, key) if src is not None else None
    if src_key is not None:
        dst = _make_dir(new_fd, "projects", done, "projects")
        dst_key = _make_dir(dst, key, done, key) if dst is not None else None
        if dst_key is not None:
            _copy_sessions(src_key, dst_key, done)
        _close(dst, dst_key)
    _close(src, src_key)

    messages = []
    if done.copied:
        messages.append(f"{done.copied} session files of {cwd} were copied from {old} to {new}.")
    for files, what in (
        (done.differ, f"differ from the ones in {new} and were not copied"),
        (done.skipped, "are too large, too deep or over the total, and were not copied"),
        (done.failed, "could not be copied; the next start tries again"),
    ):
        if files:
            listed = ", ".join(files[:3]) + (" and more" if len(files) > 3 else "")
            messages.append(f"These files in {old} {what}: {listed}.")
    if not done.failed:
        _mark(home.config_root(context), DONE, name)
    return messages


def _copy_sessions(src_fd: int, dst_fd: int, done: _Copy) -> None:
    for entry, mode in _entries(src_fd):
        session = entry[:-6] if entry.endswith(".jsonl") else entry
        if not SESSION.fullmatch(session):
            continue
        if stat.S_ISREG(mode) and entry.endswith(".jsonl"):
            _copy_file(src_fd, dst_fd, entry, entry, done)
        elif stat.S_ISDIR(mode) and entry == session:
            _copy_tree(src_fd, dst_fd, entry, entry, 1, done)


def _copy_tree(src_parent: int, dst_parent: int, entry: str, path: str, depth: int, done: _Copy) -> None:
    if depth > DEPTH_LIMIT:
        done.skipped.append(path)
        return
    src = _open_dir(src_parent, entry)
    if src is None:
        return
    dst = _make_dir(dst_parent, entry, done, path)
    try:
        if dst is not None:
            for name, mode in _entries(src):
                if stat.S_ISDIR(mode):
                    _copy_tree(src, dst, name, f"{path}/{name}", depth + 1, done)
                elif stat.S_ISREG(mode):
                    _copy_file(src, dst, name, f"{path}/{name}", done)
    finally:
        _close(src, dst)


def _copy_file(src_dir: int, dst_dir: int, name: str, path: str, done: _Copy) -> None:
    """Copy a missing file, and a file that the copy in the destination ends earlier than: a session that a jail of
    an older version went on writing. A destination file that continues the source is a session resumed in the
    new place, and up to date."""
    try:
        src = os.open(name, FILE, dir_fd=src_dir)
    except OSError:
        return
    try:
        source = os.fstat(src)
        if not stat.S_ISREG(source.st_mode):
            return
        if source.st_size > FILE_LIMIT or done.size + source.st_size > TOTAL_LIMIT:
            done.skipped.append(path)
            return
        try:
            present = os.stat(name, dir_fd=dst_dir, follow_symlinks=False)
        except FileNotFoundError:
            present = None
        if present is not None:
            if not stat.S_ISREG(present.st_mode):
                done.differ.append(path)
                return
            relation = _relation(src, dst_dir, name)
            if relation in ("same", "destination continues"):
                return
            if relation != "source continues":
                done.differ.append(path)
                return
        _write(src, source, dst_dir, name)
        done.copied += 1
        done.size += source.st_size
    except OSError:
        done.failed.append(path)
    finally:
        os.close(src)


def _relation(src: int, dst_dir: int, name: str) -> str:
    """How the file `src` and the file `name` in `dst_dir` relate, read in chunks."""
    dst = os.open(name, FILE, dir_fd=dst_dir)
    try:
        offset = 0
        while True:
            a, b = os.pread(src, CHUNK, offset), os.pread(dst, CHUNK, offset)
            common = min(len(a), len(b))
            if a[:common] != b[:common]:
                return "differ"
            if len(a) != len(b):
                return "source continues" if len(a) > len(b) else "destination continues"
            if not a:
                return "same"
            offset += len(a)
    finally:
        os.close(dst)


def _write(src: int, source: os.stat_result, dst_dir: int, name: str) -> None:
    """Copy through a new file renamed over `name`, so a link in the directory is replaced and not followed. The
    copy keeps the source's times, from which Claude Code orders the sessions."""
    partial = _create(dst_dir)
    try:
        offset = 0
        while chunk := os.pread(src, CHUNK, offset):
            _write_all(partial[1], chunk)
            offset += len(chunk)
        os.utime(partial[1], ns=(source.st_atime_ns, source.st_mtime_ns))
        os.close(partial[1])
        os.replace(partial[0], name, src_dir_fd=dst_dir, dst_dir_fd=dst_dir)
    except BaseException:
        _close_quietly(partial[1])
        try:
            os.unlink(partial[0], dir_fd=dst_dir)
        except OSError:
            pass
        raise


def _write_bytes(dst_dir: int, name: str, data: bytes) -> None:
    partial = _create(dst_dir)
    try:
        _write_all(partial[1], data)
        os.close(partial[1])
        os.replace(partial[0], name, src_dir_fd=dst_dir, dst_dir_fd=dst_dir)
    except BaseException:
        _close_quietly(partial[1])
        try:
            os.unlink(partial[0], dir_fd=dst_dir)
        except OSError:
            pass
        raise


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view) :]


def _create(dir_fd: int) -> tuple[str, int]:
    name = f".crew-partial-{secrets.token_hex(8)}"
    return name, os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dir_fd)


def _close_quietly(fd: int) -> None:
    try:
        os.close(fd)
    except OSError:
        pass


def _entries(dir_fd: int) -> list[tuple[str, int]]:
    """The names and types of a directory, without following a link. Unreadable entries are left out."""
    found = []
    with os.scandir(dir_fd) as entries:
        for entry in entries:
            try:
                found.append((entry.name, entry.stat(follow_symlinks=False).st_mode))
            except OSError:
                pass
    return sorted(found)


def _open_dir(parent: int | None, name: str) -> int | None:
    if parent is None:
        return None
    try:
        return os.open(name, DIRECTORY, dir_fd=parent)
    except OSError:
        return None


def _make_dir(parent: int, name: str, done: _Copy, path: str) -> int | None:
    try:
        os.mkdir(name, 0o700, dir_fd=parent)
    except FileExistsError:
        pass
    except OSError:
        done.failed.append(path)
        return None
    found = _open_dir(parent, name)
    if found is None:
        done.differ.append(path)
    return found


def _close(*fds: int | None) -> None:
    for fd in fds:
        if fd is not None:
            _close_quietly(fd)


def _mark(root, directory: str, name: str) -> None:
    """Record `name` in `root/directory/`, which no jail mounts."""
    try:
        (root / directory).mkdir(mode=0o700, exist_ok=True)
        (root / directory / name).touch()
    except OSError:
        pass


def _tokens(data: bytes | None) -> set[str]:
    """The tokens of a login, empty when `data` holds none."""
    try:
        login = json.loads(data) if data else None
    except ValueError:
        return set()
    oauth = login.get("claudeAiOauth") if isinstance(login, dict) else None
    if not isinstance(oauth, dict):
        return set()
    return {oauth[key] for key in ("accessToken", "refreshToken") if isinstance(oauth.get(key), str) and oauth[key]}


def _take_login(home: Home, context: str, name: str, old_fd: int, new_fd: int, tokens: set[str]) -> str | None:
    """Give the old login to this config directory unless a copy of it is elsewhere already: Claude Code clears a
    login whose refresh token another copy has spent."""
    old = home.legacy_config(context) / LOGIN
    root = home.config_root(context)
    given = _read_path(root / GIVEN)
    if given is not None:
        return f"{old} went to {root / given.decode(errors='replace').strip()} already, so it was not copied."
    for other in sorted(root.iterdir()):
        if other.name != name and tokens & _tokens(_read_path(other / LOGIN)):
            return f"{other} holds a copy of {old} already, so it was not copied again."
    data = _read(old_fd, LOGIN, LOGIN_LIMIT)
    if _tokens(data) != tokens:
        return None
    try:
        _write_bytes(new_fd, LOGIN, data)
    except OSError as error:
        return f"{old} could not be copied to {home.config(context, name)} ({error.strerror})."
    # After the login: a copy without the record is still found above, by its tokens.
    root_fd = os.open(root, DIRECTORY)
    try:
        _write_bytes(root_fd, GIVEN, f"{name}\n".encode())
    except OSError:
        pass
    finally:
        os.close(root_fd)
    return f"The login in {old} was copied to {home.config(context, name)}. Other projects of '{context}' log in once."


def _exists(dir_fd: int, name: str) -> bool:
    try:
        os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return True


def _read(dir_fd: int, name: str, limit: int) -> bytes | None:
    """The content of a regular file of at most `limit` bytes, or None."""
    try:
        fd = os.open(name, FILE, dir_fd=dir_fd)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        data = os.pread(fd, limit + 1, 0)
        return None if len(data) > limit else data
    except OSError:
        return None
    finally:
        os.close(fd)


def _read_path(path) -> bytes | None:
    try:
        fd = os.open(path.parent, DIRECTORY)
    except OSError:
        return None
    try:
        return _read(fd, path.name, LOGIN_LIMIT)
    finally:
        os.close(fd)
