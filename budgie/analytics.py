"""Answers about spending: monthly totals, what changed, what repeats, what stands out."""

import calendar
import re
import statistics
from datetime import date, timedelta

from . import budgets, db
from .errors import Invalid
from .ledger import COUNTED, SOURCE

# How banks introduce a card payment. It says nothing about the merchant, and a rule made from
# it would match every other card payment too.
_NOISE = re.compile(
    r"^(?:(?:card purchase|visa purchase|visa debit purchase|eftpos purchase|eftpos|purchase|payw|"
    r"paywave|visa|mastercard|debit card|direct debit|direct credit|auto payment|epayment|bpay|pos)"
    r"\b[\s:-]*|(?:from|to)\s*:\s*|(?:sq|sp|ls|zlr|tst|paypal) ?\*\s*)+",
    re.IGNORECASE,
)


def _merchant_key(title: str | None, description: str) -> str:
    # Unmatched descriptions carry card and receipt numbers, so group them without digits.
    if title:
        return title.strip()
    cleaned = " ".join(w for w in description.split() if not re.search(r"\d", w))
    cleaned = re.sub(r"\s*\bREF:?$", "", _NOISE.sub("", cleaned), flags=re.IGNORECASE)
    return cleaned if len(cleaned) >= 3 else description


def months_range(first: str, last: str) -> list[str]:
    budgets.check_month(first)
    budgets.check_month(last)
    if first > last:
        raise Invalid("The first month is after the last.")
    out = [first]
    while out[-1] < last:
        out.append(budgets.shift(out[-1], 1))
        if len(out) > 240:
            raise Invalid("Ask for at most 20 years at a time.")
    return out


def bounds(conn, user_id: int) -> tuple[str, str] | None:
    row = conn.execute(
        "SELECT MIN(date), MAX(date) FROM transactions WHERE user_id = ? AND deleted_at IS NULL",
        (user_id,),
    ).fetchone()
    return (row[0], row[1]) if row[0] else None


def monthly_categories(conn, user_id: int, first: str, last: str) -> list[dict]:
    """One row per month, category and direction. Amounts are positive."""
    return db.rows(
        conn.execute(
            f"SELECT substr(t.date, 1, 7) AS month, t.category_id, "
            f"COALESCE(c.name, 'Uncategorised') AS category, "
            f"CASE WHEN t.amount > 0 THEN 'income' ELSE 'expense' END AS kind, "
            f"SUM(ABS(t.amount)) AS total, COUNT(*) AS count {SOURCE} "
            f"WHERE t.user_id = ? AND t.date >= ? AND t.date <= ? AND t.amount != 0 AND {COUNTED} "
            "GROUP BY 1, 2, 4",
            (user_id, first + "-01", last + "-31"),
        )
    )


def monthly_totals(conn, user_id: int, first: str, last: str) -> list[dict]:
    months = months_range(first, last)
    totals = {m: {"month": m, "income": 0, "expenses": 0} for m in months}
    for r in monthly_categories(conn, user_id, first, last):
        totals[r["month"]]["income" if r["kind"] == "income" else "expenses"] += r["total"]
    balances = _balances(conn, user_id, last)
    return [
        {**t, "net": t["income"] - t["expenses"], "balance": balances.get(m)}
        for m, t in totals.items()
    ]


def _balances(conn, user_id: int, last: str) -> dict[str, int]:
    """Closing balance per month, counted forward from the balance the user gave for a month."""
    anchors = {a["date"][:7]: a["balance"] for a in budgets.anchors(conn, user_id)}
    if not anchors or min(anchors) > last:
        return {}
    first = min(anchors)
    net: dict[str, int] = {}
    for r in monthly_categories(conn, user_id, first, last):
        net[r["month"]] = net.get(r["month"], 0) + (
            r["total"] if r["kind"] == "income" else -r["total"]
        )
    out, running = {}, 0
    for m in months_range(first, last):
        running = anchors.get(m, running) + net.get(m, 0)
        out[m] = running
    return out


def _category_rows(conn, user_id: int, month: str) -> list[dict]:
    """Every category with activity or a budget: this month, last month, average, budget."""
    prior = [budgets.shift(month, -i) for i in (1, 2, 3)]
    data = bounds(conn, user_id)
    # Do not average in months from before the user's first statement.
    prior = [m for m in prior if data and m >= data[0][:7]]
    names = {
        r["id"]: r["name"]
        for r in conn.execute("SELECT id, name FROM categories WHERE user_id = ?", (user_id,))
    }
    out: dict[tuple, dict] = {}

    def row(category_id, kind):
        return out.setdefault(
            (category_id, kind),
            {
                "category_id": category_id,
                "category": names.get(category_id, "Uncategorised"),
                "kind": kind, "actual": 0, "count": 0, "previous": 0, "average": 0, "budget": None,
            },
        )  # fmt: skip

    for r in monthly_categories(conn, user_id, budgets.shift(month, -3), month):
        entry = row(r["category_id"], r["kind"])
        if r["month"] == month:
            entry["actual"], entry["count"] = r["total"], r["count"]
        if r["month"] == budgets.shift(month, -1):
            entry["previous"] = r["total"]
        if r["month"] in prior:
            entry["average"] += r["total"] / len(prior)
    for (category_id, kind), amount in budgets.for_month(conn, user_id, month)[1].items():
        row(category_id, kind)["budget"] = amount
    for entry in out.values():
        entry["average"] = round(entry["average"])
    return sorted(out.values(), key=lambda e: (e["kind"], -e["actual"], e["category"]))


def _progress(month: str, last_date: str | None) -> dict:
    """How much of the month the data covers. Statements lag, so today's date is not used."""
    days = calendar.monthrange(int(month[:4]), int(month[5:7]))[1]
    if not last_date or last_date[:7] < month:
        return {"days": days, "days_covered": 0, "complete": False}
    if last_date[:7] > month:
        return {"days": days, "days_covered": days, "complete": True}
    covered = int(last_date[8:10])
    return {"days": days, "days_covered": covered, "complete": covered == days}


def budget_status(conn, user_id: int, month: str) -> dict:
    data = bounds(conn, user_id)
    effective, _ = budgets.for_month(conn, user_id, month)
    versions = budgets.versions(conn, user_id)
    return {
        "month": month,
        "effective_from": effective,
        "next_version": next((v for v in versions if v > month), None),
        "versions": versions,
        "progress": _progress(month, data and data[1]),
        "categories": _category_rows(conn, user_id, month),
    }


def merchants(conn, user_id: int, date_from: str, date_to: str, limit=10, category=None):
    where, params = "", []
    if category is not None:
        where, params = " AND t.category_id = ?", [category]
    totals: dict[str, dict] = {}
    for t in conn.execute(
        f"SELECT t.title, t.description, t.amount {SOURCE} WHERE t.user_id = ? "
        f"AND t.date BETWEEN ? AND ? AND t.amount < 0 AND {COUNTED}{where}",
        (user_id, date_from, date_to, *params),
    ):
        name = _merchant_key(t["title"], t["description"])
        entry = totals.setdefault(name, {"merchant": name, "total": 0, "count": 0})
        entry["total"] -= t["amount"]
        entry["count"] += 1
    return sorted(totals.values(), key=lambda m: -m["total"])[:limit]


def unusual(conn, user_id: int, month: str) -> list[dict]:
    """Payments this month well above what the user normally pays that merchant."""
    history: dict[str, list[int]] = {}
    current = []
    for t in conn.execute(
        f"SELECT t.id, t.date, t.title, t.description, -t.amount AS amount {SOURCE} "
        f"WHERE t.user_id = ? AND t.date >= ? AND t.date <= ? AND t.amount < 0 AND {COUNTED}",
        (user_id, budgets.shift(month, -12) + "-01", month + "-31"),
    ):
        name = _merchant_key(t["title"], t["description"])
        if t["date"][:7] == month:
            current.append((name, t))
        else:
            history.setdefault(name, []).append(t["amount"])
    out = []
    for name, t in current:
        past = history.get(name, [])
        if len(past) >= 4:
            usual = statistics.median(past)
            if t["amount"] > max(2 * usual, max(past)) and t["amount"] - usual >= 2000:
                out.append(
                    {
                        "id": t["id"], "date": t["date"], "merchant": name,
                        "amount": t["amount"], "usual": round(usual),
                    }
                )  # fmt: skip
    return sorted(out, key=lambda x: x["usual"] - x["amount"])[:5]


def uncategorised(conn, user_id: int, limit=50) -> list[dict]:
    """Transactions no rule matched, grouped by payee, so one rule can settle many."""
    groups: dict[str, dict] = {}
    for t in conn.execute(
        "SELECT description, amount, date FROM transactions WHERE user_id = ? "
        "AND category_id IS NULL AND deleted_at IS NULL ORDER BY date",
        (user_id,),
    ):
        name = _merchant_key(None, t["description"])
        g = groups.setdefault(name.upper(), {"name": name, "count": 0, "total": 0})
        g["count"] += 1
        g["total"] += t["amount"]
        g["last_date"] = t["date"]
        g["example"] = t["description"]
    return sorted(groups.values(), key=lambda g: (-g["count"], -abs(g["total"])))[:limit]


CADENCES = [
    ("weekly", 5, 9, 7, 52),
    ("fortnightly", 12, 16, 14, 26),
    ("monthly", 26, 35, 30.4, 12),
    ("quarterly", 84, 98, 91, 4),
    ("yearly", 350, 380, 365, 1),
]


def recurring(conn, user_id: int) -> list[dict]:
    """Bills, subscriptions and pay: the same payee at regular intervals for similar amounts."""
    data = bounds(conn, user_id)
    if not data:
        return []
    groups: dict[tuple, list] = {}
    for t in conn.execute(
        f"SELECT t.date, t.title, t.description, t.amount, c.name AS category, t.category_id "
        f"{SOURCE} WHERE t.user_id = ? AND t.amount != 0 AND {COUNTED} ORDER BY t.date",
        (user_id,),
    ):
        name = _merchant_key(t["title"], t["description"])
        groups.setdefault((name.upper(), t["amount"] > 0), []).append((name, t))

    out = []
    latest = date.fromisoformat(data[1])
    for (_, is_income), entries in groups.items():
        # Two charges on one day are one billing date.
        by_day: dict[str, int] = {}
        for _, t in entries:
            by_day[t["date"]] = by_day.get(t["date"], 0) + abs(t["amount"])
        days = [date.fromisoformat(d) for d in by_day]
        amounts = list(by_day.values())
        gaps = [(b - a).days for a, b in zip(days, days[1:], strict=False)]
        if len(gaps) < 2:
            continue
        middle = statistics.median(gaps)
        cadence = next((c for c in CADENCES if c[1] <= middle <= c[2]), None)
        if not cadence:
            continue
        label, low, high, step, per_year = cadence
        typical = statistics.median(amounts)
        if sum(low <= g <= high for g in gaps) < 0.7 * len(gaps):
            continue
        if sum(abs(a - typical) <= 0.25 * typical for a in amounts) < 0.7 * len(amounts):
            continue
        expected = days[-1] + timedelta(days=round(step))
        earlier = statistics.median(amounts[:-1])
        name, last = entries[-1]
        out.append(
            {
                "merchant": name,
                "category": last["category"],
                "category_id": last["category_id"],
                "kind": "income" if is_income else "expense",
                "cadence": label,
                "typical": round(typical),
                "last_amount": amounts[-1],
                "change": round(amounts[-1] - earlier)
                if abs(amounts[-1] - earlier) >= max(50, 0.03 * earlier)
                else 0,
                "yearly": round(typical * per_year),
                "count": len(days),
                "last_date": days[-1].isoformat(),
                "next_date": expected.isoformat(),
                "active": latest <= expected + timedelta(days=max(5, step * 0.5)),
            }
        )
    return sorted(out, key=lambda r: (r["kind"], not r["active"], -r["yearly"]))


def overview(conn, user_id: int, month: str | None = None) -> dict:
    data = bounds(conn, user_id)
    if not data:
        return {"empty": True}
    month = budgets.check_month(month) if month else data[1][:7]
    trend_from = max(budgets.shift(month, -11), min(data[0][:7], month))
    trend = monthly_totals(conn, user_id, trend_from, month)
    previous = monthly_totals(conn, user_id, budgets.shift(month, -1), budgets.shift(month, -1))
    todo = conn.execute(
        "SELECT COUNT(*) AS count, COALESCE(SUM(ABS(amount)), 0) AS total FROM transactions "
        "WHERE user_id = ? AND category_id IS NULL AND deleted_at IS NULL",
        (user_id,),
    ).fetchone()
    return {
        "empty": False,
        "month": month,
        "first_month": data[0][:7],
        "last_month": data[1][:7],
        "last_date": data[1],
        "totals": trend[-1],
        "previous": previous[0] if previous[0]["month"] >= data[0][:7] else None,
        "trend": trend,
        "budget": budget_status(conn, user_id, month),
        "merchants": merchants(conn, user_id, month + "-01", month + "-31", 8),
        "unusual": unusual(conn, user_id, month),
        "uncategorised": dict(todo),
    }


def trends(conn, user_id: int, first: str, last: str) -> dict:
    """Category by month, for comparing any stretch of time."""
    months = months_range(first, last)
    position = {m: i for i, m in enumerate(months)}
    table: dict[tuple, dict] = {}
    for r in monthly_categories(conn, user_id, first, last):
        entry = table.setdefault(
            (r["category_id"], r["kind"]),
            {
                "category_id": r["category_id"], "category": r["category"], "kind": r["kind"],
                "values": [0] * len(months), "total": 0,
            },
        )  # fmt: skip
        entry["values"][position[r["month"]]] = r["total"]
        entry["total"] += r["total"]
    return {
        "months": months,
        "totals": monthly_totals(conn, user_id, first, last),
        "categories": sorted(table.values(), key=lambda e: (e["kind"], -e["total"])),
    }
