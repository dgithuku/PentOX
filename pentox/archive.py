"""Close an engagement into an encrypted archive, and open it again."""

import datetime as dt
import getpass
import hashlib
import os
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

from pentox import PentoxError, Workspace, active_name, check_name, guard_state, home, set_active


def sha(stream):
    h = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1 << 20), b""):
        h.update(chunk)
    return h.hexdigest()


class Gpg:
    """A gpg process with its own empty settings folder; the passphrase never touches the disk or command line."""

    def __init__(self, args, passphrase, **streams):
        if os.name == "nt" or not shutil.which("gpg"):
            raise PentoxError("closing and reopening need GnuPG on Linux or macOS")
        self.home = tempfile.mkdtemp(prefix="pentox-gpg-")
        read, write = os.pipe()
        try:
            self.p = subprocess.Popen(
                [
                    "gpg",
                    "--homedir",
                    self.home,
                    "--batch",
                    "--yes",
                    "--quiet",
                    "--no-symkey-cache",
                    "--pinentry-mode",
                    "loopback",
                    "--passphrase-fd",
                    str(read),
                    *args,
                ],
                pass_fds=[read],
                stderr=subprocess.DEVNULL,
                **streams,
            )
            os.write(write, passphrase.encode() + b"\n")
        finally:
            os.close(read)
            os.close(write)

    def finish(self):
        code = self.p.wait()
        if shutil.which("gpgconf"):
            subprocess.run(
                ["gpgconf", "--homedir", self.home, "--kill", "all"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        shutil.rmtree(self.home, ignore_errors=True)
        return code == 0


def lock(name, passphrase, target):
    """Write the encrypted archive, then read it back and compare every file with the original."""
    source = home() / name
    expected = {}
    for f in sorted(source.rglob("*")):
        if f.is_file() and not f.is_symlink():
            with open(f, "rb") as stream:
                expected[f.relative_to(home()).as_posix()] = sha(stream)
    part = target.with_suffix(".part")
    try:
        gpg = Gpg(["--symmetric", "--cipher-algo", "AES256", "--output", str(part)], passphrase, stdin=subprocess.PIPE)
        try:
            with tarfile.open(fileobj=gpg.p.stdin, mode="w|gz") as tar:
                tar.add(source, arcname=name)
            gpg.p.stdin.close()
        finally:
            done = gpg.finish()
        if not done:
            raise PentoxError("encryption failed; nothing was removed")
        found = {}
        for member, stream in members(part, passphrase):
            if member.isfile():
                found[member.name] = sha(stream)
        if found != expected:
            raise PentoxError("the archive does not match the original; nothing was removed")
        part.rename(target)
    except BrokenPipeError:
        raise PentoxError("encryption failed; nothing was removed") from None
    finally:
        part.unlink(missing_ok=True)
    return len(expected)


def members(archive, passphrase):
    gpg = Gpg(["--decrypt", str(archive)], passphrase, stdout=subprocess.PIPE)
    ok = False
    try:
        with tarfile.open(fileobj=gpg.p.stdout, mode="r|gz") as tar:
            for m in tar:
                yield m, tar.extractfile(m) if m.isfile() else None
        while gpg.p.stdout.read(1 << 20):  # let gpg check the whole file
            pass
        ok = True
    except (tarfile.TarError, EOFError, OSError):
        pass
    finally:
        gpg.p.stdout.close()
        good = gpg.finish()
    if not (ok and good):
        raise PentoxError("cannot open the archive: wrong passphrase, or the file is damaged")


def unlock(archive, passphrase):
    """Restore an archive. Nothing appears in the PentOX folder until all of it has been checked."""
    staging = Path(tempfile.mkdtemp(prefix=".opening-", dir=home()))
    try:
        for m, stream in members(archive, passphrase):
            path = (staging / m.name).resolve()
            if staging.resolve() not in path.parents:
                raise PentoxError("the archive contains an unsafe path")
            if m.isdir():
                path.mkdir(parents=True, exist_ok=True)
            elif m.isfile():
                path.parent.mkdir(parents=True, exist_ok=True)
                with open(path, "wb") as out:
                    shutil.copyfileobj(stream, out)
        found = list(staging.iterdir())
        if len(found) != 1 or not (found[0] / "pentox.db").exists():
            raise PentoxError("this is not a PentOX archive")
        name = found[0].name
        check_name(name)
        if (home() / name).exists():
            raise PentoxError(f"'{name}' is already open")
        found[0].rename(home() / name)
        set_active(name)
        return name
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def ask_passphrase():
    first = getpass.getpass("Passphrase for the archive (at least 12 characters): ")
    if len(first) < 12:
        raise PentoxError("use at least 12 characters, for example four random words")
    if getpass.getpass("Type it again: ") != first:
        raise PentoxError("the two entries were different")
    return first


def close_command(a):
    name = a.name or active_name()
    check_name(name or "")
    if not (home() / name / "pentox.db").exists():
        raise PentoxError(f"no engagement called '{name}'")
    ws = Workspace(home() / name)
    if name == active_name() and guard_state(ws) in ("on", "outdated"):
        raise PentoxError("the firewall guard is on. First run: pentox guard off")
    ws.close()
    folder = home() / "closed"
    folder.mkdir(exist_ok=True)
    target = folder / f"{name}-{dt.datetime.now():%Y-%m-%d-%H%M%S}.tar.gz.gpg"
    print("If you lose this passphrase, nobody can open the archive.")
    count = lock(name, ask_passphrase(), target)
    print(f"Saved and checked {count} files in {target}")
    print(f"\nRemove the working copy of '{name}'? It stays in the archive.")
    if input(f"Type {name} to remove it, or press Enter to keep it: ").strip() != name:
        print("Kept the working copy.")
        return
    shutil.rmtree(home() / name)
    if active_name() == name:
        (home() / ".active").unlink()
    print("Removed. Traces can remain on the disk until they are overwritten, so encrypt the disk as well.")


def reopen_command(a):
    path = Path(a.file)
    if not path.is_file():
        raise PentoxError(f"no file at {path}")
    name = unlock(path, getpass.getpass("Passphrase: "))
    print(f"Opened '{name}'. The encrypted archive is still at {path}")
