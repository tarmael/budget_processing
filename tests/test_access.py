import pytest
from conftest import PASSWORD, Api
from fastapi.testclient import TestClient

BANK = "Date,Description,Amount\n01/01/2026,SECRET SHOP,-5.00\n"


def token(api, can_write):
    t = api.post("/tokens", {"name": "script", "can_write": can_write})["token"]
    return {"Authorization": f"Bearer {t}"}


def anonymous(client, headers=None):
    return Api(TestClient(client.app), headers)


def test_every_data_endpoint_needs_a_sign_in(client):
    open_paths = {"/api/session", "/api/register", "/api/login", "/api/logout"}
    checked = 0
    for path, methods in client.get("/api/openapi.json").json()["paths"].items():
        if path in open_paths:
            continue
        for method in methods:
            url = path
            for name in ("month", "day", "tx_id", "rule_id", "category_id", "account_id",
                         "import_id", "token_id"):  # fmt: skip
                url = url.replace("{" + name + "}", "1")
            assert client.request(method, url).status_code == 401, (method, path)
            checked += 1
    assert checked > 25


def test_registration_closes_after_the_first_account(api, client):
    body = {"username": "eve", "password": PASSWORD}
    anonymous(client).call("POST", "/register", 403, json=body)


def test_users_cannot_reach_each_others_data(api, client):
    api.upload(BANK)
    api.category("Private")
    tx = api.get("/transactions")["items"][0]["id"]
    category = api.category("Private")
    import_id = api.get("/imports")["imports"][0]["id"]
    account = api.get("/imports")["accounts"][0]["id"]
    api.post("/users", {"username": "eve", "password": PASSWORD})

    eve = anonymous(client)
    eve.post("/login", {"username": "eve", "password": PASSWORD})
    assert eve.count() == 0 and eve.get("/overview") == {"empty": True}
    own = eve.category("Mine")
    for method, path, body in [
        ("POST", "/transactions/delete", {"ids": [tx]}),
        ("POST", "/transactions/categorise", {"ids": [tx], "category_id": own}),
        ("PUT", f"/transactions/{tx}/note", {"note": "x"}),
        ("DELETE", f"/imports/{import_id}", None),
        ("PATCH", f"/accounts/{account}", {"name": "x"}),
        ("DELETE", f"/categories/{category}", None),
        ("POST", "/rules", {"pattern": "secret", "category_id": category}),
        ("PATCH", "/budgets/2026-01", {"changes": [{"category_id": category, "amount": 1}]}),
    ]:
        eve.call(method, path, 404, json=body)
    eve.upload(BANK, options=[{"account_id": account}], expect=404)
    eve.call("GET", "/users", 403)
    assert api.count() == 1


def test_password_guessing_is_slowed(api, client):
    other = anonymous(client)
    for _ in range(5):
        other.call("POST", "/login", 401, json={"username": "sam", "password": "wrong"})
    other.call("POST", "/login", 429, json={"username": "SAM", "password": PASSWORD})


def test_cookie_requests_need_the_custom_header(api, client):
    assert client.post("/api/categories", json={"name": "x"}).status_code == 403


def test_logout_and_password_change_end_sessions(api, client):
    old = dict(client.cookies)
    api.post("/password", {"current": PASSWORD, "new": "another long one"})
    stale = TestClient(client.app, cookies=old)
    assert stale.get("/api/overview").status_code == 401
    assert api.get("/overview") == {"empty": True}
    api.post("/logout")
    api.call("GET", "/overview", 401)
    api.call("POST", "/login", 401, json={"username": "sam", "password": PASSWORD})


def test_token_scopes(api, client):
    reader = anonymous(client, token(api, False))
    writer = anonymous(client, token(api, True))
    assert reader.count() == 0
    reader.upload(BANK, expect=403)
    assert writer.upload(BANK)["added"] == 1
    # Even a writing token cannot create more tokens or users.
    writer.call("POST", "/tokens", 403, json={"name": "more"})
    writer.call("GET", "/users", 403)
    api.call("DELETE", f"/tokens/{api.get('/tokens')[0]['id']}")
    writer.call("GET", "/overview", 401)


def test_secrets_are_not_stored_in_the_clear(api, client, settings):
    secret = token(api, True)["Authorization"].split()[1]
    raw = b"".join(p.read_bytes() for p in settings.data_dir.glob("budgie.db*"))
    assert secret.encode() not in raw and PASSWORD.encode() not in raw


# --- MCP ----------------------------------------------------------------------------------


@pytest.fixture
def mcp(api, client):
    def call(headers, method, params=None, status=200):
        r = client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
            headers={**headers, "Accept": "application/json, text/event-stream",
                     "MCP-Protocol-Version": "2025-06-18"},
        )  # fmt: skip
        assert r.status_code == status, r.text
        return r.json().get("result") if status == 200 else r

    return call


def test_mcp_needs_a_token(mcp):
    mcp({}, "tools/list", status=401)
    mcp({"Authorization": "Bearer budgie_wrong"}, "tools/list", status=401)


def test_mcp_reads_and_writes_within_scope(api, mcp):
    api.upload(BANK)
    api.category("Food")
    reader, writer = token(api, False), token(api, True)

    def tool(headers, name, **args):
        return mcp(headers, "tools/call", {"name": name, "arguments": args})

    assert len(mcp(reader, "tools/list")["tools"]) == 13
    found = tool(reader, "search_transactions", text="secret")["structuredContent"]
    assert found["items"][0]["amount"] == -5.0
    args = {"month": "2026-01", "category": "food", "amount": 250.5}
    refused = tool(reader, "set_budget", **args)
    assert refused["isError"] and "read-only" in refused["content"][0]["text"]
    assert not tool(writer, "set_budget", **args).get("isError")
    rows = api.get("/budgets/2026-01")["categories"]
    assert [r["budget"] for r in rows if r["category"] == "Food"] == [25050]
    csv = BANK + "02/01/2026,NEW SHOP,-6.00\n"
    assert not tool(writer, "import_csv", csv_text=csv, account="X").get("isError")
    assert api.count() == 1  # a preview unless told otherwise
    tool(reader, "import_csv", csv_text=csv, account="X", dry_run=False)
    assert api.count() == 1
    unknown = tool(writer, "categorise_transactions", transaction_ids=[1], category="Nope")
    assert "Categories:" in unknown["content"][0]["text"]
