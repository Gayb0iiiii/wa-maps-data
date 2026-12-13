"""Offline activation with a local, trusted, cooperative reader supervisor."""
import os
import socket
import stat
from protocol import HASH, atomic, canonical, fsync_dir, parse, require


class Supervisor:
    """The other end must keep new navigation and recordings inhibited until finish."""
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        info = os.stat(self.path, follow_symlinks=False)
        require(stat.S_ISSOCK(info.st_mode) and info.st_uid in (0, os.getuid())
                and not info.st_mode & 0o002, "untrusted socket")
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(60)
        self.sock.connect(os.fspath(self.path))
        self.fp = self.sock.makefile("rb")
        return self

    def __exit__(self, *args):
        self.fp.close()
        self.sock.close()

    def __call__(self, op, generation):
        self.sock.sendall(canonical({"op": op, "generation": generation}) + b"\n")
        return parse(self.fp.readline(4096))


def current(root):
    link = root / "current"
    if not link.is_symlink():
        require(not link.exists(), "current must be a managed link")
        return None
    target = link.readlink()
    require(target.parts == ("generations", target.name) and HASH.fullmatch(target.name)
            and link.is_dir() and not (root / target).is_symlink(), "invalid active pointer")
    return target.name


def switch(root, digest):
    if digest is None:
        (root / "current").unlink(missing_ok=True)
    else:
        require(HASH.fullmatch(digest) and (root / "generations" / digest).is_dir(),
                "missing generation")
        link = root / "current.new"
        link.unlink(missing_ok=True)
        link.symlink_to("generations/" + digest)
        link.replace(root / "current")
    fsync_dir(root)


def readers(controller, digest):
    for op in ["reload", "health"]:
        response = controller(op, digest)
        require(response.get("ok") is True and response["generation"] == digest,
                f"reader {op} failed")


def activate(root, digest, controller, recover=False):
    journal = root / "transaction.json"
    require(journal.exists() == recover, "recover interrupted transaction first")
    old = current(root)
    if recover:
        digest = parse(journal.read_bytes())["previous"]
    elif old == digest:
        return "already active"
    with controller as peer:
        status = peer("hold", old)
        require(status.get("held") is True and status.get("idle") is True and
                status.get("navigation") is False and status.get("recording") is False,
                "reader busy or idle state unknown")
        if not recover:
            atomic(journal, canonical({"previous": old, "candidate": digest}))
        try:
            switch(root, digest)
            readers(peer, digest)
        except BaseException:
            if not recover:
                switch(root, old)
                readers(peer, old)
                journal.unlink()
                fsync_dir(root)
                peer("finish", old)
            raise
        journal.unlink()
        fsync_dir(root)
        require(peer("finish", digest).get("ok") is True, "supervisor finish not confirmed")
        return "recovered" if recover else "activated"
