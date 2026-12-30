"""Offline linter for the recommended bindings profile. Python 3.9+, standard library."""
import argparse
import hashlib
import json
import math
import re
import sys
from pathlib import Path


def need(ok, message):
    if not ok:
        raise ValueError(message)


def load(path):
    def object_hook(pairs):
        data = dict(pairs)
        need(len(pairs) == len(data), f"{path.name} 有重复的 JSON 键")
        return data

    data = json.loads(path.read_text("utf-8-sig"), object_pairs_hook=object_hook)
    json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return data


def shape(value, schema, defs, at=""):
    """Only the keywords used in the bundled schema. No external references."""
    if "$ref" in schema:
        schema = defs[schema["$ref"].split("/")[-1]]
    kind = schema["type"]
    types = {"integer": (int,), "number": (int, float), "string": (str,),
             "array": (list,), "object": (dict,), "boolean": (bool,)}
    need(type(value) in types[kind], f"{at or '/'} 需要 {kind}")
    if kind == "object":
        props = schema["properties"]
        for name in schema.get("required", []):
            need(name in value, f"{at}/{name} 缺少字段")
        if "oneOf" in schema:
            count = sum(set(opt["required"]) <= value.keys() for opt in schema["oneOf"])
            need(count == 1, f"{at} 请只选 target 或 evidence_ids 之一")
        for key in value:
            if key in props:
                shape(value[key], props[key], defs, at + "/" + key)
            else:
                need(schema.get("additionalProperties", True), f"{at}/{key} 非推荐字段")
    elif kind == "array":
        need(schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", len(value)),
             f"{at} 数组长度错误")
        for n, item in enumerate(value):
            sub = schema["prefixItems"][n] if "prefixItems" in schema else schema["items"]
            shape(item, sub, defs, f"{at}/{n}")
        if schema.get("uniqueItems"):
            need(len(set(value)) == len(value), f"{at} 引用重复")
    elif kind == "string":
        pattern = schema["pattern"]
        need(re.search(pattern, value) and not (pattern.endswith("$") and value.endswith("\n")),
             f"{at} 格式不符或为空")
    elif kind in ("integer", "number"):
        need(schema.get("minimum", -math.inf) <= value <= schema.get("maximum", math.inf)
             and value > schema.get("exclusiveMinimum", -math.inf), f"{at} 数值越界")


def inputs_by_alias(inputs, folder):
    need(isinstance(inputs, list) and inputs, "请提供独立的原件清单数组")
    by_alias, seen = {}, set()
    for i, item in enumerate(inputs):
        where = f"inputs/{i}"
        need(isinstance(item, dict) and all(isinstance(item.get(k), str) and item[k].strip()
             for k in ("id", "alias", "name", "hash")), f"{where} 缺少 id、alias、name 或 hash")
        alias = item["alias"]
        need(alias not in by_alias and item["id"] not in seen, f"{where} alias 或 id 重复")
        need(re.fullmatch("[0-9a-fA-F]{64}", item["hash"]), f"{where} hash 应为 SHA-256")
        need(type(item.get("pages")) is int and item["pages"] > 0, f"{where} 页数错误")
        need(alias not in (".", "..") and not re.search(r"[/\\:\x00]", alias),
             f"{where} alias 须为文件别名")
        if folder:
            path = folder / alias
            need(not path.is_symlink() and path.is_file(), f"{where} 原件缺失或为软链接")
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1048576), b""):
                    digest.update(block)
            need(digest.hexdigest() == item["hash"].lower(), f"{where} 原件与清单哈希不匹配")
        by_alias[alias] = item
        seen.add(item["id"])
    return by_alias


def resolve(doc, path):
    need(path.startswith("/") and not re.search(r"~(?![01])|[\x00-\x1f]", path),
         f"{path} 指针格式错误")
    for key in path[1:].split("/"):
        key = key.replace("~1", "/").replace("~0", "~")
        if isinstance(doc, list):
            need(re.fullmatch("0|[1-9][0-9]*", key) and len(key) <= len(str(len(doc)))
                 and int(key) < len(doc), f"{path} 数组下标无效")
            doc = doc[int(key)]
        else:
            need(isinstance(doc, dict) and key in doc, f"{path} 字段不存在")
            doc = doc[key]
    return doc


def check(doc, inputs):
    schema = load(Path(__file__).with_name("bindings.schema.json"))
    shape(doc, schema, schema["$defs"])
    errors, links, valid, rules = [], {}, set(), set()
    reserved = set("""
        constructor __proto__ prototype toString valueOf toLocaleString hasOwnProperty
        propertyIsEnumerable isPrototypeOf __defineGetter__ __defineSetter__
        __lookupGetter__ __lookupSetter__
    """.split())

    def source(s):
        need("file" in s and "sha256" in s, "请同时提供 file 和 sha256")
        item = inputs.get(s["file"])
        need(item and item["name"].lower().endswith(".pdf"), "别名未指向输入 PDF")
        need(item["hash"].lower() == s["sha256"].lower(), "SHA-256 与该输入不符")
        need(not any(other is not item and s["file"] in (other["name"], other["id"])
                     and item["hash"].lower() == other["hash"].lower()
                     for other in inputs.values()), "文件标识与摘要不能唯一确定输入")
        return item

    def refs(ids, allowed):
        need(type(ids) is list and ids and all(isinstance(x, str) and x in allowed for x in ids),
             "存在缺失、越界或无效引用")
        need(len(set(ids)) == len(ids), "引用重复")

    def bind(path, ids):
        refs(ids, valid)
        value = resolve(doc, path)
        parent = re.match(r"^/evidence/([0-9]+)/", path)
        if parent:
            need(ids == [doc["evidence"][int(parent[1])]["id"]], f"{path} 不能跳到另一条证据")
        finding = re.match(r"^/findings/([0-9]+)/", path)
        if finding and path.endswith("/title"):
            declared = doc["findings"][int(finding[1])].get("evidence_ids")
            need(not declared or ids == declared, f"{path} 不能重定向问题标题")
        need(type(value) in (int, float) or isinstance(value, str) and value.strip(),
             f"{path} 须指向非空字符串或数字")
        need(links.get(path, ids) == ids, f"{path} 目标冲突，不能重定向")
        links[path] = ids

    if "source" in doc:
        try:
            source(doc["source"])
        except ValueError as e:
            errors.append(f"/source {e}")
    for kind in ("evidence", "rules", "findings"):
        seen = set()
        for n, row in enumerate(doc.get(kind, [])):
            path, key = f"/{kind}/{n}", row["id"]
            try:
                need(key not in seen, f"重复 id {key}")
                seen.add(key)
                if kind == "evidence":
                    need(not {"file_id", "hash"}.intersection(row), "请用 file 和 sha256")
                    item = source(row if "file" in row or "sha256" in row else doc.get("source", {}))
                    need(row["page"] <= item["pages"], "物理页超过输入页数")
                    valid.add(key)
                    if "label" in row:
                        bind(path + "/label", [key])
                    for x, y, w, h in row.get("rects", []):
                        need(x + w <= 1.000001 and y + h <= 1.000001, "矩形超出页面")
                else:
                    if kind == "rules":
                        need(row["status"] not in reserved, "保留状态字")
                        rules.add(key)
                    else:
                        need(row.get("category") not in reserved, "保留类别字")
                        if "rule_ids" in row:
                            refs(row["rule_ids"], rules)
                    if "evidence_ids" in row:
                        refs(row["evidence_ids"], valid)
                        if kind == "findings":
                            bind(path + "/title", row["evidence_ids"])
            except ValueError as e:
                errors.append(f"{path} {e}")

    for n, b in enumerate(doc.get("bindings", [])):
        path = b["field"]
        try:
            if "/*/" in path:
                prefix, suffix = path.split("/*/", 1)
                need(prefix and suffix and "/*/" not in "/" + suffix and "target" in b,
                     "只支持单层数组通配，须指定 target")
                rows = resolve(doc, prefix)
                need(isinstance(rows, list) and rows, f"{prefix} 须为非空数组")
                for i, row in enumerate(rows):
                    need(isinstance(row, dict) and b["target"] in row, f"{prefix}/{i} 缺少目标列")
                    ids = row[b["target"]]
                    bind(f"{prefix}/{i}/{suffix}", [ids] if isinstance(ids, str) else ids)
            else:
                bind(path, b["evidence_ids"] if "evidence_ids" in b else [b["target"]])
        except ValueError as e:
            errors.append(f"/bindings/{n} {e}")
    need(not errors, "\n".join(errors))
    return links


def main():
    cli = argparse.ArgumentParser(description="校验单个可定位 JSON 附件与独立原件清单")
    cli.add_argument("report", type=Path)
    cli.add_argument("--inputs", type=Path, required=True)
    cli.add_argument("--input-dir", type=Path, help="按 alias 读取实际原件并复算摘要")
    args = cli.parse_args()
    try:
        inputs = inputs_by_alias(load(args.inputs), args.input_dir)
        links = check(load(args.report), inputs)
        print(f"通过，{len(links)} 个可定位字段。"
              + ("已复算文件摘要。" if args.input_dir else "仅核对清单，未读取原件。"))
        for path, ids in links.items():
            print(f"{path} -> {', '.join(ids)}")
    except (OSError, ValueError, RecursionError) as e:
        print(f"未通过\n{e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
