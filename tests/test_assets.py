"""Verify the public entry point and its linked assets as served by FastAPI."""

import re

from fastapi.testclient import TestClient

from app.main import app


def test_workbench_assets():
    with TestClient(app) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert 'id="app"' in page.text
        paths = set(re.findall(r'(?:href|src)="(/assets/[^"]+)"', page.text))
        assert {"/assets/app.js", "/assets/vue.js", "/assets/style.css"} <= paths
        for path in paths:
            asset = client.get(path)
            assert asset.status_code == 200
            assert asset.content.strip()
            assert b"<!doctype" not in asset.content.lower()
            if path.endswith(".css"):
                assert asset.headers["content-type"].startswith("text/css")
                if path.endswith("/reader.css"):
                    assert ".pdf-page" in asset.text and ".textLayer" in asset.text
                    continue
                assert ".layout" in asset.text and "[v-cloak]" in asset.text
            if path.endswith(".js"):
                assert "javascript" in asset.headers["content-type"]


def test_inline_vue_expressions():
    """A formatter must not insert a literal line break inside a JS string."""
    with TestClient(app) as client:
        page = client.get("/").text
    expressions = re.findall(r"{{(.*?)}}", page, re.S)
    assert expressions
    assert not [e for e in expressions if "\n" in e]
    assert 'id="report"' in page
    assert "交给老师" not in page


def test_history_routes_and_api_separation():
    with TestClient(app) as client:
        for path in ("/settings/models", "/sessions", "/sessions/a/runs/b/report",
                     "/sessions/a/runs/b/files", "/inbox/x"):
            assert client.get(path).text == client.get("/").text
        assert client.get("/v1/missing").status_code == 404
