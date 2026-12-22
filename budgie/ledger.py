"""Finding, editing and exporting transactions."""

import csv
import io
from dataclasses import dataclass

from . import db
from .errors import Invalid, NotFound
from .rules import pair_transfers, recategorise

COLUMNS = """
    t.id, t.date, t.description, t.amount, t.balance, t.title, t.note, t.is_manual,
    t.category_id, c.name AS category, a.name AS account, t.account_id,
    t.pair_id IS NOT NULL AS is_paired, t.rule_id, r.pattern AS rule_pattern
"""
SOURCE = """
    FROM transactions t
    JOIN accounts a ON a.id = t.account_id
    LEFT JOIN categories c ON c.id = t.category_id
    LEFT JOIN rules r ON r.id = t.rule_id
"""
# What counts towards income and spending: not matched transfers, not excluded categories.
COUNTED = "t.deleted_at IS NULL AND t.pair_id IS NULL AND COALESCE(c.excluded, 0) = 0"
SORTS = {
    "date": "t.date",
    "amount": "ABS(t.amount)",
    "description": "COALESCE(t.title, t.description) COLLATE NOCASE",
    "category": "c.name COLLATE NOCASE",
}


@dataclass
class Filters:
    q: str = ""
    date_from: str | None = None
    date_to: str | None = None
    category: str | None = None  # an id, or "none" for uncategorised
    account_id: int | None = None
    import_id: int | None = None
    kind: str | None = None  # income | expense
    min_amount: int | None = None  # cents, ignoring sign
    max_amount: int | None = None
    counted_only: bool = False
    deleted: bool = False

    def where(self, user_id: int) -> tuple[str, list]:
        parts, params = ["t.user_id = ?"], [user_id]

        def add(sql, *values):
            parts.append(sql)
            params.extend(values)

        add("t.deleted_at IS NOT NULL" if self.deleted else "t.deleted_at IS NULL")
        for word in self.q.split()[:10]:
            like = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            add(
                "(t.description LIKE ? ESCAPE '\\' OR t.title LIKE ? ESCAPE '\\' "
                "OR t.note LIKE ? ESCAPE '\\' OR c.name LIKE ? ESCAPE '\\')",
                like, like, like, like,
            )  # fmt: skip
        if self.date_from:
            add("t.date >= ?", self.date_from)
        if self.date_to:
            add("t.date <= ?", self.date_to)
        if self.category == "none":
            add("t.category_id IS NULL")
        elif self.category:
            if not str(self.category).isdigit():
                raise Invalid("Category must be an id or 'none'.")
            add("t.category_id = ?", int(self.category))
        if self.account_id:
            add("t.account_id = ?", self.account_id)
        if self.import_id:
            add("t.import_id = ?", self.import_id)
        if self.kind == "income":
            add("t.amount > 0")
        elif self.kind == "expense":
            add("t.amount < 0")
        elif self.kind:
            raise Invalid("Kind must be income or expense.")
        if self.min_amount is not None:
            add("ABS(t.amount) >= ?", self.min_amount)
        if self.max_amount is not None:
            add("ABS(t.amount) <= ?", self.max_amount)
        if self.counted_only:
            add(COUNTED)
        return " AND ".join(parts), params


def search(
    conn, user_id: int, f: Filters, sort="date", descending=True, limit=100, offset=0
) -> dict:
    if sort not in SORTS:
        raise Invalid(f"Sort by one of: {', '.join(SORTS)}.")
    where, params = f.where(user_id)
    direction = "DESC" if descending else "ASC"
    items = db.rows(
        conn.execute(
            f"SELECT {COLUMNS} {SOURCE} WHERE {where} "
            f"ORDER BY {SORTS[sort]} {direction}, t.date {direction}, t.id {direction} "
            "LIMIT ? OFFSET ?",
            (*params, min(max(limit, 1), 500), max(offset, 0)),
        )
    )
    # Transfers and excluded categories are listed, but left out of the sums.
    totals = conn.execute(
        "SELECT COUNT(*) AS count, "
        f"COALESCE(SUM(CASE WHEN t.amount > 0 AND {COUNTED} THEN t.amount END), 0) AS income, "
        f"COALESCE(-SUM(CASE WHEN t.amount < 0 AND {COUNTED} THEN t.amount END), 0) AS expenses "
        f"{SOURCE} WHERE {where}",
        params,
    ).fetchone()
    return {"items": items, **dict(totals)}


def _money(cents: int | None) -> str:
    if cents is None:
        return ""
    return f"{'-' if cents < 0 else ''}{abs(cents) // 100}.{abs(cents) % 100:02d}"


def _text(value: str | None) -> str:
    # A leading = + - @ would be run as a formula when the file is opened in a spreadsheet.
    value = value or ""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t") else value


def export_csv(conn, user_id: int, f: Filters):
    """Yields CSV text in chunks. The result can be imported again."""
    where, params = f.where(user_id)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        ["Date", "Description", "Amount", "Balance", "Category", "Title", "Account", "Note"]
    )
    for i, t in enumerate(
        conn.execute(f"SELECT {COLUMNS} {SOURCE} WHERE {where} ORDER BY t.date, t.id", params)
    ):
        writer.writerow(
            [
                t["date"], _text(t["description"]), _money(t["amount"]), _money(t["balance"]),
                _text(t["category"]), _text(t["title"]), _text(t["account"]), _text(t["note"]),
            ]
        )  # fmt: skip
        if i % 500 == 499:
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate()
    yield buffer.getvalue()


def _own(conn, user_id: int, ids: list[int]) -> list[int]:
    if not ids:
        raise Invalid("Choose at least one transaction.")
    if len(ids) > 5000:
        raise Invalid("Change at most 5000 transactions at a time.")
    ids = list(dict.fromkeys(ids))
    marks = ",".join("?" * len(ids))
    found = conn.execute(
        f"SELECT COUNT(*) FROM transactions WHERE user_id = ? AND id IN ({marks})", (user_id, *ids)
    ).fetchone()[0]
    if found != len(ids):
        raise NotFound("No such transaction.")
    return ids


def _each(conn, sql: str, ids: list[int], *params) -> None:
    conn.executemany(f"UPDATE transactions SET {sql} WHERE id = ?", [(*params, i) for i in ids])


def categorise(conn, user_id: int, ids, category_id: int, title: str | None = None) -> int:
    """Set a category by hand. Rules never override it."""
    ids = _own(conn, user_id, ids)
    if not conn.execute(
        "SELECT 1 FROM categories WHERE id = ? AND user_id = ?", (category_id, user_id)
    ).fetchone():
        raise NotFound("No such category.")
    _each(conn, "category_id = ?, is_manual = 1", ids, category_id)
    if title and title.strip():
        _each(conn, "title = ?", ids, title.strip()[:200])
    pair_transfers(conn, user_id, ids)
    return len(ids)


def reset(conn, user_id: int, ids) -> int:
    """Hand the transactions back to the rules."""
    ids = _own(conn, user_id, ids)
    _each(conn, "is_manual = 0", ids)
    recategorise(conn, user_id, ids)
    return len(ids)


def set_note(conn, user_id: int, tx_id: int, note: str) -> None:
    _own(conn, user_id, [tx_id])
    _each(conn, "note = ?", [tx_id], note.strip()[:1000])


def delete(conn, user_id: int, ids) -> int:
    ids = _own(conn, user_id, ids)
    _each(conn, "deleted_at = ?", ids, db.now())
    pair_transfers(conn, user_id, ids)
    return len(ids)


def restore(conn, user_id: int, ids) -> int:
    ids = _own(conn, user_id, ids)
    _each(conn, "deleted_at = NULL", ids)
    pair_transfers(conn, user_id, ids)
    return len(ids)
