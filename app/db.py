"""Durable Firework-style jobs, event cursor and immutable course revisions."""

import hashlib
import json
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("FAC_DATA", ROOT / "var")).resolve()
DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
SKILL = ROOT / "skills/ai-gengtongxue"
COMMIT = "f54a6113006f7578bd8e66910e4c45d8c3cfa109"


def uid():
    return secrets.token_hex(16)


def now():
    return int(time.time())


def dump(v):
    return json.dumps(v, ensure_ascii=False, allow_nan=False)


def hashstr(s):
    return hashlib.sha256(s.encode()).hexdigest()


@contextmanager
def db(write=False):
    c = sqlite3.connect(DATA / "fac.db", timeout=12)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        if write:
            c.execute("BEGIN IMMEDIATE")
        yield c
        c.commit()
    finally:
        c.close()


def one(c, q, *params):
    row = c.execute(q, params).fetchone()
    return dict(row) if row else None


def many(c, q, *params):
    return [dict(r) for r in c.execute(q, params)]


def event(c, j, status, note):
    c.execute(
        "INSERT INTO events(job,status,note,ts) VALUES(?,?,?,?)",
        (j, status, note, now()),
    )
    c.execute("UPDATE jobs SET state=?,updated=? WHERE id=?", (status, now(), j))


def secret(value, decrypt=False):
    f = Fernet((DATA / "seal.key").read_bytes())
    return (
        (f.decrypt if decrypt else f.encrypt)(value.encode()).decode() if value else ""
    )


def password(s, salt=None):
    salt = salt or uid()
    return (
        salt
        + ":"
        + hashlib.scrypt(
            s.encode(), salt=salt.encode(), n=32768, r=8, p=1, maxmem=67108864
        ).hex()
    )


def adduser(c, name, pw, role, course):
    i = uid()
    c.execute(
        "INSERT INTO users VALUES(?,?,?,?,?)", (i, name, password(pw), role, course)
    )
    c.execute("INSERT INTO member_info(user,created) VALUES(?,?)", (i, now()))


def job(c, user, kind, config, rev, **kw):
    j = kw.get("id") or uid()
    c.execute(
        "INSERT INTO jobs(id,owner,kind,session,rev,config,files,dedupe,created,state,updated) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            j,
            user,
            kind,
            kw.get("session"),
            rev,
            dump(config),
            dump(kw.get("files", [])),
            kw.get("dedupe"),
            now(),
            "queued",
            now(),
        ),
    )
    from .runtime import freeze
    freeze(c, j, config, kind)
    event(c, j, "queued", "已接收，等待审查")
    return j


SKILL_KEYS = {
    "prompt",
    "format",
    "rng",
    "images",
    "deep",
    "scope",
    "disabled_tools",
    "rounds",
}


def profile(c, course, kind, name, payload):
    i = uid()
    c.execute(
        "INSERT INTO profiles VALUES(?,?,?,?,?,?)",
        (i, course, kind, name, dump(payload), now()),
    )
    return i


def migrate(c):
    c.execute("UPDATE users SET role='admin' WHERE role='teacher'")
    c.execute("UPDATE users SET role='user' WHERE role='student'")
    for t in many(c, "SELECT * FROM courses"):
        course = t["id"]
        if one(c, "SELECT 1 FROM profiles WHERE course=?", course):
            continue
        cfg = json.loads(
            one(
                c,
                "SELECT config FROM plans WHERE course=? AND rev=?",
                course,
                t["active"],
            )["config"]
        )
        model = {k: v for k, v in cfg.items() if k not in SKILL_KEYS}
        model.setdefault("context", 32768)
        model["limit"] = max(model["limit"], 8192)
        skill = {k: v for k, v in cfg.items() if k in SKILL_KEYS}
        skill.setdefault("scope", "all")
        primary = profile(c, course, "model", model.get("model") or "默认模型", model)
        profile(
            c,
            course,
            "model",
            "离线复算",
            model
            | dict(
                protocol="offline",
                key="",
                url="",
                model="",
                stream=False,
                no_thinking=False,
            ),
        )
        standard = profile(c, course, "skill", "论文与数据综合审查", skill)
        if not cfg.get("model_id") and not cfg.get("skill_id"):
            cfg.update(
                model_id=primary, skill_id=standard, skill_name="论文与数据综合审查"
            )
            c.execute(
                "UPDATE plans SET config=? WHERE course=? AND rev=?",
                (dump(cfg), course, t["active"]),
            )
        profile(
            c,
            course,
            "skill",
            "均值复核",
            skill
            | dict(
                scope="average",
                images=False,
                deep=False,
                rng=False,
                prompt="复核分项和平均值，明确等权、加权与舍入差异。",
            ),
        )


def init():
    with db() as c:
        c.executescript("""
  PRAGMA journal_mode=WAL;
  CREATE TABLE IF NOT EXISTS courses(id TEXT PRIMARY KEY,name TEXT,active INTEGER,draft TEXT,version INTEGER,invite TEXT);
  CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,name TEXT UNIQUE,pw TEXT,role TEXT,course TEXT REFERENCES courses(id));
  CREATE TABLE IF NOT EXISTS logins(token TEXT PRIMARY KEY,user TEXT REFERENCES users(id),expires INTEGER);
  CREATE TABLE IF NOT EXISTS plans(course TEXT REFERENCES courses(id),rev INTEGER,config TEXT,ts INTEGER,PRIMARY KEY(course,rev));
  CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY,owner TEXT REFERENCES users(id),name TEXT,archived INTEGER DEFAULT 0,updated INTEGER);
  CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,owner TEXT REFERENCES users(id),kind TEXT,session TEXT REFERENCES sessions(id),rev INTEGER,config TEXT,files TEXT,dedupe TEXT,created INTEGER,state TEXT,updated INTEGER,result TEXT,UNIQUE(owner,dedupe));
  CREATE TABLE IF NOT EXISTS reads(job TEXT REFERENCES jobs(id) ON DELETE CASCADE,unit TEXT,kind TEXT,title TEXT,file TEXT,pages TEXT,lo INTEGER,hi INTEGER,digest TEXT,answer TEXT,receipt TEXT,PRIMARY KEY(job,unit));
  CREATE TABLE IF NOT EXISTS request_cache(job TEXT REFERENCES jobs(id) ON DELETE CASCADE, fingerprint TEXT, stage TEXT, outcome TEXT, response TEXT, attempts INTEGER NOT NULL, PRIMARY KEY(job,fingerprint));
  CREATE INDEX IF NOT EXISTS queue ON jobs(state,created);
  CREATE INDEX IF NOT EXISTS rounds ON jobs(session);
  CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY,job TEXT REFERENCES jobs(id),status TEXT,note TEXT,ts INTEGER);
  CREATE INDEX IF NOT EXISTS cursors ON events(job,seq);
  CREATE TABLE IF NOT EXISTS submissions(id TEXT PRIMARY KEY,job TEXT UNIQUE REFERENCES jobs(id),teacher TEXT REFERENCES users(id),report TEXT,ts INTEGER,opened INTEGER DEFAULT 0,state TEXT DEFAULT '待复核',feedback TEXT DEFAULT '');
  CREATE TABLE IF NOT EXISTS questions(id TEXT PRIMARY KEY REFERENCES jobs(id),submission TEXT REFERENCES submissions(id),question TEXT);
  CREATE TABLE IF NOT EXISTS profiles(id TEXT PRIMARY KEY,course TEXT REFERENCES courses(id),kind TEXT,name TEXT,payload TEXT,ts INTEGER);
  CREATE TABLE IF NOT EXISTS skill_files(profile TEXT REFERENCES profiles(id) ON DELETE CASCADE,path TEXT,content BLOB NOT NULL,mode INTEGER NOT NULL,PRIMARY KEY(profile,path));
  CREATE TABLE IF NOT EXISTS runtime_files(version TEXT,path TEXT,content BLOB,PRIMARY KEY(version,path));
  CREATE TABLE IF NOT EXISTS enabled_tools(profile TEXT PRIMARY KEY REFERENCES profiles(id) ON DELETE CASCADE,version TEXT);
  CREATE TABLE IF NOT EXISTS job_packages(job TEXT REFERENCES jobs(id) ON DELETE CASCADE,seq INTEGER,profile TEXT,name TEXT,version TEXT,enabled INTEGER,PRIMARY KEY(job,seq));
  CREATE TABLE IF NOT EXISTS artifacts(job TEXT REFERENCES jobs(id) ON DELETE CASCADE,name TEXT,data BLOB,digest TEXT,PRIMARY KEY(job,name));
  CREATE TABLE IF NOT EXISTS shared_profiles(id TEXT PRIMARY KEY REFERENCES profiles(id) ON DELETE CASCADE);
  CREATE TABLE IF NOT EXISTS removed_sessions(id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE);
  CREATE TABLE IF NOT EXISTS agents(job TEXT PRIMARY KEY REFERENCES jobs(id),plan TEXT,checkpoint TEXT);
  CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY REFERENCES jobs(id),run TEXT REFERENCES jobs(id),question TEXT);
  CREATE INDEX IF NOT EXISTS dialog ON chats(run);
  CREATE TABLE IF NOT EXISTS disabled(user TEXT PRIMARY KEY REFERENCES users(id));
  CREATE TABLE IF NOT EXISTS member_info(user TEXT PRIMARY KEY REFERENCES users(id),created INTEGER,last_login INTEGER);
  CREATE TABLE IF NOT EXISTS resets(digest TEXT PRIMARY KEY, user TEXT UNIQUE REFERENCES users(id),expires INTEGER,issuer TEXT REFERENCES users(id));
  CREATE TABLE IF NOT EXISTS actions(actor TEXT,subject TEXT,action TEXT,ts INTEGER);
  CREATE TABLE IF NOT EXISTS access_files(submission TEXT PRIMARY KEY REFERENCES submissions(id) ON DELETE CASCADE,pdf INTEGER,data INTEGER);
  CREATE TABLE IF NOT EXISTS annotations(id TEXT PRIMARY KEY,job TEXT REFERENCES jobs(id),author TEXT REFERENCES users(id),submission TEXT REFERENCES submissions(id) ON DELETE CASCADE,alias TEXT,page INTEGER,rects TEXT,content TEXT,ts INTEGER);
  CREATE TABLE IF NOT EXISTS traces(id INTEGER PRIMARY KEY,job TEXT REFERENCES jobs(id),ts INTEGER,stage TEXT,payload TEXT);
  CREATE INDEX IF NOT EXISTS job_traces ON traces(job);
  CREATE TABLE IF NOT EXISTS signals(name TEXT PRIMARY KEY,ts INTEGER);
  """)
        if not (DATA / "seal.key").exists():
            if one(c, "SELECT 1 FROM courses"):
                raise SystemExit("Restore var/seal.key before starting.")
            with (DATA / "seal.key").open("xb") as f:
                f.write(Fernet.generate_key())
        if one(c, "SELECT 1 FROM courses"):
            migrate(c)
            return
        config = dict(
            protocol="chat",
            url="http://127.0.0.1:8000/v1",
            auth="bearer",
            model=os.getenv("FAC_INITIAL_MODEL", "local-model"),
            stream=True,
            no_thinking=True,
            token_field="max_tokens",
            limit=8192,
            context=32768,
            key="",
            prompt="请区分可复算差异、待核线索和材料不足。给出核对步骤，不推断作者动机。",
            format="逐条列明证据位置、影响和建议补充的材料。",
            rng=True,
            images=True,
            deep=False,
        )
        course = uid()
        c.execute(
            "INSERT INTO courses VALUES(?,?,?,?,?,?)",
            (course, "论文与实验核查", 1, dump(config), 1, secrets.token_urlsafe(14)),
        )
        c.execute("INSERT INTO plans VALUES(?,?,?,?)", (course, 1, dump(config), now()))
        with (DATA / "initial.txt").open("x") as f:
            for role in ("teacher", "student"):
                pw = secrets.token_urlsafe(18)
                adduser(c, role, pw, "admin" if role == "teacher" else "user", course)
                print(role, pw, file=f)
        migrate(c)
        (DATA / "initial.txt").chmod(0o600)
        (DATA / "seal.key").chmod(0o600)


if __name__ == "__main__":
    os.umask(0o077)
    init()
