"""Turns any bank's CSV into dated, signed amounts.

A layout says which column holds what. It is detected from the header, or from the cell
contents when a bank exports no header, and the user can correct it.
"""

import csv
import io
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache

from .errors import Invalid

HEADERS = {
    "date": [
        "date", "transaction date", "txn date", "posting date", "posted date", "value date",
        "completed date", "date processed", "effective date", "started date",
    ],
    "description": [
        "description", "narrative", "details", "transaction details", "transaction description",
        "transaction", "memo", "particulars", "payee", "merchant", "merchant name", "name",
        "reference",
    ],
    "debit": [
        "debit", "debit amount", "debits", "withdrawal", "withdrawals", "money out", "paid out",
        "amount debit",
    ],
    "credit": [
        "credit", "credit amount", "credits", "deposit", "deposits", "money in", "paid in",
        "amount credit",
    ],
    "amount": ["amount", "transaction amount", "amount (aud)", "amount aud", "value"],
    "balance": ["balance", "running balance", "closing balance", "account balance"],
}  # fmt: skip

DATE_FORMATS = {
    "dmy": ["%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d-%m-%y", "%d.%m.%Y"],
    "mdy": ["%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y", "%m-%d-%y"],
}
COMMON_FORMATS = [
    "%Y-%m-%d", "%Y/%m/%d", "%Y%m%d", "%d %b %Y", "%d %b %y", "%d-%b-%Y", "%d-%b-%y",
    "%d %B %Y", "%b %d, %Y", "%B %d, %Y",
]  # fmt: skip


@dataclass
class Layout:
    has_header: bool
    date: int | None = None
    description: int | None = None
    amount: int | None = None
    debit: int | None = None
    credit: int | None = None
    balance: int | None = None
    date_order: str = "dmy"
    # Some credit card exports show purchases as positive numbers.
    flip_sign: bool = False

    def problems(self, width: int) -> list[str]:
        out = []
        if self.date is None:
            out.append("date")
        if self.description is None:
            out.append("description")
        if self.amount is None and self.debit is None and self.credit is None:
            out.append("amount")
        cols = [self.date, self.description, self.amount, self.debit, self.credit, self.balance]
        if any(c is not None and not 0 <= c < width for c in cols):
            raise Invalid("The chosen columns do not exist in this file.")
        if self.date_order not in DATE_FORMATS:
            raise Invalid("Date order must be dmy or mdy.")
        return out


@dataclass
class Row:
    line: int
    date: str
    description: str
    amount: int
    balance: int | None


@dataclass
class Parsed:
    layout: Layout
    columns: list[str]
    sample: list[list[str]]
    signature: str
    missing: list[str]
    rows: list[Row] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)

    def describe(self) -> dict:
        return {
            "layout": asdict(self.layout),
            "columns": self.columns,
            "sample": self.sample,
            "missing": self.missing,
            "errors": self.errors[:50],
            "error_count": len(self.errors),
        }


@lru_cache(maxsize=20_000)
def parse_date(text: str, order: str = "dmy") -> str | None:
    text = " ".join(text.split())
    candidates = [text]
    if m := re.match(r"(.{6,10}?)[ T]\d{1,2}:\d{2}", text):
        candidates.append(m[1])
    for candidate in candidates:
        for fmt in DATE_FORMATS[order] + COMMON_FORMATS:
            try:
                d = datetime.strptime(candidate, fmt).date()
            except ValueError:
                continue
            if 1970 <= d.year <= date.today().year + 5:
                return d.isoformat()
    return None


def parse_cents(text: str) -> int | None:
    """'$1,234.50', '(12.00)', '12.00 DR', '1.234,56' -> cents. None when it is not a number."""
    s = text.strip().upper().replace("−", "-")
    if not s:
        return None
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative, s = True, s[1:-1]
    if s.endswith("DR"):
        negative, s = True, s[:-2]
    elif s.endswith("CR"):
        s = s[:-2]
    s = re.sub(r"^(-?\+?)\s*(AUD|USD|NZD|GBP|EUR|A\$|US\$|NZ\$)\s*", r"\1", s.strip())
    s = re.sub(r"[\s$£€¥]", "", s)
    if s.endswith("-"):
        negative, s = True, s[:-1]
    if re.fullmatch(r"[+-]?(\d{1,3}(\.\d{3})+|\d+),\d{1,2}", s):
        s = s.replace(".", "").replace(",", ".")
    s = s.replace(",", "")
    if not re.fullmatch(r"[+-]?(\d+(\.\d*)?|\.\d+)", s):
        return None
    try:
        cents = int((Decimal(s) * 100).to_integral_value(rounding="ROUND_HALF_UP"))
    except InvalidOperation:
        return None
    if abs(cents) > 10**13:
        return None
    return -cents if negative else cents


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        if encoding == "utf-8-sig" and data[:2] in (b"\xff\xfe", b"\xfe\xff"):
            encoding = "utf-16"
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _read(data: bytes) -> list[tuple[int, list[str]]]:
    text = _decode(data)
    if "\0" in text:
        raise Invalid("This does not look like a CSV file.")
    first = next((line for line in text.splitlines() if line.strip()), "")
    delimiter = max(",;\t|", key=first.count)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    try:
        table = [
            (reader.line_num, [c.strip() for c in r]) for r in reader if any(c.strip() for c in r)
        ]
    except csv.Error as e:
        raise Invalid(f"This file could not be read as CSV: {e}") from e
    if not table:
        raise Invalid("This file is empty.")
    return table


def _find_header(table) -> int | None:
    """Index of the header row. Some banks put account details on the lines above it."""
    known = {name for names in HEADERS.values() for name in names}
    for i, (_, cells) in enumerate(table[:15]):
        if any(parse_date(c) or parse_date(c, "mdy") for c in cells):
            return None if i == 0 else i - 1
        if sum(c.lower() in known for c in cells) >= 2:
            return i
    return 0


def _detect(header: list[str] | None, body: list[list[str]]) -> Layout:
    layout = Layout(has_header=header is not None)
    if header:
        names = [h.lower().replace("_", " ").strip() for h in header]
        for role, synonyms in HEADERS.items():
            for name in synonyms:
                if name in names:
                    setattr(layout, role, names.index(name))
                    break
        if layout.debit is not None or layout.credit is not None:
            layout.amount = None
    else:
        _detect_by_content(layout, body[:200])

    if layout.date is not None:
        texts = [r[layout.date] for r in body if layout.date < len(r)]
        bad = {o: sum(parse_date(t, o) is None for t in texts) for o in DATE_FORMATS}
        layout.date_order = "mdy" if bad["mdy"] < bad["dmy"] else "dmy"
    return layout


def _detect_by_content(layout: Layout, body: list[list[str]]) -> None:
    width = Counter(len(r) for r in body).most_common(1)[0][0]
    numeric, text = [], []
    for c in range(width):
        cells = [r[c] for r in body if c < len(r) and r[c]]
        if not cells:
            continue
        if layout.date is None and sum(
            bool(parse_date(x) or parse_date(x, "mdy")) for x in cells
        ) >= 0.9 * len(cells):
            layout.date = c
        elif all(parse_cents(x) is not None for x in cells):
            # Account numbers are digits only; money has a decimal point somewhere.
            if any("." in x or "," in x for x in cells):
                numeric.append(c)
        else:
            text.append((sum(map(len, cells)) / len(cells), c))
    if text:
        layout.description = max(text)[1]
    if len(numeric) >= 3:
        layout.debit, layout.credit, layout.balance = numeric[:3]
    elif numeric:
        layout.amount = numeric[0]
        layout.balance = numeric[1] if len(numeric) == 2 else None


def _cell(cells: list[str], index: int | None) -> str:
    return cells[index] if index is not None and index < len(cells) else ""


def parse(data: bytes, layout_for=None) -> Parsed:
    """`layout_for(signature)` may return a remembered or user-chosen layout dict."""
    table = _read(data)
    head = _find_header(table)
    header = table[head][1] if head is not None else None
    body = table[head + 1 :] if head is not None else table
    width = max(len(cells) for _, cells in table)
    signature = "header:" + "|".join(h.lower() for h in header) if header else f"no-header:{width}"

    chosen = layout_for(signature) if layout_for else None
    if chosen:
        try:
            layout = Layout(**{**chosen, "has_header": header is not None})
        except TypeError as e:
            raise Invalid("Unknown column setting.") from e
    else:
        layout = _detect(header, [cells for _, cells in body])

    parsed = Parsed(
        layout=layout,
        columns=(header or []) + [f"Column {i + 1}" for i in range(len(header or []), width)],
        sample=[cells for _, cells in body[:3]],
        signature=signature,
        missing=layout.problems(width),
    )
    if parsed.missing:
        return parsed

    for line, cells in body:
        when = parse_date(_cell(cells, layout.date), layout.date_order)
        amount, reason = _amount(cells, layout)
        if not when:
            reason = f"unreadable date “{_cell(cells, layout.date)[:40]}”"
        if reason:
            parsed.errors.append({"line": line, "reason": reason})
            continue
        parsed.rows.append(
            Row(
                line=line,
                date=when,
                description=" ".join(_cell(cells, layout.description).split())[:500]
                or "(no description)",
                amount=-amount if layout.flip_sign else amount,
                balance=parse_cents(_cell(cells, layout.balance)),
            )
        )
    return parsed


def _amount(cells: list[str], layout: Layout) -> tuple[int, str | None]:
    if layout.amount is not None:
        text = _cell(cells, layout.amount)
        cents = parse_cents(text)
        return (cents or 0), (None if cents is not None else f"unreadable amount “{text[:40]}”")
    debit_text, credit_text = _cell(cells, layout.debit), _cell(cells, layout.credit)
    debit, credit = parse_cents(debit_text), parse_cents(credit_text)
    if (debit_text and debit is None) or (credit_text and credit is None):
        return 0, "unreadable amount"
    if debit is None and credit is None:
        return 0, "no amount"
    # Banks disagree on whether the debit column carries a minus sign.
    return abs(credit or 0) - abs(debit or 0), None
