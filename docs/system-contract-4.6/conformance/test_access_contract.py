"""Compare the actual SQL predicate against its role-independent specification."""
import ast
import itertools
import sqlite3
from pathlib import Path
import unittest

def predicate():
    source = (Path(__file__).resolve().parent / "snapshot" if (Path(__file__).resolve().parent / "snapshot").is_dir() else Path(__file__).resolve().parents[3] / "v4") / "db.py"
    fn = next(x for x in ast.parse(source.read_text(encoding="utf-8")).body
              if isinstance(x, ast.FunctionDef) and x.name == "room_access")
    scope = {}
    exec(compile(ast.Module(body=[fn],type_ignores=[]),str(source),"exec"),scope)
    return scope["room_access"]


class Reads(unittest.TestCase):
    def test_predicate(self):
        access = predicate()
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.executescript("""
          CREATE TABLE members(id integer,lvl integer);
          CREATE TABLE rooms(id integer,owner integer,removed integer);
          CREATE TABLE room_domains(room integer,domain_id text);
          CREATE TABLE room_readers(room integer,person integer);
          CREATE TABLE domains(id text,active integer);
          CREATE TABLE group_members(gid text,person integer,active integer);
        """)
        n=0
        for role, own, shared, edit, removed, domain, active, member, owner_active, root_owner in itertools.product(
                range(3), *([range(2)]*4), [None,"personal","group"], *([range(2)]*4)):
            actor=1 if own else 2
            author_role=role if own else (0 if root_owner else 1)
            conn.execute("insert into members values (1,?)",(author_role,))
            conn.execute("insert into rooms values (5,1,?)",(removed,))
            conn.execute("insert into room_domains values (5,?)",(domain,))
            if shared:conn.execute("insert into room_readers values (5,?)",(actor,))
            conn.execute("insert into domains values ('group',?)",(active,))
            conn.executemany("insert into group_members values ('group',?,?)",[(1,owner_active),(2,member)])
            sql,args=access({"id":actor,"lvl":role},edit)
            actual=bool(conn.execute("select 1 "+sql.replace("%s","?"),args).fetchone())
            qualified = domain != "group" or (
                active and (author_role==0 or owner_active) and (role==0 or (owner_active if own else member))
            )
            expected = bool(not removed and qualified and (own or (shared and not edit)))
            self.assertEqual(actual,expected,(role,own,shared,edit,removed,domain,active,member,owner_active,root_owner))
            conn.rollback()
            n+=1
        self.assertEqual(n,2304)

if __name__=="__main__":
    unittest.main()
