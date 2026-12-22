import pytest

HEADER = "Date,Description,Debit,Credit,Balance\n"
JAN = HEADER + (
    "01/01/2026,COFFEE CART,4.50,,995.50\n"
    "01/01/2026,COFFEE CART,4.50,,991.00\n"
    "02/01/2026,SALARY ACME,,2000.00,2991.00\n"
    "20/01/2026,GROCER,80.25,,2910.75\n"
)


def result(r, i=0):
    f = r["files"][i]
    return f["new"], f["duplicates"], f["possible_duplicates"]


def test_same_file_twice_adds_nothing(api):
    assert api.upload(JAN)["added"] == 4
    again = api.upload(JAN)
    assert again["added"] == 0 and again["files"][0]["imported_before"]
    assert api.count() == 4
    assert len(api.get("/imports")["imports"]) == 1


@pytest.mark.parametrize(
    "variant",
    [
        # other date format
        HEADER + "2026-01-01,COFFEE CART,4.50,,995.50\n2026-01-01,COFFEE CART,4.50,,991.00\n"
        "2026-01-02,SALARY ACME,,2000.00,2991.00\n2026-01-20,GROCER,80.25,,2910.75\n",
        # no balances, other number format and spacing
        "Date,Narrative,Debit Amount,Credit Amount\n01 Jan 2026,Coffee  Cart,$4.5,\n"
        '01 Jan 2026,COFFEE CART,-4.50,\n02 Jan 2026,SALARY ACME,,"2,000.00"\n'
        "20 Jan 2026,GROCER ,80.25,\n",
        # single signed amount, newest first
        "Date,Description,Amount,Balance\n20/01/2026,GROCER,-80.25,2910.75\n"
        "02/01/2026,SALARY ACME,+2000.00,2991.00\n01/01/2026,COFFEE CART,-4.50,991.00\n"
        "01/01/2026,COFFEE CART,-4.50,995.50\n",
        # no header, as CBA exports
        '01/01/2026,"-4.50",COFFEE CART,+995.50\n01/01/2026,"-4.50",COFFEE CART,+991.00\n'
        "02/01/2026,+2000.00,SALARY ACME,+2991.00\n20/01/2026,-80.25,GROCER,+2910.75\n",
    ],
)
def test_same_statement_in_another_layout_adds_nothing(api, variant):
    api.upload(JAN)
    assert result(api.upload(variant)) == (0, 4, 0)
    assert api.count() == 4


def test_overlapping_statement_adds_only_the_new_rows(api):
    api.upload(JAN)
    later = HEADER + "20/01/2026,GROCER,80.25,,2910.75\n25/01/2026,FUEL,60.00,,2850.75\n"
    assert result(api.upload(later)) == (1, 1, 0)


def test_identical_purchases_on_one_day_are_compared_by_count(api):
    row = "01/01/2026,BUS FARE,3.00,\n"
    head = "Date,Description,Debit,Credit\n"
    api.upload(head + row)
    assert result(api.upload(head + row * 3)) == (2, 1, 0)
    assert api.count() == 3


def test_a_file_that_repeats_itself(api):
    # Seen in a real export: two months of rows listed twice, balances included.
    body = JAN.removeprefix(HEADER)
    assert result(api.upload(HEADER + body + body)) == (4, 4, 0)
    # Bought, refunded, bought again leaves the same balance twice: ask instead.
    again = HEADER + (
        "05/02/2026,SHOES,50.00,,950.00\n05/02/2026,SHOES,,50.00,1000.00\n"
        "05/02/2026,SHOES,50.00,,950.00\n"
    )
    assert result(api.upload(again)) == (2, 0, 1)


def test_overlapping_files_in_one_upload(api):
    r = api.upload(("a.csv", JAN), ("b.csv", JAN + "25/01/2026,FUEL,60.00,,2850.75\n"))
    assert result(r, 0) == (4, 0, 0) and result(r, 1) == (1, 4, 0)


def test_different_balance_is_left_for_the_user_to_decide(api):
    api.upload(JAN)
    odd = HEADER + "20/01/2026,GROCER,80.25,,1.00\n"
    seen = api.upload(odd, dry_run=True)["files"][0]
    assert seen["possible_duplicates"] == 1 and seen["will_add"] == 0
    assert api.upload(odd)["added"] == 0
    assert api.upload(odd, options=[{"include": [seen["possible_rows"][0]["line"]]}])["added"] == 1


def test_same_file_into_another_account_does_not_double(api):
    api.upload(JAN, options=[{"account_name": "Everyday"}])
    assert result(api.upload(JAN, options=[{"account_name": "Savings"}])) == (0, 4, 0)


def test_same_rows_without_balance_in_another_account_are_flagged(api):
    data = "Date,Description,Amount\n01/01/2026,GYM,-20.00\n"
    api.upload(data, options=[{"account_name": "Card A"}])
    assert result(api.upload(data, options=[{"account_name": "Card B"}])) == (0, 0, 1)


def test_same_payment_from_two_accounts_is_two_transactions(api):
    # Seen in real statements: both accounts paid the same bill on the same day.
    for account, balance in (("Bills", "1856.01"), ("Joint", "924.71")):
        data = HEADER + f"10/06/2026,TRANSFER TO J DOE,100.00,,{balance}\n"
        assert result(api.upload(data, options=[{"account_name": account}])) == (1, 0, 0)
        assert result(api.upload(data, options=[{"account_name": account}])) == (0, 1, 0)


def test_deleted_transactions_stay_deleted_after_importing_again(api):
    api.upload(JAN)
    grocer = api.get("/transactions", q="grocer")["items"][0]["id"]
    api.post("/transactions/delete", {"ids": [grocer]})
    assert api.upload(JAN)["added"] == 0 and api.count() == 3
    api.post("/transactions/restore", {"ids": [grocer]})
    assert api.count() == 4


def test_account_is_guessed_from_the_file_name(api):
    api.upload(("bills_03Sep2026.csv", JAN), options=[{"account_name": "Bills"}])
    other = HEADER + "09/01/2026,OTHER,1.00,,5.00\n"
    api.upload(("shopping_03Sep2026.csv", other), options=[{"account_name": "Shopping"}])
    f = api.upload(("Bills_01Oct2026 (1).csv", JAN), dry_run=True)["files"][0]
    assert f["account_name"] == "Bills" and f["duplicates"] == 4


def test_dry_run_changes_nothing(api):
    r = api.upload(JAN, dry_run=True, options=[{"account_name": "New one"}])
    assert result(r) == (4, 0, 0)
    assert api.count() == 0 and api.get("/imports")["accounts"] == []


def test_undo_removes_the_import_and_allows_it_again(api):
    api.upload(JAN)
    import_id = api.get("/imports")["imports"][0]["id"]
    assert api.call("DELETE", f"/imports/{import_id}") == {"removed": 4}
    assert api.count() == 0
    assert api.upload(JAN)["added"] == 4


def test_unreadable_rows_are_reported_and_the_rest_imported(api):
    f = api.upload(HEADER + "nonsense,X,1.00,,\n03/01/2026,Y,,,\n04/01/2026,Z,1.00,,\n")
    assert f["added"] == 1
    assert [e["line"] for e in f["files"][0]["errors"]] == [2, 3]


def test_unknown_columns_ask_for_a_layout_and_remember_it(api):
    odd = "Wann,Was,Wieviel\n03/01/2026,Brot,-3.00\n"
    seen = api.upload(odd, dry_run=True)["files"][0]
    assert seen["missing"] == ["date", "description", "amount"]
    api.upload(odd, expect=400)
    layout = {"has_header": True, "date": 0, "description": 1, "amount": 2}
    assert api.upload(odd, options=[{"layout": layout}])["added"] == 1
    assert api.upload(odd.replace("Brot", "Milch"))["added"] == 1


def test_us_dates_are_recognised_when_unambiguous(api):
    api.upload("Date,Description,Amount\n01/02/2026,A,-1.00\n01/25/2026,B,-1.00\n")
    assert [t["date"] for t in api.get("/transactions")["items"]] == ["2026-01-25", "2026-01-02"]


def test_preamble_lines_and_semicolons(api):
    data = "Konto;123\n\nDate;Description;Amount\n03/01/2026;Bakery;-3,50\n"
    api.upload(data)
    assert api.get("/transactions")["items"][0]["amount"] == -350


def test_a_failed_import_adds_nothing(api):
    api.upload(("good.csv", JAN), ("bad.csv", "Wann,Was\n03/01/2026,x\n"), expect=400)
    assert api.count() == 0


def test_not_a_csv(api):
    api.upload(b"\x89PNG\0\0", expect=400)
    api.upload("", expect=400)


def test_export_can_be_imported_again_without_doubling(api):
    api.upload(JAN + "21/01/2026,=HYPERLINK(evil),1.00,,2909.75\n")
    text = api.get("/transactions/export.csv").text
    assert "'=HYPERLINK" in text and "\n=" not in text and ",=" not in text
    f = api.upload(text)["files"][0]
    assert f["duplicates"] >= 4
