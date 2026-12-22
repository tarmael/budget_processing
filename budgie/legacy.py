"""Brings a Budgie 1.x database into a new account. The old file is only read."""

import sqlite3
from pathlib import Path

from rapidfuzz import fuzz

from . import budgets

ACCOUNT = "Imported history"


def available(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size == 0:
        return False
    try:
        old = _open(path)
        try:
            return old.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] > 0
        finally:
            old.close()
    except sqlite3.DatabaseError:
        return False


def _open(path: Path) -> sqlite3.Connection:
    old = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    old.row_factory = sqlite3.Row
    return old


def _cents(value) -> int:
    return round(float(value or 0) * 100)


def migrate(conn, user_id: int, path: Path) -> int:
    old = _open(path)
    try:
        return _copy(conn, user_id, old)
    finally:
        old.close()


def _copy(conn, user_id: int, old) -> int:
    categories = {
        r["name"].lower(): r["id"]
        for r in conn.execute("SELECT id, name FROM categories WHERE user_id = ?", (user_id,))
    }

    def category(name: str) -> int:
        name = name.strip()
        if name.lower() not in categories:
            categories[name.lower()] = conn.execute(
                "INSERT INTO categories (user_id, name) VALUES (?, ?)", (user_id, name)
            ).lastrowid
        return categories[name.lower()]

    rules = {}
    for c in old.execute("SELECT id, name FROM categories ORDER BY id"):
        cid = category(c["name"])
        for p in old.execute(
            "SELECT pattern, title FROM patterns WHERE category_id = ? ORDER BY id", (c["id"],)
        ):
            rid = conn.execute(
                "INSERT INTO rules (user_id, category_id, pattern, title) VALUES (?, ?, ?, ?)",
                (user_id, cid, p["pattern"], p["title"]),
            ).lastrowid
            rules.setdefault((cid, p["pattern"]), rid)

    account_id = conn.execute(
        "INSERT INTO accounts (user_id, name) VALUES (?, ?)", (user_id, ACCOUNT)
    ).lastrowid
    paired: dict[tuple, list[int]] = {}
    count = 0
    for t in old.execute("SELECT * FROM transactions ORDER BY date, id"):
        amount = _cents(t["credit"]) - abs(_cents(t["debit"]))
        # 1.x stored a missing balance as 0, and put unmatched descriptions in `category`.
        matched = t["category"] and t["title"] != "UNMATCHED"
        manual = bool(t["is_manual"] and t["manual_category"])
        auto_id = category(t["category"]) if matched else None
        rule_id = rules.get((auto_id, t["pattern"])) if matched else None
        score = (
            fuzz.partial_ratio(t["pattern"].strip().lower(), t["description"].strip().lower())
            if rule_id
            else None
        )
        auto_title = t["title"] if matched else None
        new_id = conn.execute(
            "INSERT INTO transactions (user_id, account_id, date, description, amount, balance, "
            "category_id, title, rule_id, rule_score, is_manual) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                user_id, account_id, t["date"], t["description"] or "(no description)", amount,
                _cents(t["balance"]) or None,
                category(t["manual_category"]) if manual else auto_id,
                (t["manual_title"] or auto_title) if manual else auto_title,
                rule_id, score, int(manual),
            ),
        ).lastrowid  # fmt: skip
        count += 1
        if t["is_paired"]:
            paired.setdefault((t["date"], abs(amount), amount > 0), []).append(new_id)

    for (when, amount, is_credit), ids in paired.items():
        partners = paired.get((when, amount, not is_credit), [])
        for i, tx_id in enumerate(ids):
            partner = partners[i] if i < len(partners) else tx_id
            conn.execute(
                "UPDATE transactions SET pair_id = ? WHERE id = ?", (min(tx_id, partner), tx_id)
            )

    versions: dict[str, dict] = {}
    for b in old.execute("SELECT * FROM budget_plans"):
        amount = _cents(b["planned_amount"])
        key = (category(b["category"]), b["type"])
        versions.setdefault(b["effective_from"], {})[key] = max(amount, 0)
    for month, items in versions.items():
        budgets.write(conn, user_id, month, items)
    for a in old.execute("SELECT date, balance FROM balance_anchors"):
        budgets.set_anchor(conn, user_id, a["date"], _cents(a["balance"]))
    return count
