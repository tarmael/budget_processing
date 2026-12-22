"""Categorises transactions by fuzzy-matching descriptions, and pairs up internal transfers."""

from rapidfuzz import fuzz, process

from . import db
from .errors import Invalid, NotFound

THRESHOLD = 80


def _norm(text: str) -> str:
    return text.strip().lower()


class Matcher:
    """Best rule for a description. Ties go to the oldest rule. Repeats are cached."""

    def __init__(self, conn, user_id: int):
        self.rules = db.rows(
            conn.execute(
                "SELECT id, pattern, title, category_id FROM rules WHERE user_id = ? ORDER BY id",
                (user_id,),
            )
        )
        self._patterns = [_norm(r["pattern"]) for r in self.rules]
        self._cache: dict[str, tuple[dict | None, float | None]] = {}

    def match(self, description: str) -> tuple[dict | None, float | None]:
        key = _norm(description)
        if key not in self._cache:
            hit = process.extractOne(
                key, self._patterns, scorer=fuzz.partial_ratio, processor=None,
                score_cutoff=THRESHOLD,
            )  # fmt: skip
            self._cache[key] = (self.rules[hit[2]], hit[1]) if hit else (None, None)
        return self._cache[key]


def _apply(conn, user_id: int, rows) -> list[int]:
    matcher = Matcher(conn, user_id)
    updates = []
    for r in rows:
        rule, score = matcher.match(r["description"])
        updates.append(
            (
                rule and rule["category_id"],
                rule and rule["title"],
                rule and rule["id"],
                score,
                r["id"],
            )
        )
    conn.executemany(
        "UPDATE transactions SET category_id = ?, title = ?, rule_id = ?, rule_score = ? "
        "WHERE id = ?",
        updates,
    )
    return [u[-1] for u in updates]


def matching(conn, user_id: int, pattern: str) -> list[dict]:
    """Transactions a pattern would match, each with its score."""
    txs = db.rows(
        conn.execute(
            "SELECT id, date, description, amount, category_id, rule_id, rule_score, is_manual "
            "FROM transactions WHERE user_id = ? AND deleted_at IS NULL "
            "ORDER BY date DESC, id DESC",
            (user_id,),
        )
    )
    by_text: dict[str, list[dict]] = {}
    for t in txs:
        by_text.setdefault(_norm(t["description"]), []).append(t)
    hits = process.extract(
        _norm(pattern), list(by_text), scorer=fuzz.partial_ratio, processor=None,
        score_cutoff=THRESHOLD, limit=None,
    )  # fmt: skip
    return [{**t, "score": score} for text, score, _ in hits for t in by_text[text]]


def _wins(tx: dict, rule_id: int | None) -> bool:
    """Whether a rule with this score would take over the transaction."""
    if tx["is_manual"]:
        return False
    if tx["rule_id"] is None or tx["rule_score"] is None or tx["score"] > tx["rule_score"]:
        return True
    return tx["score"] == tx["rule_score"] and rule_id is not None and rule_id < tx["rule_id"]


def _check(conn, user_id: int, pattern: str, title: str, category_id: int) -> tuple[str, str]:
    pattern, title = pattern.strip(), title.strip()
    if len(pattern) < 3:
        raise Invalid("Use at least 3 characters: shorter text matches unrelated transactions.")
    if len(pattern) > 200 or len(title) > 200:
        raise Invalid("That text is too long.")
    if not conn.execute(
        "SELECT 1 FROM categories WHERE id = ? AND user_id = ?", (category_id, user_id)
    ).fetchone():
        raise NotFound("No such category.")
    return pattern, title or pattern


def preview(conn, user_id: int, pattern: str) -> dict:
    if len(pattern.strip()) < 3:
        return {"matches": 0, "would_change": 0, "sample": []}
    hits = matching(conn, user_id, pattern)
    changed = [h for h in hits if _wins(h, None)]
    keys = ("id", "date", "description", "amount")
    return {
        "matches": len(hits),
        "would_change": len(changed),
        "sample": [{k: h[k] for k in keys} for h in changed[:8]],
    }


def save(conn, user_id: int, pattern: str, title: str, category_id: int, rule_id=None) -> dict:
    """Create or edit a rule, then re-categorise only the transactions it can affect."""
    pattern, title = _check(conn, user_id, pattern, title, category_id)
    released: list[int] = []
    if rule_id is None:
        rule_id = conn.execute(
            "INSERT INTO rules (user_id, category_id, pattern, title) VALUES (?, ?, ?, ?)",
            (user_id, category_id, pattern, title),
        ).lastrowid
    else:
        if not conn.execute(
            "UPDATE rules SET category_id = ?, pattern = ?, title = ? WHERE id = ? AND user_id = ?",
            (category_id, pattern, title, rule_id, user_id),
        ).rowcount:
            raise NotFound("No such rule.")
        released = _apply(conn, user_id, _held_by(conn, "rule_id = ?", rule_id))
    won = [h for h in matching(conn, user_id, pattern) if _wins(h, rule_id)]
    conn.executemany(
        "UPDATE transactions SET category_id = ?, title = ?, rule_id = ?, rule_score = ? "
        "WHERE id = ?",
        [(category_id, title, rule_id, h["score"], h["id"]) for h in won],
    )
    touched = list({*released, *(h["id"] for h in won)})
    pair_transfers(conn, user_id, touched)
    return {"id": rule_id, "updated": len(touched)}


def _held_by(conn, where: str, *params) -> list:
    return conn.execute(
        f"SELECT id, description FROM transactions WHERE is_manual = 0 AND {where}", params
    ).fetchall()


def delete_rule(conn, user_id: int, rule_id: int) -> None:
    held = _held_by(conn, "rule_id = ? AND user_id = ?", rule_id, user_id)
    if not conn.execute(
        "DELETE FROM rules WHERE id = ? AND user_id = ?", (rule_id, user_id)
    ).rowcount:
        raise NotFound("No such rule.")
    pair_transfers(conn, user_id, _apply(conn, user_id, held))


def delete_category(conn, user_id: int, category_id: int) -> None:
    row = conn.execute(
        "SELECT is_transfer FROM categories WHERE id = ? AND user_id = ?", (category_id, user_id)
    ).fetchone()
    if not row:
        raise NotFound("No such category.")
    if row["is_transfer"]:
        raise Invalid("The Transfers category is needed to match transfers between accounts.")
    ids = [
        r["id"]
        for r in conn.execute(
            "SELECT id FROM transactions WHERE category_id = ? AND user_id = ?",
            (category_id, user_id),
        )
    ]
    conn.execute("DELETE FROM categories WHERE id = ?", (category_id,))
    conn.executemany(
        "UPDATE transactions SET is_manual = 0, title = NULL WHERE id = ?", [(i,) for i in ids]
    )
    recategorise(conn, user_id, ids)


def recategorise(conn, user_id: int, ids: list[int]) -> None:
    """Run the rules again over the given transactions, leaving manual choices alone."""
    rows = []
    for i in ids:
        rows += _held_by(conn, "id = ? AND user_id = ?", i, user_id)
    _apply(conn, user_id, rows)
    pair_transfers(conn, user_id, ids)


def pair_transfers(conn, user_id: int, touched: list[int]) -> None:
    """Link the two sides of a transfer so neither counts as income or spending.

    Both sides must be in the Transfers category with opposite amounts: on the same day, or up
    to three days apart when they are in different accounts. Only pairs involving a `touched`
    transaction are made or broken.
    """
    if not touched:
        return
    touched_set = set(touched)
    conn.execute(
        """
        UPDATE transactions SET pair_id = NULL
        WHERE user_id = ? AND pair_id IN (
            SELECT t.pair_id FROM transactions t
            LEFT JOIN categories c ON c.id = t.category_id
            WHERE t.user_id = ? AND t.pair_id IS NOT NULL
              AND (t.deleted_at IS NOT NULL OR COALESCE(c.is_transfer, 0) = 0))
        """,
        (user_id, user_id),
    )
    free = db.rows(
        conn.execute(
            "SELECT t.id, t.account_id, t.amount, julianday(t.date) AS day "
            "FROM transactions t JOIN categories c ON c.id = t.category_id "
            "WHERE t.user_id = ? AND c.is_transfer = 1 AND t.pair_id IS NULL "
            "AND t.deleted_at IS NULL AND t.amount != 0 ORDER BY t.date, t.id",
            (user_id,),
        )
    )
    credits: dict[int, list[dict]] = {}
    for t in free:
        if t["amount"] > 0:
            credits.setdefault(t["amount"], []).append(t)
    options = []
    for d in free:
        if d["amount"] > 0:
            continue
        for c in credits.get(-d["amount"], []):
            gap, same = abs(c["day"] - d["day"]), c["account_id"] == d["account_id"]
            if gap <= (0 if same else 3) and (d["id"] in touched_set or c["id"] in touched_set):
                options.append((gap, same, d["id"], c["id"]))
    used: set[int] = set()
    for _, _, debit, credit in sorted(options):
        if debit not in used and credit not in used:
            used |= {debit, credit}
            conn.execute(
                "UPDATE transactions SET pair_id = ? WHERE id IN (?, ?)", (debit, debit, credit)
            )
