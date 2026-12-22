import sqlite3

import pytest

H = "Date,Description,Debit,Credit\n"


def rule(api, pattern, category, title=""):
    return api.post(
        "/rules", {"pattern": pattern, "title": title, "category_id": api.category(category)}
    )


def test_rules_apply_to_old_and_new_transactions(api):
    api.upload(H + "01/01/2026,WOOLWORTHS 1234 BRISBANE,50.00,\n01/01/2026,SHELL 99,20.00,\n")
    assert api.get("/rules/preview", pattern="woolworths")["would_change"] == 1
    assert rule(api, "woolworths", "Groceries", "Woolworths")["updated"] == 1
    api.upload(H + "02/01/2026,WOOLWORTHS 77 CAIRNS,30.00,\n")
    assert api.count(category=api.category("Groceries")) == 2
    assert api.count(category="none") == 1


def test_manual_category_survives_rules_until_reset(api):
    api.upload(H + "01/01/2026,CHEMIST WAREHOUSE,50.00,\n")
    tx = api.get("/transactions")["items"][0]["id"]
    api.post("/transactions/categorise", {"ids": [tx], "category_id": api.category("Gifts")})
    rule(api, "chemist", "Health")
    assert api.get("/transactions")["items"][0]["category"] == "Gifts"
    api.post("/transactions/reset", {"ids": [tx]})
    assert api.get("/transactions")["items"][0]["category"] == "Health"


def test_editing_and_deleting_rules_and_categories(api):
    api.upload(H + "01/01/2026,CHEMIST WAREHOUSE,50.00,\n01/01/2026,NETFLIX.COM,20.00,\n")
    r = rule(api, "chemist", "Health")["id"]
    cat = api.category("Health")
    api.call("PUT", f"/rules/{r}", json={"pattern": "netflix", "title": "N", "category_id": cat})
    assert [t["title"] for t in api.get("/transactions", category=cat)["items"]] == ["N"]
    api.call("DELETE", f"/rules/{r}")
    assert api.count(category="none") == 2
    rule(api, "chemist", "Health")
    api.call("DELETE", f"/categories/{cat}")
    assert api.count(category="none") == 2 and api.get("/rules") == []


def test_transfers_between_accounts_are_left_out_of_totals(api):
    rule(api, "internal transfer", "Transfers")
    api.upload(H + "01/01/2026,INTERNAL TRANSFER,500.00,\n01/01/2026,FOOD,10.00,\n",
               options=[{"account_name": "A"}])  # fmt: skip
    assert api.get("/transactions")["expenses"] == 51000
    api.upload(H + "03/01/2026,INTERNAL TRANSFER,,500.00\n", options=[{"account_name": "B"}])
    totals = api.get("/transactions")
    assert (totals["expenses"], totals["income"]) == (1000, 0)
    credit = api.get("/transactions", kind="income")["items"][0]["id"]
    api.post("/transactions/delete", {"ids": [credit]})
    assert api.get("/transactions")["expenses"] == 51000


def test_budget_applies_onwards_or_for_one_month(api):
    api.upload(H + "01/01/2026,FOOD SHOP,10.00,\n")
    food = api.category("Food")

    def save(month, dollars, once=False):
        change = {"category_id": food, "kind": "expense", "amount": dollars * 100}
        body = {"changes": [change], "only_this_month": once}
        api.call("PATCH", f"/budgets/{month}", json=body)

    def read(month):
        rows = api.get(f"/budgets/{month}")["categories"]
        return next((r["budget"] for r in rows if r["category_id"] == food), None)

    save("2026-01", 100)
    save("2026-03", 150, once=True)
    assert [read(f"2026-0{m}") for m in (1, 2, 3, 4)] == [10000, 10000, 15000, 10000]
    save("2026-04", 0)
    assert read("2026-05") is None and read("2025-12") is None


def test_recurring_finds_cadence_and_price_rises(api):
    rows = [f"15/{m:02d}/2025,STREAMCO {m}77,{'15.00' if m < 9 else '18.00'},\n" for m in
            range(1, 10)]  # fmt: skip
    rows += ["03/02/2025,HARDWARE,12.00,\n", "28/02/2025,HARDWARE,90.00,\n"]
    api.upload(H + "".join(rows))
    found = api.get("/recurring")
    assert [(r["merchant"], r["cadence"], r["change"]) for r in found] == [
        ("STREAMCO", "monthly", 300)
    ]


def test_overview_balance_and_trends(api):
    assert api.get("/overview") == {"empty": True}
    api.upload(H + "05/12/2025,PAY,,100.00\n05/01/2026,FOOD,30.00,\n")
    api.call("PUT", "/balance-anchors/2025-12-01", json={"balance": 50000})
    o = api.get("/overview")
    assert o["month"] == "2026-01" and o["totals"]["balance"] == 57000
    assert o["budget"]["progress"] == {"days": 31, "days_covered": 5, "complete": False}
    t = api.get("/trends", first="2025-12", last="2026-01")
    assert [c["values"] for c in t["categories"]] == [[0, 3000], [10000, 0]]
    api.call("GET", "/trends", 400, params={"first": "2026-13", "last": "2026-01"})


def test_uncategorised_are_grouped_by_the_merchant_alone(api):
    api.upload(H + "01/01/2026,Card Purchase PAYW SQ *CORNER CAFE 123,7.00,\n"
               "02/01/2026,Card Purchase VISA SQ *CORNER CAFE 456,8.00,\n"
               "03/01/2026,ePayment From:ACME PTY REF: 99,,9.00\n")  # fmt: skip
    groups = {g["name"]: g["count"] for g in api.get("/uncategorised")}
    assert groups == {"CORNER CAFE": 2, "ACME PTY": 1}


def test_search_filters(api):
    api.upload(H + "01/01/2026,100% JUICE_BAR,7.00,\n02/01/2026,PAY,,900.00\n")
    assert api.count(q="juice") == 1 and api.count(q="100%") == 1
    assert api.count(q="1%J") == 0 and api.count(q="' OR 1=1 --") == 0
    assert api.count(min_amount=800, kind="income") == 1
    assert api.count(date_from="2026-01-02") == 1
    api.call("GET", "/transactions", 400, params={"date_from": "yesterday"})


def make_legacy(path):
    c = sqlite3.connect(path)
    c.executescript("""
      CREATE TABLE transactions (id INTEGER PRIMARY KEY, fingerprint, date, description,
        debit REAL, credit REAL, balance REAL, category, title, pattern, manual_category,
        manual_title, is_paired INT DEFAULT 0, is_manual INT DEFAULT 0, source_file, upload_date);
      CREATE TABLE categories (id INTEGER PRIMARY KEY, name);
      CREATE TABLE patterns (id INTEGER PRIMARY KEY, category_id, pattern, title);
      CREATE TABLE balance_anchors (date, balance REAL);
      CREATE TABLE budget_plans (id INTEGER PRIMARY KEY, effective_from, category, type,
        planned_amount REAL);
      INSERT INTO categories VALUES (1,'Food'),(2,'Transfers'),(3,'Gifts');
      INSERT INTO patterns VALUES (1,1,'GROCER','The Grocer');
      INSERT INTO transactions (date,description,debit,credit,balance,category,title,pattern,
        manual_category,manual_title,is_paired,is_manual) VALUES
        ('2026-01-20','GROCER',80.25,0,2910.75,'Food','The Grocer','GROCER',NULL,NULL,0,0),
        ('2026-01-21','ODD THING',5,0,2905.75,'ODD THING','UNMATCHED','',NULL,NULL,0,0),
        ('2026-01-22','TOY',9.99,0,0,'TOY','UNMATCHED','','Gifts','Toy',0,1),
        ('2026-01-23','XFER',50,0,1,'Transfers','T','',NULL,NULL,1,0),
        ('2026-01-23','XFER',0,50,2,'Transfers','T','',NULL,NULL,1,0);
      INSERT INTO balance_anchors VALUES ('2026-01-01',3000);
      INSERT INTO budget_plans VALUES (1,'2026-01','Food','expense',400);
    """)
    c.commit()
    c.close()


@pytest.fixture
def legacy_api(settings, client):
    from conftest import PASSWORD, Api

    make_legacy(settings.legacy_db)
    a = Api(client)
    assert a.get("/session")["has_legacy_data"]
    assert a.post("/register", {"username": "sam", "password": PASSWORD}) == {"migrated": 5}
    return a


def test_first_account_receives_the_old_database(legacy_api):
    api = legacy_api
    assert api.get("/transactions")["expenses"] == 8025 + 500 + 999
    assert {t["category"] for t in api.get("/transactions")["items"]} == {
        "Food", "Gifts", "Transfers", None,
    }  # fmt: skip
    food = [c for c in api.get("/budgets/2026-02")["categories"] if c["category"] == "Food"][0]
    assert food["budget"] == 40000
    # Importing a statement 1.x already had, into a newly named account, adds nothing.
    r = api.upload(
        "Date,Description,Debit,Credit,Balance\n20/01/2026,GROCER,80.25,,2910.75\n",
        options=[{"account_name": "Everyday"}],
    )
    assert r["added"] == 0
