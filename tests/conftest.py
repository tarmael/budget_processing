import json

import pytest
from fastapi.testclient import TestClient

from budgie.app import create_app
from budgie.config import Settings

PASSWORD = "correct horse battery"


class Api:
    """A signed-in browser, or a script with a token."""

    def __init__(self, client, headers=None):
        self.client, self.headers = client, headers or {"X-Budgie": "1"}

    def call(self, method, path, expect=None, **kw):
        r = self.client.request(method, "/api" + path, headers=self.headers, **kw)
        if expect:
            assert r.status_code == expect, r.text
        else:
            assert r.is_success, r.text
        return r.json() if r.content and "json" in r.headers["content-type"] else r

    def get(self, path, **params):
        return self.call("GET", path, params=params)

    def post(self, path, body=None, **kw):
        return self.call("POST", path, json=body, **kw)

    def upload(self, *files, options=None, dry_run=False, expect=None):
        named = [f if isinstance(f, tuple) else ("bank.csv", f) for f in files]
        return self.call(
            "POST", "/imports", expect,
            files=[("files", (n, d if isinstance(d, bytes) else d.encode())) for n, d in named],
            data={
                "options": json.dumps(options) if options else "",
                "dry_run": str(dry_run).lower(),
            },
        )  # fmt: skip

    def count(self, **params):
        return self.get("/transactions", **params)["count"]

    def category(self, name):
        found = [c["id"] for c in self.get("/categories") if c["name"] == name]
        return found[0] if found else self.post("/categories", {"name": name})["id"]


@pytest.fixture
def settings(tmp_path):
    return Settings(
        data_dir=tmp_path, legacy_db=tmp_path / "legacy.db", open_registration=False,
        secure_cookies=False, static_dir=tmp_path / "none",
    )  # fmt: skip


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


@pytest.fixture
def api(client):
    a = Api(client)
    a.post("/register", {"username": "sam", "password": PASSWORD})
    return a
