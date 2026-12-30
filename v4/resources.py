from db import *
import contracts, governance
import skill_packages
from skill_packages import execution_skill, unpack
import re, io, zipfile, base64
from urllib.parse import urlsplit


def endpoint(d):
    p = d["protocol"]
    require(p in ("responses", "messages", "chat"), "接口协议错误")
    s = d["url"].strip().rstrip("/")
    try:
        u = urlsplit(s)
        port = u.port
    except ValueError:
        raise HTTPException(422, "请检查模型服务地址和端口") from None
    require(
        u.scheme in ("http", "https")
        and u.hostname
        and u.username is None
        and u.password is None
        and port != 0
        and not u.netloc.endswith(":")
        and not re.search(r"[\s\\?#\x00-\x1f\x7f]", s),
        "请填写完整的 HTTP 或 HTTPS 模型地址，不要包含账号、密钥、查询参数或片段",
    )
    tails = {
        "responses": "/responses",
        "messages": "/messages",
        "chat": "/chat/completions",
    }
    tail = tails[p]
    if not u.path.endswith(tail):
        require(
            not u.path.endswith(tuple(tails.values())),
            "接口路径与所选协议不一致，请修改协议或填写基础地址",
        )
        s += ("" if re.search(r"/v[0-9]+$", u.path) else "/v1") + tail
    return s


def destination(d):
    # Only the saved connection supplies a model destination. HTTPX handles
    # DNS, Host (including non-standard ports), TLS SNI and verification.
    # This does not change the separate network policy for Skill tools.
    return endpoint(d)


def model(c, owner, i):
    if one(c, "select id from model_grants where id=%s", i):
        return governance.shared_model(c, owner, i)
    a = asset(c, owner, i, "model")
    if a["data"].get("grant"):
        check(
            getattr(c, "fac_space", None) not in (PERSONAL,)
            and getattr(c, "fac_space", None) in (None, governance.group(c, owner))
        )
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


snapshot = governance.snapshot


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
            isinstance(a, list)
            and a
            and all(isinstance(i, str) for i in a)
            and len(a) == len(set(a)),
            "至少选择一项且不能重复",
        )
        for j in a:
            governance.resolve(c, u, j, ref)
        return a

    if kind == "team":

        def positive_int(k, default):
            value = d.get(k, default)
            if isinstance(value, str) and value.strip().isdecimal():
                value = int(value)
            require(type(value) is int and value > 0, "轮次和并发须为正整数")
            return value

        v = dict(
            host=txt("host"),
            experts=ids("experts", "expert"),
            rounds=positive_int("rounds", 3),
            parallel=positive_int("parallel", 5),
        )
        governance.resolve(c, u, v["host"], "expert")
        require(v["host"] not in v["experts"], "主持人须独立于参与讨论的专家")
        return v
    if kind == "expert":
        return dict(role=txt("role", 131072), skills=ids("skills", "skill"))
    if kind == "skill":
        prev = old or {}
        prompt = d.get("prompt", prev.get("prompt"))
        require(isinstance(prompt, str) and prompt.strip(), "请填写 Skill 指令")
        if prev.get("native") or (prev.get("package") and not prev["package"].get("legacy")):
            require(prompt == prev["prompt"], "归档保留原始入口，请导入新版本")
            return prev
        value = {
            k: v for k, v in prev.items()
            if k in ("archive", "refs", "script", "entry", "package")
        }
        if value.get("package") and prompt != prev["prompt"]:
            value["package"] = dict(value["package"], edited=True)
        return value | dict(prompt=prompt)
    require(kind == "model")
    def tokens(k, default):
        n = d.get(k)
        if n is None or n == "":
            return default
        if isinstance(n, str) and n.strip().isdecimal():
            n = int(n)
        require(type(n) is int, "最大输出和上下文须为正整数")
        return n

    v = dict(
        protocol=txt("protocol"),
        url=txt("url", 500),
        model=txt("model"),
        vision=d.get("vision") is True,
        auto=d.get("auto") is True,
        limit=tokens("limit", 16384),
        context=tokens("context", 131072),
    )
    require(256 <= v["limit"] < v["context"] <= 10000000, "请检查最大输出和上下文")
    endpoint(v)
    if not x.get("key"):
        require(
            old and (old.get("url"), old.get("protocol")) == (v["url"], v["protocol"]),
            "首次配置或更换接口需重新填写密钥",
        )
    return v


def extract(path):
    ext = path.suffix.lower()
    if ext == ".pdf":
        import pymupdf

        with pymupdf.open(path) as doc:
            require(doc.is_pdf and not doc.needs_pass, "请上传可直接打开的 PDF")
            require(0 < len(doc) <= 300, "PDF 请控制在 300 页以内")
            parts = [p.get_text().strip() for p in doc]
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
    # Count source text only. An image-only PDF still has an original for tools.
    minimum = 0 if ext == ".pdf" else 1
    require(minimum <= sum(map(len, parts)) <= 300000, "文件无可读文字或超过 30 万字符")
    if ext == ".pdf":
        marker = "【本页未提取到文字，内容未核实。需用 OCR 或视觉工具核对原页。】"
        parts = [text or marker for text in parts]
    return "\n".join(f"【第{i + 1}页/段】\n{p}" for i, p in enumerate(parts)), len(
        parts
    )
