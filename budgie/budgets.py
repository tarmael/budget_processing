"""Budgets are versioned: each version applies from its month until the next one starts."""

import re

from . import db
from .errors import Invalid, NotFound


def check_month(month: str) -> str:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month or ""):
        raise Invalid("Months are written YYYY-MM.")
    return month


def shift(month: str, by: int) -> str:
    n = int(month[:4]) * 12 + int(month[5:7]) - 1 + by
    return f"{n // 12:04d}-{n % 12 + 1:02d}"


def _active(conn, user_id: int, month: str):
    return conn.execute(
        "SELECT id, effective_from FROM budget_versions WHERE user_id = ? AND effective_from <= ? "
        "ORDER BY effective_from DESC LIMIT 1",
        (user_id, month),
    ).fetchone()


def _items(conn, version_id: int | None) -> dict[tuple[int, str], int]:
    return {
        (r["category_id"], r["kind"]): r["amount"]
        for r in conn.execute("SELECT * FROM budget_items WHERE version_id = ?", (version_id,))
    }


def for_month(conn, user_id: int, month: str) -> tuple[str | None, dict[tuple[int, str], int]]:
    version = _active(conn, user_id, check_month(month))
    if not version:
        return None, {}
    return version["effective_from"], _items(conn, version["id"])


def write(conn, user_id: int, month: str, items: dict[tuple[int, str], int]) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO budget_versions (user_id, effective_from) VALUES (?, ?)",
        (user_id, month),
    )
    version_id = conn.execute(
        "SELECT id FROM budget_versions WHERE user_id = ? AND effective_from = ?", (user_id, month)
    ).fetchone()[0]
    conn.execute("DELETE FROM budget_items WHERE version_id = ?", (version_id,))
    conn.executemany(
        "INSERT INTO budget_items VALUES (?, ?, ?, ?)",
        [(version_id, c, kind, amount) for (c, kind), amount in items.items() if amount],
    )


def save(conn, user_id: int, month: str, changes: list[dict], only_this_month=False) -> None:
    """Change some amounts from `month` on. Categories not mentioned keep their amount.

    An amount of 0 removes that budget. With `only_this_month`, the next month goes back to
    what it was.
    """
    check_month(month)
    _, before = for_month(conn, user_id, month)
    after = dict(before)
    own = {r["id"] for r in conn.execute("SELECT id FROM categories WHERE user_id = ?", (user_id,))}
    for c in changes:
        if c["category_id"] not in own:
            raise NotFound("No such category.")
        if c["kind"] not in ("income", "expense"):
            raise Invalid("Kind must be income or expense.")
        if not 0 <= c["amount"] <= 10**12:
            raise Invalid("Budget amounts cannot be negative.")
        after[c["category_id"], c["kind"]] = c["amount"]
    following = shift(month, 1)
    next_version = _active(conn, user_id, following)
    if only_this_month and not (next_version and next_version["effective_from"] == following):
        write(conn, user_id, following, before)
    write(conn, user_id, month, after)


def versions(conn, user_id: int) -> list[str]:
    return [
        r["effective_from"]
        for r in conn.execute(
            "SELECT effective_from FROM budget_versions WHERE user_id = ? ORDER BY effective_from",
            (user_id,),
        )
    ]


def delete_version(conn, user_id: int, month: str) -> None:
    if not conn.execute(
        "DELETE FROM budget_versions WHERE user_id = ? AND effective_from = ?", (user_id, month)
    ).rowcount:
        raise NotFound("No budget starts in that month.")


def set_anchor(conn, user_id: int, date: str, balance: int) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO balance_anchors VALUES (?, ?, ?)", (user_id, date, balance)
    )


def anchors(conn, user_id: int) -> list[dict]:
    return db.rows(
        conn.execute(
            "SELECT date, balance FROM balance_anchors WHERE user_id = ? ORDER BY date", (user_id,)
        )
    )
