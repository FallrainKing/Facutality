"""Read and write portable Skill bundles without extracting or running their files."""

import io
import json
import re
import stat
import unicodedata
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import PurePosixPath

from .db import SKILL_KEYS

LIMIT = 40 * 1024 * 1024
MAX_FILES = 2000
OPTIONS = ".facutality.json"
DEFAULTS = dict(
    scope="all",
    rounds=3,
    disabled_tools=[],
    rng=True,
    deep=False,
    images=True,
    format="按原文位置列出依据、影响与待核项。",
)
HEADER = re.compile(r"\A---[ \t]*\r?\n(.*?)^---[ \t]*(?:\r?\n|\Z)", re.DOTALL | re.MULTILINE)
NAME = re.compile(r"^name:[ \t]*([^\r\n]*)", re.MULTILINE)


@dataclass
class Package:
    source: str
    name: str
    spec: dict
    files: dict[str, tuple[bytes, int]]


def markdown(raw):
    if len(raw) > 150000:
        raise ValueError("SKILL.md 超过 150 KB")
    text = raw.decode("utf-8-sig")
    header = HEADER.match(text)
    name = NAME.search(header[1]) if header else None
    value = name[1].strip() if name else ""
    if value.startswith('"') and value.endswith('"'):
        try:
            value = json.loads(value)
        except ValueError:
            value = value.strip('"')
    elif value.startswith("'") and value.endswith("'"):
        value = value[1:-1].replace("''", "'")
    return (
        value,
        text[: header.end()] if header else "",
        text[header.end() :] if header else text,
    )


def options(raw):
    if len(raw) > 150000:
        raise ValueError("配置文件超过 150 KB")
    obj = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(obj, dict) or not isinstance(obj.get("spec", obj), dict):
        raise ValueError("Skill 的 JSON 配置格式不正确")
    spec = dict(obj.get("spec", obj))
    spec.pop("name", None)
    if set(spec) - SKILL_KEYS:
        raise ValueError("配置含不支持的字段")
    return obj.get("name"), DEFAULTS | spec


def read_archive(stream, remaining):
    files = {}
    seen = set()
    with zipfile.ZipFile(stream) as archive:
        if len(archive.filelist) > MAX_FILES:
            raise ValueError("ZIP 内条目过多，最多 2000 项")
        for entry in archive.infolist():
            path = entry.orig_filename.replace("\\", "/")
            while path.startswith("./"):
                path = path[2:]
            if not path and entry.is_dir():
                continue
            mode = entry.external_attr >> 16
            if (
                not path
                or len(path) > 600
                or ":" in path
                or any(ord(c) < 32 for c in path)
                or any(
                    p in ("", ".", "..") or p.endswith((" ", "."))
                    for p in path.removesuffix("/").split("/")
                )
                or stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR)
                or entry.flag_bits & 1
                or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            ):
                raise ValueError("ZIP 包含不安全路径、链接、加密文件或不支持的压缩方式")
            parts = path.split("/")
            if (
                entry.is_dir()
                or "__MACOSX" in parts
                or parts[-1] == ".DS_Store"
                or parts[-1].startswith("._")
            ):
                continue
            key = unicodedata.normalize("NFC", path).casefold()
            if parts[-1].casefold() == OPTIONS and parts[-1] != OPTIONS:
                raise ValueError("请使用小写的 .facutality.json 配置文件")
            if key in seen:
                raise ValueError("ZIP 内存在重复文件路径")
            seen.add(key)
            remaining -= entry.file_size
            if remaining < 0:
                raise ValueError("解压后总大小不能超过 40 MB")
            data = archive.read(entry)
            if len(data) != entry.file_size:
                raise ValueError("ZIP 文件大小不匹配")
            files[path] = (data, mode & 0o777 or 0o644)
    for key in seen:
        if any(str(parent) in seen for parent in PurePosixPath(key).parents):
            raise ValueError("ZIP 内文件与目录重名")
    return files


def parse_file(filename, stream, remaining=LIMIT):
    stem = PurePosixPath(filename).stem
    if not filename.lower().endswith(".zip"):
        raw = stream.read(150001)
        if filename.lower().endswith(".json"):
            name, spec = options(raw)
            return [Package(filename, name or stem, spec, {})]
        if not filename.lower().endswith((".md", ".txt")):
            raise ValueError("请选择 ZIP、Markdown、TXT 或 JSON 文件")
        name, _, body = markdown(raw)
        return [
            Package(
                filename,
                name or stem,
                DEFAULTS | {"prompt": body.strip()},
                {"SKILL.md": (raw, 0o644)},
            )
        ]

    files = read_archive(stream, remaining)
    roots = [p for p in files if p.split("/")[-1].lower() == "skill.md"]
    if not roots:
        raise ValueError("ZIP 中没有找到 SKILL.md")
    if len(roots) > 20:
        raise ValueError("每次最多导入 20 个 Skill")
    # A nested Skill owns its subtree. Never copy a sibling's assets into another profile.
    packages = []
    claimed = set()
    for path in sorted(roots, key=lambda p: -p.count("/")):
        prefix = path[: -len("SKILL.md")]
        members = {}
        for key, member in files.items():
            if key not in claimed and key.startswith(prefix):
                members["SKILL.md" if key == path else key[len(prefix) :]] = member
                claimed.add(key)
        name, _, body = markdown(members["SKILL.md"][0])
        spec = DEFAULTS.copy()
        if OPTIONS in members:
            _, spec = options(members.pop(OPTIONS)[0])
        fallback = prefix.rstrip("/").split("/")[-1] or stem
        spec["prompt"] = body.strip()
        packages.append(
            Package(f"{filename} / {path}", name or fallback, spec, members)
        )
    return packages


def parse_uploads(uploads):
    packages = []
    remaining = LIMIT
    for upload in uploads:
        filename = PurePosixPath((upload.filename or "").replace("\\", "/")).name
        try:
            items = parse_file(filename, upload.file, remaining)
        except (
            zipfile.BadZipFile,
            UnicodeError,
            zlib.error,
            EOFError,
            OSError,
            RuntimeError,
            RecursionError,
            json.JSONDecodeError,
        ) as exc:
            raise ValueError(
                f"{filename} 无法读取，请检查 ZIP、UTF-8 编码和 JSON 格式"
            ) from exc
        except ValueError as exc:
            raise ValueError(f"{filename} · {exc}") from exc
        remaining -= sum(len(data) for p in items for data, _ in p.files.values())
        packages.extend(items)
        if len(packages) > 20 or sum(len(p.files) for p in packages) > MAX_FILES:
            raise ValueError("每次最多 20 个 Skill、2000 个文件")
    return packages


def render_markdown(name, prompt, original):
    old_name, header, body = markdown(original)
    if old_name == name and body.strip() == prompt:
        return original
    line = "name: " + json.dumps(name, ensure_ascii=False)
    if not header:
        header = "---\n" + line + "\n---\n"
    elif old_name != name:
        if NAME.search(header):
            header = NAME.sub(lambda _: line, header, count=1)
        else:
            header = header.replace("\n", "\n" + line + "\n", 1)
    return (
        header.rstrip("\r\n")
        + "\n"
        + (body if body.strip() == prompt else prompt + "\n")
    ).encode()


def export_zip(packages):
    buffer = io.BytesIO()
    total = count = 0
    with zipfile.ZipFile(buffer, "w") as archive:
        for i, package in enumerate(packages, 1):
            folder = re.sub(r"[^\w.-]+", "-", package.name).strip(".-") or "skill"
            prefix = f"{i:02}-{folder}/" if len(packages) > 1 else ""
            members = package.files.copy()
            raw, mode = members.get("SKILL.md", (b"", 0o644))
            members["SKILL.md"] = (
                render_markdown(package.name, package.spec["prompt"], raw),
                mode,
            )
            settings = {
                k: v
                for k, v in package.spec.items()
                if k in SKILL_KEYS and k != "prompt"
            }
            members[OPTIONS] = (
                json.dumps(settings, ensure_ascii=False, indent=2).encode(),
                0o644,
            )
            for path, (data, mode) in members.items():
                count += 1
                total += len(data)
                if total > LIMIT or count > MAX_FILES or len(prefix + path) > 600:
                    raise ValueError(
                        "组合超过 40 MB、2000 个文件或路径过长，请拆分下载"
                    )
                info = zipfile.ZipInfo(prefix + path)
                info.create_system = 3
                info.external_attr = (stat.S_IFREG | mode) << 16
                archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
    return buffer.getvalue()
