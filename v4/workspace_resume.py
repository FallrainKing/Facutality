"""Save and restore one expert's workspace. No model or message state is stored."""

import base64
import gzip
import os
import re
import stat
import tarfile
import tempfile
import time
import zlib
from pathlib import Path, PurePosixPath

STORE = Path("/store/paused")
ROOTS = tuple(map(PurePosixPath, ("work/job", "work/output", "tmp")))
CHUNK = 1024 * 1024


def _check_id(rid):
    if not isinstance(rid, str) or not re.fullmatch("[0-9a-f]{24}", rid):
        raise ValueError("暂停任务标识无效")


def archive_path(rid):
    _check_id(rid)
    # Leave existing manual / v4 archives untouched. Only completed snapshots
    # are eligible, so a process exit during tar creation is safe.
    return max(
        STORE.glob(rid + ".v5-*.tar.gz"),
        default=STORE / (rid + ".tar.gz"),
    )


class _WorkspaceFile:
    def __init__(self, worker, path, size):
        self.worker = worker
        self.path = path
        self.size = size
        self.offset = 0

    def read(self, amount):
        reply = self.worker.call(
            "read", path=self.path, encoding="base64", offset=self.offset, limit=amount
        )
        if not reply.get("ok") or reply["total"] != self.size:
            raise ValueError("工作文件无法读取或发生变化")
        data = base64.b64decode(reply["data"], validate=True)
        self.offset += amount
        if len(data) != amount or reply["next"] != self.offset:
            raise ValueError("工作文件读取不完整")
        return data


def save(workspace, rid):
    """Read only mutable regular files through the current broker connection."""
    _check_id(rid)
    STORE.mkdir(mode=0o700, parents=True, exist_ok=True)
    count = 0
    with tempfile.NamedTemporaryFile(dir=STORE, prefix=".saving-", delete=False) as f:
        tmp = Path(f.name)
        try:
            with tarfile.open(
                fileobj=f, mode="w:gz", compresslevel=2, copybufsize=CHUNK
            ) as tar:
                for root in ROOTS:
                    listing = workspace.call("list", path="/" + str(root))
                    if not listing.get("ok"):
                        raise ValueError("工作目录清单不可用")
                    for name in listing["files"]:
                        child = PurePosixPath(name)
                        if child.is_absolute() or str(child) != name:
                            raise ValueError("工作文件路径无效")
                        info = tarfile.TarInfo(str(root / child))
                        info.size = listing["sizes"][name]
                        info.mode = 0o600
                        path = _destination(info)
                        tar.addfile(info, _WorkspaceFile(workspace, path, info.size))
                        count += 1
            f.flush()
            os.fsync(f.fileno())
            final = STORE / f"{rid}.v5-{time.time_ns():020d}-{tmp.name[8:]}.tar.gz"
            tmp.rename(final)
        finally:
            tmp.unlink(missing_ok=True)
    return count


def _destination(member):
    name = member.name
    path = PurePosixPath(name)
    if (
        path.is_absolute()
        or ".." in path.parts
        or "\\" in name
        or not name.isprintable()
        or not any(path.is_relative_to(root) for root in ROOTS)
    ):
        raise ValueError("暂停存档包含非法路径")
    if member.isdir() and member.size == 0:
        return None
    if (
        path in ROOTS
        or member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE)
        or member.sparse is not None
        or member.size < 0
    ):
        raise ValueError("暂停存档仅支持目录与普通文件")
    return "/" + path.as_posix()


def _write(workspace, path, stream, size):
    # A zero-byte file still needs an initial non-appending write.
    offset = 0
    while True:
        length = min(CHUNK, size - offset)
        block = stream.read(length)
        if len(block) != length:
            raise ValueError("暂停存档文件不完整")
        result = workspace.call(
            "write",
            path=path,
            data=base64.b64encode(block).decode("ascii"),
            append=offset > 0,
        )
        offset += length
        if (
            not result.get("ok")
            or result.get("bytes", length) != length
            or result.get("total", offset) != offset
        ):
            raise ValueError("无法将暂停存档完整写入工作区")
        if offset == size:
            return


def restore(workspace, rid):
    """Stream files only to the worker. Discard this fresh workspace on error."""
    checkpoint = archive_path(rid)
    seen = set()
    paths = []
    total = 0
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(checkpoint, flags), "rb") as raw:
            info = os.fstat(raw.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("暂停存档不是独立的普通文件")
            with gzip.GzipFile(fileobj=raw, mode="rb") as gz:
                with tarfile.open(fileobj=gz, mode="r|") as tar:
                    for entry in tar:
                        path = _destination(entry)
                        if path is None:
                            continue
                        if path in seen:
                            raise ValueError("暂停存档包含重复的文件路径")
                        seen.add(path)
                        with tar.extractfile(entry) as stream:
                            _write(workspace, path, stream, entry.size)
                        total += entry.size
                        if len(paths) < 64 and len(path) <= 180:
                            paths.append(path)
                # tar stops at its own end marker. Read through gzip's CRC.
                while gz.read(CHUNK):
                    pass
    except FileNotFoundError as exc:
        raise ValueError("缺少暂停存档，无法继续原任务") from exc
    except (EOFError, OSError, tarfile.TarError, zlib.error) as exc:
        raise ValueError("暂停存档损坏或无法读取") from exc
    return dict(files=len(seen), bytes=total, paths=paths)
