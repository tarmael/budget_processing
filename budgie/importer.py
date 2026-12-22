"""CSV import that can be repeated safely.

A transaction is recognised by date, description and amount, never by file layout, so the same
statement re-exported with another date format or without balances is still recognised. Two real,
identical purchases on one day are kept: the file and the database are compared by *count*.
"""

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from . import csvparse, db
from .errors import Invalid, NotFound
from .rules import Matcher, pair_transfers

NEW, DUPLICATE, POSSIBLE = "new", "duplicate", "possible"


@dataclass
class FileOptions:
    account_id: int | None = None
    account_name: str | None = None  # created on import when it does not exist yet
    layout: dict | None = None
    include: list[int] = field(default_factory=list)  # line numbers to add despite a match


@dataclass
class Known:
    account: object
    balance: int | None
    # Budgie 1.x did not record which account a transaction came from.
    account_unknown: bool = False


def _key(when: str, description: str, amount: int) -> tuple:
    return when, " ".join(description.split()).upper(), amount


def _classify(rows, known: dict[tuple, list[Known]], account) -> list[str]:
    groups: dict[tuple, list[int]] = {}
    status = [NEW] * len(rows)
    refunded = {(r.date, -r.amount) for r in rows}
    seen = set()
    for i, r in enumerate(rows):
        key = _key(r.date, r.description, r.amount)
        if r.balance is not None and r.amount and (key, r.balance) in seen:
            # The file repeats itself, as when overlapping exports are joined. Two purchases
            # cannot leave the same balance, unless something was refunded in between.
            status[i] = POSSIBLE if (r.date, r.amount) in refunded else DUPLICATE
            continue
        seen.add((key, r.balance))
        groups.setdefault(key, []).append(i)

    for key, waiting in groups.items():
        # Each known transaction accounts for at most one row of this file.
        entries = sorted(known.get(key, []), key=lambda k: k.account != account)

        def claim(test, verdict, waiting=waiting, entries=entries):
            for i in list(waiting):
                hit = next((e for e in entries if test(rows[i], e)), None)
                if hit:
                    entries.remove(hit)
                    waiting.remove(i)
                    status[i] = verdict

        claim(lambda r, e: r.balance is not None and r.balance == e.balance, DUPLICATE)
        claim(
            lambda r, e: e.account == account and (r.balance is None or e.balance is None),
            DUPLICATE,
        )
        # Same day, text and amount, but a different balance or another account. Usually the
        # same transaction, occasionally not: the user decides, and by default it is left out.
        # Two accounts whose known balances differ really did make the same payment each.
        claim(
            lambda r, e: (
                e.account == account or e.account_unknown or r.balance is None or e.balance is None
            ),
            POSSIBLE,
        )
    return status


def _known(conn, user_id: int, files) -> dict[tuple, list[Known]]:
    dates = [r.date for f in files for r in f["parsed"].rows]
    known: dict[tuple, list[Known]] = {}
    if dates:
        # Deleted transactions count as known, so importing again does not bring them back.
        for t in conn.execute(
            "SELECT date, description, amount, balance, account_id, import_id FROM transactions "
            "WHERE user_id = ? AND date BETWEEN ? AND ?",
            (user_id, min(dates), max(dates)),
        ):
            known.setdefault(_key(t["date"], t["description"], t["amount"]), []).append(
                Known(t["account_id"], t["balance"], t["import_id"] is None)
            )
    return known


def _stem(filename: str) -> str:
    """'shopping_03Sep2026.csv' -> 'shopping'"""
    return re.sub(r"[\W_]*(\d.*)?$", "", filename.rsplit(".", 1)[0]).lower()


def _account_from_filename(conn, user_id: int, filename: str) -> int | None:
    stem = _stem(filename)
    if len(stem) < 3:
        return None
    for r in conn.execute(
        "SELECT filename, account_id FROM imports WHERE user_id = ? ORDER BY id DESC LIMIT 200",
        (user_id,),
    ):
        if _stem(r["filename"]) == stem:
            return r["account_id"]
    return None


def _resolve_account(
    conn, user_id: int, options: FileOptions, remembered: int | None, create: bool
):
    """Returns (identity used for matching, id or None, name)."""
    account_id = options.account_id
    name = (options.account_name or "").strip()
    if account_id is None and not name:
        account_id = remembered
    if account_id is not None:
        row = conn.execute(
            "SELECT id, name FROM accounts WHERE id = ? AND user_id = ?", (account_id, user_id)
        ).fetchone()
        if not row:
            raise NotFound("No such account.")
        return row["id"], row["id"], row["name"]
    if not name:
        row = conn.execute(
            "SELECT id, name FROM accounts WHERE user_id = ? ORDER BY id", (user_id,)
        ).fetchone()
        if row:
            return row["id"], row["id"], row["name"]
        name = "Everyday account"
    if len(name) > 100:
        raise Invalid("That account name is too long.")
    row = conn.execute(
        "SELECT id, name FROM accounts WHERE user_id = ? AND name = ?", (user_id, name)
    ).fetchone()
    if row:
        return row["id"], row["id"], row["name"]
    if create:
        new_id = conn.execute(
            "INSERT INTO accounts (user_id, name) VALUES (?, ?)", (user_id, name)
        ).lastrowid
        return new_id, new_id, name
    return name.lower(), None, name


def _plan(conn, user_id: int, uploads, options: list[FileOptions], create: bool) -> list[dict]:
    if not uploads:
        raise Invalid("Choose at least one CSV file.")
    if len(options) != len(uploads):
        raise Invalid("Give one set of options per file.")
    files = []
    for (filename, data), opts in zip(uploads, options, strict=True):
        saved: dict = {}

        def layout_for(signature, opts=opts, saved=saved):
            row = conn.execute(
                "SELECT layout, account_id FROM csv_layouts WHERE user_id = ? AND signature = ?",
                (user_id, signature),
            ).fetchone()
            if row:
                saved["account"] = row["account_id"]
            return opts.layout or (json.loads(row["layout"]) if row else None)

        try:
            parsed = csvparse.parse(data, layout_for)
        except Invalid as e:
            raise Invalid(f"{filename}: {e}") from e
        guess = _account_from_filename(conn, user_id, filename) or saved.get("account")
        identity, account_id, account_name = _resolve_account(conn, user_id, opts, guess, create)
        digest = hashlib.sha256(data).hexdigest()
        previous = conn.execute(
            "SELECT created_at FROM imports WHERE user_id = ? AND sha256 = ? ORDER BY id DESC",
            (user_id, digest),
        ).fetchone()
        files.append(
            {
                "filename": filename[:200],
                "digest": digest,
                "parsed": parsed,
                "identity": identity,
                "account_id": account_id,
                "account_name": account_name,
                "imported_before": previous["created_at"] if previous else None,
                "include": set(opts.include),
            }
        )

    known = _known(conn, user_id, files)
    for f in files:
        rows = f["parsed"].rows
        f["status"] = _classify(rows, known, f["identity"])
        f["accepted"] = [
            r
            for r, s in zip(rows, f["status"], strict=True)
            if s == NEW or (s == POSSIBLE and r.line in f["include"])
        ]
        # Later files in the same upload must recognise what this one adds.
        for r in f["accepted"]:
            known.setdefault(_key(r.date, r.description, r.amount), []).append(
                Known(f["identity"], r.balance)
            )
    return files


def _summary(f: dict) -> dict:
    rows = f["parsed"].rows
    dates = [r.date for r in rows]
    return {
        "filename": f["filename"],
        "account_id": f["account_id"],
        "account_name": f["account_name"],
        "imported_before": f["imported_before"],
        "from": min(dates, default=None),
        "to": max(dates, default=None),
        "rows": len(rows),
        "new": f["status"].count(NEW),
        "duplicates": f["status"].count(DUPLICATE),
        "possible_duplicates": f["status"].count(POSSIBLE),
        "will_add": len(f["accepted"]),
        **f["parsed"].describe(),
    }


def preview(conn, user_id: int, uploads, options: list[FileOptions]) -> dict:
    """What an import would do, without changing anything."""
    matcher = Matcher(conn, user_id)
    names = {
        r["id"]: r["name"]
        for r in conn.execute("SELECT id, name FROM categories WHERE user_id = ?", (user_id,))
    }

    def show(r):
        rule, _ = matcher.match(r.description)
        return {
            "line": r.line,
            "date": r.date,
            "description": r.description,
            "amount": r.amount,
            "category": names[rule["category_id"]] if rule else None,
        }

    out = []
    for f in _plan(conn, user_id, uploads, options, create=False):
        tagged = list(zip(f["parsed"].rows, f["status"], strict=True))
        out.append(
            {
                **_summary(f),
                "unmatched": sum(matcher.match(r.description)[0] is None for r in f["accepted"]),
                "possible_rows": [show(r) for r, s in tagged if s == POSSIBLE],
                "new_rows": [show(r) for r, s in tagged if s == NEW][:50],
            }
        )
    return {"files": out}


def commit(conn, user_id: int, uploads, options: list[FileOptions]) -> dict:
    """Import inside one write transaction: all files, or none."""
    out, touched = [], []
    with db.transaction(conn):
        files = _plan(conn, user_id, uploads, options, create=True)
        for f in files:
            if f["parsed"].missing:
                raise Invalid(
                    f"{f['filename']}: choose the column for {', '.join(f['parsed'].missing)}."
                )
        matcher = Matcher(conn, user_id)
        for f in files:
            accepted, import_id = f["accepted"], None
            if accepted:
                import_id = conn.execute(
                    "INSERT INTO imports (user_id, account_id, filename, sha256, added, skipped, "
                    "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        user_id, f["account_id"], f["filename"], f["digest"], len(accepted),
                        len(f["parsed"].rows) - len(accepted), db.now(),
                    ),
                ).lastrowid  # fmt: skip
            unmatched = 0
            for r in accepted:
                rule, score = matcher.match(r.description)
                unmatched += rule is None
                touched.append(
                    conn.execute(
                        "INSERT INTO transactions (user_id, account_id, import_id, date, "
                        "description, amount, balance, category_id, title, rule_id, rule_score) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            user_id, f["account_id"], import_id, r.date, r.description, r.amount,
                            r.balance, rule and rule["category_id"], rule and rule["title"],
                            rule and rule["id"], score,
                        ),
                    ).lastrowid
                )  # fmt: skip
            conn.execute(
                "INSERT OR REPLACE INTO csv_layouts VALUES (?, ?, ?, ?)",
                (
                    user_id,
                    f["parsed"].signature,
                    json.dumps(f["parsed"].describe()["layout"]),
                    f["account_id"],
                ),
            )
            out.append(
                {
                    **_summary(f),
                    "import_id": import_id,
                    "added": len(accepted),
                    "unmatched": unmatched,
                }
            )
        pair_transfers(conn, user_id, touched)
    return {"files": out, "added": len(touched)}


def history(conn, user_id: int) -> list[dict]:
    return db.rows(
        conn.execute(
            "SELECT i.id, i.filename, i.added, i.skipped, i.created_at, a.name AS account_name, "
            "MIN(t.date) AS first_date, MAX(t.date) AS last_date "
            "FROM imports i JOIN accounts a ON a.id = i.account_id "
            "LEFT JOIN transactions t ON t.import_id = i.id "
            "WHERE i.user_id = ? GROUP BY i.id ORDER BY i.id DESC",
            (user_id,),
        )
    )


def undo(conn, user_id: int, import_id: int) -> int:
    """Remove an import and everything it added, so the file can be imported afresh."""
    with db.transaction(conn):
        if not conn.execute(
            "SELECT 1 FROM imports WHERE id = ? AND user_id = ?", (import_id, user_id)
        ).fetchone():
            raise NotFound("No such import.")
        conn.execute(
            "UPDATE transactions SET pair_id = NULL WHERE user_id = ? AND pair_id IN "
            "(SELECT pair_id FROM transactions WHERE import_id = ?)",
            (user_id, import_id),
        )
        removed = conn.execute(
            "DELETE FROM transactions WHERE import_id = ?", (import_id,)
        ).rowcount
        conn.execute("DELETE FROM imports WHERE id = ?", (import_id,))
    return removed


def coverage(conn, user_id: int) -> list[dict]:
    """The latest transaction per account, so the user knows where the next export starts."""
    out = db.rows(
        conn.execute(
            "SELECT a.id, a.name, COUNT(t.id) AS count, MIN(t.date) AS first_date, "
            "MAX(t.date) AS last_date FROM accounts a "
            "LEFT JOIN transactions t ON t.account_id = a.id AND t.deleted_at IS NULL "
            "WHERE a.user_id = ? GROUP BY a.id ORDER BY a.name",
            (user_id,),
        )
    )
    for a in out:
        # Overlap by a few days: late-posting items are caught and repeats are skipped.
        a["export_from"] = (
            a["last_date"] and (date.fromisoformat(a["last_date"]) - timedelta(days=5)).isoformat()
        )
    return out
