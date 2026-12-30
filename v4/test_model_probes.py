"""Run with a disposable MySQL database. Mock providers listen only on loopback."""
import json
import socket
import ssl
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient

import api
import resources
import runner
from db import init, uid, tx, run, now, sha, rows


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        name = data["model"]
        self.server.received.append(name)
        assert self.headers["Host"].endswith(":" + str(self.server.server_port))
        assert self.headers.get("Authorization") == "Bearer sample" or self.headers.get("x-api-key") == "sample"
        status = {"redirect": 307, "bad-key": 401, "limit": 429, "missing": 404}.get(name, 200)
        body = dict(id="demo", model=name, usage={"prompt_tokens": 3, "completion_tokens": 1})
        if self.path.endswith("/messages"):
            body.update(content=[dict(type="text", text="OK")])
        elif self.path.endswith("/responses"):
            body.update(output=[dict(type="message", content=[dict(type="output_text", text="OK")])])
        elif self.path.endswith("/chat/completions"):
            body.update(choices=[dict(message=dict(content="OK"))])
        else:
            status = 404
        if name == "slow":
            time.sleep(0.35)
        if name == "malformed":
            body = {"id": "demo"}
        self.send_response(status)
        if status == 307:
            self.send_header("Location", "/other")
        self.end_headers()
        self.wfile.write(b"<html>unexpected</html>" if name == "html" else json.dumps(body).encode())


def exercise():
    init()
    with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server:
        server.received = []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        client = TestClient(api.app, base_url="https://app.invalid")
        member, cookie = uid(), uid()
        with tx() as c:
            run(c, "insert into members(id,name,display,pw,lvl,prefs,ts) values(%s,%s,'test','!',2,'{}',%s)", member, member, now())
            run(c, "insert into logins values(%s,%s,%s)", sha(cookie), member, now()+120000)
        client.cookies.set("fac4", cookie)
        def save(name, protocol="responses", path=""):
            payload = dict(name=name, kind="model", key="sample", data=dict(
                url="http://127.0.0.1:"+str(server.server_port)+path,
                protocol=protocol, model=name, auto=True))
            res = client.post("/api/assets", json=payload)
            assert res.status_code == 200, res.status_code
            return res.json()["id"]
        def probe(identifier):
            return client.post("/api/test/"+identifier, json={})
        try:
            group=[save("slow"), save("chat-fast","chat","/v1"), save("messages-fast","messages","/v1/messages")]
            with ThreadPoolExecutor(3) as pool:
                probes=list(pool.map(probe,group))
            assert [p.json().get("actual") for p in probes]==["slow","chat-fast","messages-fast"]
            assert all(p.json()["tokens"]==4 for p in probes)
            print("PASS private address and custom port, three protocols and parallel response attribution")
            for name,word in (("bad-key","401"),("redirect","重定向"),("limit","429"),("missing","404"),("html","JSON"),("malformed","格式")):
                res=probe(save(name,"chat"))
                assert res.status_code==422 and word in res.json()["detail"] and "sample" not in res.text, (name,res.status_code)
            assert len(server.received)==9
            print("PASS auth, rate limits, paths, redirect refusal, HTML and malformed responses")
            with tx() as c:
                calls=rows(c,"select details,state from calls where owner=%s",member)
                assert len(calls)==9
                assert all(json.loads(r["details"])["connection"] for r in calls)
                assert sum("error" in json.loads(r["details"]) for r in calls)==6
            for err,fragment in ((socket.gaierror(),"域名"),(ssl.SSLError(),"TLS"),(ConnectionRefusedError(),"拒绝"),(httpx.ConnectTimeout("timeout"),"超时")):
                with patch("provider5.request",side_effect=err):
                    res=probe(group[0])
                    assert res.status_code==422 and fragment in res.json()["detail"]
            assert resources.destination(dict(url="https://model.example:9443/prefix/v2",protocol="chat",_pin="obsolete"))=="https://model.example:9443/prefix/v2/chat/completions"
            print("PASS safe diagnosis and old connection metadata")
        finally:
            server.shutdown()
            with tx() as c:
                for table in ("calls","logins","model_connections","assets"):
                    run(c,"delete from "+table+" where owner=%s",member)
                run(c,"delete from members where id=%s",member)


if __name__=="__main__":
    exercise()
