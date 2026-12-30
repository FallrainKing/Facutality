"""Immutable, content-addressed source packages. Imports never execute package code."""

import base64
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import stat
import tempfile
import time
import unicodedata
import zipfile
from contextlib import contextmanager
from pathlib import Path

import contracts

STORE = Path("/store/skill-packages")
CHUNK = 1024 * 1024
MANIFESTS = {"factuality.json", "facutality.json"}
# Classification affects the display and account eligibility only. The runtime
# must enforce execution permission even for a command embedded in text.
REFERENCE_TYPES = {
    ".md",
    ".txt",
    ".json",
    ".jsonl",
    ".csv",
    ".tsv",
    ".rst",
    ".yaml",
    ".yml",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".pdf",
    ".xlsx",
    ".docx",
    ".pptx",
}


def ensure(ok, message):
    if not ok:
        raise ValueError(message)


def _path(digest):
    ensure(re.fullmatch(r"[0-9a-f]{64}", digest), "Skill 归档标识无效")
    return STORE / (digest + ".zip")


def _check_file(path, digest):
    ensure(path.is_file() and not path.is_symlink(), "请先恢复原始 Skill 归档")
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    ensure(actual == digest, "Skill 归档与原始版本不符")


def _reserve(size):
    # Back pressure is based on free workspace, independent of skill count.
    free = shutil.disk_usage(STORE).free
    if size + max(64 * CHUNK, free // 16) > free:
        raise OSError("Skill 存储空间不足")


@contextmanager
def upload_part(owner, key, offset, source, last):
    """Each chunk must follow its predecessor in this user's upload."""
    ensure(re.fullmatch(r"[a-f0-9]{32}", key) and offset >= 0, "分片标识无效")
    directory = STORE / "incoming"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if offset == 0:
        for previous in directory.glob("*.part"):
            try:
                if previous.stat().st_mtime < time.time() - 86400:
                    with previous.open("rb") as obsolete:
                        fcntl.flock(obsolete, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        if os.fstat(obsolete.fileno()).st_mtime < time.time() - 86400:
                            previous.unlink(missing_ok=True)
            except (FileNotFoundError, BlockingIOError):
                pass
    owner_id = hashlib.sha256(owner.encode()).hexdigest()
    file = directory / (owner_id + "-" + key + ".part")
    if offset:
        ensure(file.exists(), "上传已过期，请重新开始")
    with file.open("a+b") as pending:
        fcntl.flock(pending.fileno(), fcntl.LOCK_EX)
        ensure(pending.seek(0, 2) == offset, "分片顺序不一致，请重新开始")
        try:
            while chunk := source.read(CHUNK):
                _reserve(len(chunk))
                pending.write(chunk)
            ensure(pending.tell() > offset, "上传内容为空")
            pending.flush()
            yield pending
        except Exception:
            pending.truncate(offset)
            raise
        finally:
            if last:
                file.unlink(missing_ok=True)


@contextmanager
def _staging(source):
    STORE.mkdir(mode=0o700, parents=True, exist_ok=True)
    h = hashlib.sha256()
    with tempfile.NamedTemporaryFile(dir=STORE) as staged:
        while chunk := source.read(CHUNK):
            _reserve(len(chunk))
            staged.write(chunk)
            h.update(chunk)
        staged.flush()
        yield Path(staged.name), h.hexdigest()


def _commit(staged, digest):
    try:
        os.link(staged, _path(digest))
    except FileExistsError:
        # Concurrent uploads may reuse a verified copy, never a corrupted one.
        if staged != _path(digest):
            _check_file(_path(digest), digest)


def _entries(z):
    seen, files = set(), {}
    members = z.infolist()
    _reserve(sum(e.file_size for e in members))
    for e in members:
        path = e.filename
        key = unicodedata.normalize("NFC", path.rstrip("/")).casefold()
        ensure(
            path == e.orig_filename
            and "\\" not in path
            and ":" not in path
            and all(
                x and x not in (".", "..") for x in path.removesuffix("/").split("/")
            )
            and not re.search(r"[\x00-\x1f]", path)
            and key not in seen
            and stat.S_IFMT(e.external_attr >> 16) in (0, stat.S_IFREG, stat.S_IFDIR)
            and not (e.flag_bits & 1),
            "存在重复、不安全路径或加密内容",
        )
        seen.add(key)
        if not e.is_dir() and not path.startswith("__MACOSX/"):
            files[path] = e
    for n in files:
        parent = n.rpartition("/")[0]
        while parent:
            ensure(parent not in files, "文件名与目录冲突")
            parent = parent.rpartition("/")[0]
    return files


def _partition(files):
    groups = {}
    for k in files:
        if k.split("/")[-1].lower() == "skill.md":
            root = k[:-8]
            ensure(root not in groups, "重复的 SKILL.md 入口")
            groups[root] = {}
    ensure(groups, "没有找到 SKILL.md 入口")
    for name, info in files.items():
        root = name.rpartition("/")[0]
        while True:
            prefix = root + "/" if root else ""
            if prefix in groups:
                groups[prefix][name[len(prefix) :]] = info
                break
            if not root:
                break
            root = root.rpartition("/")[0]
    return groups


def _register_entry(z, members):
    """Persist only the files owned by one SKILL.md, including its original prefix."""
    _reserve(sum(e.file_size for e in members.values()))
    with tempfile.NamedTemporaryFile(dir=STORE) as staged:
        with zipfile.ZipFile(staged, "w") as out:
            for name in sorted(members):
                e = members[name]
                # Rebuild headers so archive comments and custom extra fields
                # cannot carry data from the parent collection into a download.
                entry = zipfile.ZipInfo(e.filename)
                entry.compress_type = zipfile.ZIP_DEFLATED
                entry.file_size = e.file_size
                mode = 0o755 if (e.external_attr >> 16) & 0o111 else 0o644
                entry.external_attr = (stat.S_IFREG | mode) << 16
                with z.open(e) as src, out.open(entry, "w") as dst:
                    shutil.copyfileobj(src, dst, length=CHUNK)
        staged.seek(0)
        digest = hashlib.file_digest(staged, "sha256").hexdigest()
        _commit(Path(staged.name), digest)
    return digest


def _register(file, sha, adapter=None, envelope=None):
    with zipfile.ZipFile(file) as z:
        files = _entries(z)
        groups = _partition(files)
        if adapter is not None:
            ensure(len(groups) == 1, "适配描述需对应单一原包入口")
        # Read every stream through its CRC check without retaining binary attachments.
        for e in files.values():
            with z.open(e) as f:
                while f.read(CHUNK):
                    pass
        records = []
        for root, members in groups.items():
            entry = next(k for k in members if k.lower() == "skill.md")
            prompt = z.read(members[entry]).decode("utf-8-sig")
            ensure(prompt.strip(), "Skill 入口内容为空")
            m = re.search(r"^name:\s*([^\n]+)", prompt, re.M)
            name = (
                m.group(1).strip() if m else root.strip("/").split("/")[-1]
            ) or "Skill"
            info = dict(sha256=sha, root=root, files=len(members))
            data = dict(entry=entry, prompt=prompt)
            if adapter:
                name = adapter.get("name") or name
                ensure(isinstance(name, str) and name.strip(), "适配名称无效")
                info["envelope"] = envelope
            data["refs"] = {
                n: z.read(members[n]).decode("utf-8-sig")
                for n in MANIFESTS
                if n in members
            }
            if data["refs"] and "scripts/run.py" in members:
                data["script"] = True
            manifest = contracts.manifest(data)
            if not manifest or manifest.mode != "script":
                data.pop("script", None)
            others = members.keys() - MANIFESTS - {entry}
            data["package"] = dict(
                **info,
                single=len(groups) == 1,
                extras=bool(others),
                legacy=bool(manifest),
                executable=any(
                    Path(n).suffix.lower() not in REFERENCE_TYPES
                    or (members[n].external_attr >> 16) & 0o111
                    for n in others
                ),
            )
            records.append((name[:110], data))
        # Finish validating every entry before committing anything. The broker
        # mounts a whole archive, so nested Skills must have distinct archives.
        if len(groups) > 1:
            for _, d in records:
                info = d["package"]
                info.update(
                    sha256=_register_entry(z, groups[info["root"]]), single=True
                )
        else:
            _commit(file, sha)
        return records


def unpack(raw):
    """Validate first. The immutable original stays outside job/catalog JSON."""
    source = io.BytesIO(raw) if isinstance(raw, (bytes, bytearray)) else raw
    source.seek(0)
    with _staging(source) as (file, digest):
        with zipfile.ZipFile(file) as z:
            files = _entries(z)
            if (
                "factuality-adapter.json" in files
                and "original.zip" in files
                and not any(n.rsplit("/", 1)[-1].lower() == "skill.md" for n in files)
            ):
                ensure(
                    set(files) == {"original.zip", "factuality-adapter.json"},
                    "适配包应只包含 original.zip 与 factuality-adapter.json",
                )
                adapter = json.loads(
                    z.read("factuality-adapter.json").decode("utf-8-sig")
                )
                ensure(
                    isinstance(adapter, dict) and adapter.get("version") == "2.0",
                    "需要 2.0 适配描述",
                )
                with (
                    z.open("original.zip") as original,
                    _staging(original) as (inner, sha),
                ):
                    ensure(adapter.get("sha256") == sha, "适配描述与原包版本不一致")
                    records = _register(inner, sha, adapter, digest)
                    _commit(file, digest)
            else:
                records = _register(file, digest)
    return records


def _root(z, info):
    groups = _partition(_entries(z))
    ensure(info["root"] in groups, "找不到已登记的入口")
    return groups[info["root"]]


def normalize(skill):
    """Attach only this revision's archive. Never trust a client-supplied path.

    Pre-archive releases stored base64 strings inline. Preserve those bytes in a
    deterministic ZIP for the worker. Old collection records may point to a
    shared ZIP, so re-index and isolate the requested root before mounting.
    """
    current = skill.get("package") or skill.get("native")
    if skill.get("package") and "legacy" in current and current.get("single"):
        return skill
    if current:
        file = _path(current["sha256"])
        _check_file(file, current["sha256"])
        records = _register(file, current["sha256"])
        data = next(
            (d for _, d in records if d["package"]["root"] == current["root"]), None
        )
        ensure(data is not None, "找不到原始入口")
        for key in ("envelope", "edited"):
            if key in current:
                data["package"][key] = current[key]
    elif skill.get("archive") or skill.get("script") or skill.get("refs"):
        members = dict(skill.get("archive", {}))
        for name, value in skill.get("refs", {}).items():
            members.setdefault(name, base64.b64encode(value.encode()).decode())
        if isinstance(skill.get("script"), str) and skill.get("script"):
            members.setdefault("scripts/run.py", skill["script"])
        with tempfile.TemporaryFile() as packed:
            with zipfile.ZipFile(packed, "w") as z:
                entry = skill.get("entry", "SKILL.md")
                z.writestr(zipfile.ZipInfo(entry), skill["prompt"])
                for name, value in sorted(members.items()):
                    z.writestr(
                        zipfile.ZipInfo(name), base64.b64decode(value, validate=True)
                    )
            records = unpack(packed)
        ensure(len(records) == 1, "存量 Skill 入口不唯一")
        data = records[0][1]
    else:
        return skill
    result = dict(skill)
    result.pop("native", None)
    result.update(
        package=data["package"],
        archive={},
        refs=data["refs"],
        entry=data["entry"],
        script=data.get("script", False),
    )
    return result


def needs_exec(skill):
    return bool(
        skill.get("script")
        or skill.get("native")
        or skill.get("package", {}).get("executable")
    )


def execution_skill(skill, *, with_archive=True):
    """Only hydrate legacy data for its existing broker and prompt contract."""
    skill = normalize(skill)
    spec = skill.get("package")
    if not spec or not spec["legacy"]:
        return skill
    path = _path(spec["sha256"])
    _check_file(path, spec["sha256"])
    with zipfile.ZipFile(path) as z:
        files = _root(z, spec)
        refs, archive = {}, {}
        for name, e in files.items():
            if name.lower() == "skill.md":
                continue
            if name.lower().endswith((".txt", ".md", ".json", ".csv")):
                refs[name] = z.read(e).decode("utf-8", "replace")
            if with_archive and skill.get("script"):
                archive[name] = base64.b64encode(z.read(e)).decode()
        return dict(skill, archive=archive, refs=refs)


def download_path(d, fmt):
    if d.get("package") or d.get("native"):
        d = normalize(d)
    if fmt == "adapter":
        envelope = d.get("package", {}).get("envelope")
        ensure(envelope, "此版本未附适配描述")
        _check_file(_path(envelope), envelope)
        return _path(envelope)
    ensure(fmt in ("original", "4.2", "4.3"), "不支持该导出格式")
    spec = d.get("package")
    if spec:
        _check_file(_path(spec["sha256"]), spec["sha256"])
    if spec and spec["single"] and not spec.get("edited") and fmt == "original":
        return _path(spec["sha256"])
    return None


def write_export(d, fmt, file):
    """Repackage an edited skill, legacy format, or one member of a collection."""
    if d.get("package") or d.get("native"):
        d = normalize(d)
    with zipfile.ZipFile(file, "w", compression=zipfile.ZIP_DEFLATED) as out:
        out.writestr(d.get("entry", "SKILL.md"), d["prompt"])
        spec = d.get("package")
        if spec:
            with zipfile.ZipFile(_path(spec["sha256"])) as z:
                members = _root(z, spec)
                for name, e in members.items():
                    if name.lower() == "skill.md" or (
                        fmt != "original" and name in MANIFESTS
                    ):
                        continue
                    with (
                        z.open(e) as inp,
                        out.open(name, "w", force_zip64=True) as target,
                    ):
                        shutil.copyfileobj(inp, target, length=CHUNK)
        else:
            for name, value in d.get("archive", {}).items():
                if fmt == "original" or name not in MANIFESTS:
                    out.writestr(name, base64.b64decode(value))
        if fmt != "original":
            refs = d.get("refs", {})
            manifest = refs.get("factuality.json") or refs.get("facutality.json")
            if manifest:
                out.writestr(
                    "facutality.json" if fmt == "4.2" else "factuality.json", manifest
                )
