"""One-time migration. Never publish previously private reviews into an admin inbox."""

import sqlite3, shutil
from .core import *


def import_old(c, a):
    d = domain(c, "原工作区")
    for r in a.execute("select * from users"):
        user(c, d, r["name"], r["pw"], 1 if r["role"] == "admin" else 2, r["id"])
    for r in a.execute("select * from disabled"):
        run(c, "update users set disabled=1 where id=%s", r["user"])
    for r in a.execute("select * from profiles"):
        cfg = json.loads(r["payload"])
        archived = cfg.get("protocol") == "offline"
        members = a.execute(
            "select * from skill_files where profile=?", (r["id"],)
        ).fetchall()
        enabled = not members or bool(
            a.execute(
                "select 1 from enabled_tools where profile=?", (r["id"],)
            ).fetchone()
        )
        run(
            c,
            "insert into profiles values(%s,%s,%s,%s,%s,%s,%s,%s)",
            r["id"],
            d,
            r["kind"],
            r["name"],
            r["payload"],
            enabled,
            archived,
            r["ts"] * 1000,
        )
        for b in members:
            run(
                c,
                "insert into bundles values(%s,%s,%s,%s)",
                b["profile"],
                b["path"],
                b["content"],
                b["mode"],
            )
    cfg = json.loads(
        a.execute(
            "select config from plans join courses on courses.id=plans.course and active=rev"
        ).fetchone()[0]
    )
    run(
        c,
        "update domains set model=%s,skill=%s where id=%s",
        cfg["model_id"],
        cfg["skill_id"],
        d,
    )
    (path / d).mkdir(exist_ok=True)
    for r in a.execute(
        """select j.*,s.name title,q.teacher,q.report,q.feedback,q.state review, a.pdf,a.data,u.role from jobs j
        join sessions s on s.id=j.session join users u on j.owner=u.id left join submissions q on q.job=j.id
        left join access_files a on a.submission=q.id where j.kind='audit' and (q.id is not null or u.role='admin')"""
    ):
        i = r["id"]
        t = r["created"] * 1000
        state = (
            "questioned"
            if r["review"] == "需补证"
            else (
                "archived" if r["review"] == "已结案" or not r["teacher"] else "pending"
            )
        )
        run(
            c,
            "insert into submissions values(%s,%s,%s,%s,%s,1,%s,%s)",
            i,
            d,
            r["owner"],
            r["title"][:220],
            state,
            t,
            t,
        )
        run(c, "insert into versions values(%s,%s,%s,1,%s)", i, d, i, t)
        run(
            c,
            "insert into posts values(%s,%s,%s,%s,1,'upload',%s,%s)",
            i,
            d,
            i,
            r["owner"],
            dump(doc("历史提交 · 仅保留原共享范围")),
            t,
        )
        if r["feedback"]:
            run(
                c,
                "insert into posts values(%s,%s,%s,%s,1,'reply',%s,%s)",
                uid(),
                d,
                i,
                r["teacher"],
                dump(doc(r["feedback"])),
                t + 1,
            )
        for f in json.loads(r["files"]):
            if (
                r["role"] != "admin"
                and not r["pdf" if f["alias"].endswith(".pdf") else "data"]
            ):
                continue
            file = Path("/import/runs") / i / "in" / f["alias"]
            if not file.is_file():
                raise RuntimeError("Missing authorized file")
            fid = uid()
            shutil.copyfile(file, path / d / fid)
            assert (
                hashlib.sha256((path / d / fid).read_bytes()).hexdigest() == f["sha256"]
            )
            run(
                c,
                "insert into attachments values(%s,%s,%s,%s,%s,%s,%s)",
                fid,
                d,
                i,
                f["name"],
                f["alias"],
                f["sha256"],
                file.stat().st_size,
            )
        result = r["report"] or r["result"]
        run(
            c,
            "insert into jobs(id,domain,version_id,state,config,result,created,updated) values(%s,%s,%s,%s,%s,%s,%s,%s)",
            i,
            d,
            i,
            r["state"],
            r["config"],
            result,
            t,
            t,
        )
        for e in a.execute("select * from traces where job=?", (i,)):
            run(
                c,
                "insert into events(job,stage,payload,created) values(%s,%s,%s,%s)",
                i,
                e["stage"][:500],
                e["payload"],
                e["ts"] * 1000,
            )
        event(c, i, "旧版记录 · 原授权范围")


def doc(text):
    return {
        "type": "doc",
        "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}],
    }


with tx() as c:
    if not one(c, "select id from users limit 1"):
        if Path("/import/fac.db").exists():
            a = sqlite3.connect("file:/import/fac.db?mode=ro&immutable=1", uri=True)
            a.row_factory = sqlite3.Row
            assert a.execute("select count(*) from courses").fetchone()[0] == 1
            import_old(c, a)
        name = "platform-" + secrets.token_hex(4)
        pw = secrets.token_urlsafe(22)
        user(c, None, name, password(pw), 0)
        f = Path("/setup/bootstrap")
        f.write_text(name + "\n" + pw + "\n")
        f.chmod(0o600)
    for t in ["users", "domains", "profiles", "submissions", "jobs", "attachments"]:
        print(t, one(c, "select count(*) n from " + t)["n"])
