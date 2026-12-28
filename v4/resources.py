from db import *
import contracts
import re, io, zipfile, base64, ipaddress, socket
from urllib.parse import urlsplit


def endpoint(d):
    p = d["protocol"]
    require(p in ("responses", "messages", "chat"), "接口协议错误")
    s = d["url"].strip().rstrip("/")
    u = urlsplit(s)
    require(
        u.scheme == "https"
        and u.hostname
        and not u.username
        and not u.password
        and not u.query
        and not u.fragment
        and u.port in (None, 443),
        "请使用 HTTPS 标准端口，不要在地址中包含密钥",
    )
    tail = {
        "responses": "/responses",
        "messages": "/messages",
        "chat": "/chat/completions",
    }[p]
    if not s.endswith(tail):
        s += ("" if re.search(r"/v[0-9]+$", s) else "/v1") + tail
    return s


def destination(d):
    import httpx

    url = httpx.URL(endpoint(d))
    if d.get("_pin"):
        policy = json.loads(cipher.decrypt(d["_pin"].encode()))
        check(
            policy["id"] == d.get("_id")
            and policy["owner"] == d.get("_owner")
            and policy["protocol"] == d["protocol"]
            and policy["url"] == endpoint(d),
            "固定授权已失效",
        )
        current = [
            x[4][0] for x in socket.getaddrinfo(url.host, 443, type=socket.SOCK_STREAM)
        ]
        for x in current:
            if x in policy["addresses"]:
                return url.copy_with(host=x), url.host
        raise ValueError("解析结果与固定授权不同")
    for x in socket.getaddrinfo(url.host, 443, type=socket.SOCK_STREAM):
        ip = ipaddress.ip_address(x[4][0])
        if ip.is_global and not (
            ip.is_multicast or ip.is_loopback or ip.is_link_local or ip.is_unspecified
        ):
            return url.copy_with(host=str(ip)), url.host
    raise ValueError("地址不可用")


def model(c, owner, i):
    a = asset(c, owner, i, "model")
    if a["data"].get("grant"):
        g = check(
            one(
                c,
                "select * from shares where id=%s and target=%s and state='accepted' and expiry>%s for update",
                a["data"]["grant"],
                owner,
                now(),
            ),
            "调用授权已失效",
            409,
        )
        cost = one(
            c, "select coalesce(sum(tokens),0) n from calls where grantid=%s", g["id"]
        )["n"]
        check(cost < g["cap"], "共享额度已用完", 409)
        a = asset(c, g["owner"], g["asset"], "model")
        check(not a["data"].get("grant"), "不能转授权")
    return a


def snapshot(c, owner, i):
    team = asset(c, owner, i, "team")
    t = team["data"]
    profiles = []
    for k in [t["host"]] + t["experts"]:
        x = asset(c, owner, k, "expert")
        e = x["data"]
        m = model(c, owner, e["model"])
        skills = []
        for j in e["skills"]:
            a = asset(c, owner, j, "skill")
            s = a["data"]
            skills.append(
                dict(
                    id=j,
                    name=a["name"],
                    rev=a["rev"],
                    prompt=s["prompt"],
                    refs=s.get("refs", {}),
                    hash=sha(dump([s["prompt"], s.get("archive", {})])),
                    script=s.get("script", ""),
                    archive=s.get("archive", {}) if s.get("script") else {},
                )
            )
        contracts.initial({"skills": skills}, [])
        profiles.append(
            dict(
                id=k,
                name=x["name"],
                rev=x["rev"],
                role=e["role"],
                model=e["model"],
                modelRev=m["rev"],
                skills=skills,
            )
        )
    require(
        len(set(x["name"] for x in profiles)) == len(profiles),
        "同一团队的专家名称须不同",
    )
    return dict(
        name=team["name"],
        id=i,
        rev=team["rev"],
        host=profiles[0],
        experts=profiles[1:],
        rounds=t.get("rounds", 2),
        parallel=t.get("parallel", 2),
    )


def clean(c, u, kind, x, old=None):
    d = x["data"]
    require(isinstance(d, dict))

    def txt(k, n=200):
        v = d.get(k, "")
        require(isinstance(v, str) and 0 < len(v.strip()) <= n, "字段为空或过长 " + k)
        return v.strip()

    def ids(k, ref):
        a = d.get(k)
        require(
            isinstance(a, list) and 1 <= len(a) <= 8 and len(a) == len(set(a)),
            "至少选择一项且不能重复",
        )
        for j in a:
            asset(c, u, j, ref)
        return a

    if kind == "team":
        v = dict(
            host=txt("host"),
            experts=ids("experts", "expert"),
            rounds=int(d.get("rounds", 2)),
            parallel=int(d.get("parallel", 2)),
        )
        asset(c, u, v["host"], "expert")
        require(
            v["host"] not in v["experts"]
            and 1 <= v["rounds"] <= 3
            and 1 <= v["parallel"] <= 5,
            "主持人须独立，轮次 1–3，并发 1–5",
        )
        return v
    if kind == "expert":
        asset(c, u, txt("model"), "model")
        return dict(
            role=txt("role", 6000), model=txt("model"), skills=ids("skills", "skill")
        )
    if kind == "skill":
        return {
            k: v
            for k, v in (old or {}).items()
            if k in ["archive", "refs", "script", "entry"]
        } | dict(prompt=txt("prompt", 48000))
    require(kind == "model")
    v = dict(
        protocol=txt("protocol"),
        url=txt("url", 500),
        model=txt("model"),
        limit=int(d.get("limit", 16384)),
        context=int(d.get("context", 131072)),
    )
    require(256 <= v["limit"] < v["context"] <= 10000000, "请检查最大输出和上下文")
    endpoint(v)
    if not x.get("key"):
        require(
            old and (old["url"], old["protocol"]) == (v["url"], v["protocol"]),
            "首次配置或更换接口需重新填写密钥",
        )
    return v


def unpack(raw):
    z = zipfile.ZipFile(io.BytesIO(raw))
    require(
        len(z.infolist()) <= 300 and sum(t.file_size for t in z.infolist()) <= 5000000,
        "压缩包解压后不能超过 5 MB",
    )
    files = {}
    for t in z.infolist():
        k = t.filename
        require(
            not (
                k.startswith("/")
                or ".." in k.split("/")
                or "\\" in k
                or k in files
                or (t.external_attr >> 16) & 0o170000 == 0o120000
            ),
            "存在不安全路径",
        )
        if not t.is_dir() and not k.startswith("__MACOSX/"):
            files[k] = z.read(t)
    roots = [k[:-8] for k in files if k.split("/")[-1].lower() == "skill.md"]
    require(
        0 < len(roots) <= 16 and len(set(roots)) == len(roots),
        "未找到唯一的 SKILL.md 入口",
    )
    for root in roots:
        part = {
            k[len(root) :]: v
            for k, v in files.items()
            if k.startswith(root)
            and max([r for r in roots if k.startswith(r)], key=len) == root
        }
        entry = next(k for k in part if k.lower() == "skill.md")
        text = part[entry].decode("utf-8-sig")
        require(0 < len(text.strip()) <= 48000, "Skill 入口内容为空或超过限制")
        refs = {
            k: v.decode("utf8", "replace")
            for k, v in part.items()
            if k.lower().endswith((".txt", ".md", ".json", ".csv")) and k != entry
        }
        require(sum(map(len, refs.values())) <= 48000, "参考资料过长，请拆分 Skill")
        data = dict(
            entry=entry,
            prompt=text,
            archive={
                k: base64.b64encode(v).decode() for k, v in part.items() if k != entry
            },
            refs=refs,
        )
        if "scripts/run.py" in part:
            data["script"] = data["archive"]["scripts/run.py"]
        contracts.manifest(data)
        match = re.search(r"^name:\s*([^\n]+)", text, re.M)
        yield (
            (match.group(1) if match else root.strip("/").split("/")[-1] or "Skill")[
                :100
            ],
            data,
        )


def extract(path):
    ext = path.suffix.lower()
    if ext == ".pdf":
        import pymupdf

        with pymupdf.open(path) as doc:
            require(0 < len(doc) <= 300, "PDF 请控制在 300 页以内")
            parts = [p.get_text().strip() for p in doc]
            require(all(parts), "含无文本页，请先 OCR。当前无法核实纯图像内容")
    elif ext in (".txt", ".md", ".csv"):
        parts = [path.read_text("utf-8-sig")]
    elif ext in (".docx", ".pptx", ".xlsx"):
        with zipfile.ZipFile(path) as z:
            require(sum(t.file_size for t in z.infolist()) < 60000000)
        if ext == ".docx":
            import docx

            doc = docx.Document(path)
            parts = [
                "\n".join(
                    [p.text for p in doc.paragraphs]
                    + [
                        " | ".join(cell.text for cell in row.cells)
                        for t in doc.tables
                        for row in t.rows
                    ]
                )
            ]
        elif ext == ".pptx":
            from pptx import Presentation

            parts = [
                "\n".join(getattr(x, "text", "") for x in s.shapes)
                for s in Presentation(path).slides
            ]
        else:
            import openpyxl

            parts = []
            for s in openpyxl.load_workbook(path, read_only=True):
                require((s.max_row or 0) * (s.max_column or 0) < 200000, "表格过大")
                parts.append(s.title + "\n" + "\n".join(str(row) for row in s.values))
    else:
        require(False, "不支持该文件格式")
    require(0 < sum(map(len, parts)) <= 300000, "文件无可读文字或超过 30 万字符")
    return "\n".join(f"【第{i + 1}页/段】\n{p}" for i, p in enumerate(parts)), len(
        parts
    )
