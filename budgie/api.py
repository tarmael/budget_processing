"""The REST API under /api. The web interface uses exactly these endpoints."""

import json
import re
import sqlite3
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response
from fastapi import UploadFile as Upload
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import __version__, analytics, auth, budgets, db, importer, ledger, legacy, rules
from .config import MAX_UPLOAD_BYTES
from .errors import Invalid, NotFound

router = APIRouter(prefix="/api")
COOKIE = "budgie_session"


def get_conn(request: Request):
    conn = db.connect(request.app.state.settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


Conn = Annotated[sqlite3.Connection, Depends(get_conn)]


def current_user(request: Request, conn: Conn) -> auth.User:
    header = request.headers.get("authorization")
    if header:
        user = auth.token_user(conn, header)
        if not user:
            raise HTTPException(401, "This API token is not valid.")
        if not user.can_write and request.method not in ("GET", "HEAD"):
            raise HTTPException(403, "This API token is read-only.")
        return user
    token = request.cookies.get(COOKIE)
    user = auth.session_user(conn, token) if token else None
    if not user:
        raise HTTPException(401, "Sign in first.")
    # Another site can make the browser send the cookie, but not a custom header.
    if request.method not in ("GET", "HEAD") and "x-budgie" not in request.headers:
        raise HTTPException(403, "Missing X-Budgie header.")
    return user


Me = Annotated[auth.User, Depends(current_user)]


def signed_in_user(user: Me) -> auth.User:
    """For managing the account itself, which a leaked API token must not allow."""
    if user.via_token:
        raise HTTPException(403, "Sign in to the website to do this.")
    return user


SignedIn = Annotated[auth.User, Depends(signed_in_user)]


def admin_user(user: SignedIn) -> auth.User:
    if not user.is_admin:
        raise HTTPException(403, "Only an administrator can do this.")
    return user


Admin = Annotated[auth.User, Depends(admin_user)]


def check_date(value: str) -> str:
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return date.fromisoformat(value).isoformat()
    except ValueError:
        pass
    raise Invalid("Dates are written YYYY-MM-DD.")


# --- Signing in ---------------------------------------------------------------------------


class Credentials(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=200)


def _registration_open(request: Request, conn) -> tuple[bool, bool]:
    first = conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is None
    return first, first or request.app.state.settings.open_registration


def _same_site(request: Request) -> None:
    if "x-budgie" not in request.headers:
        raise HTTPException(403, "Missing X-Budgie header.")


def _set_cookie(request: Request, response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE, token, max_age=auth.SESSION_DAYS * 86400, httponly=True, samesite="lax",
        secure=request.app.state.settings.secure_cookies or request.url.scheme == "https",
    )  # fmt: skip


@router.get("/session")
def session(request: Request, conn: Conn):
    first, can_register = _registration_open(request, conn)
    token = request.cookies.get(COOKIE)
    user = auth.session_user(conn, token) if token else None
    return {
        "version": __version__,
        "user": user and {k: getattr(user, k) for k in ("username", "is_admin", "fy_start_month")},
        "first_run": first,
        "can_register": can_register,
        "has_legacy_data": first and legacy.available(request.app.state.settings.legacy_db),
    }


@router.post("/register", status_code=201)
def register(body: Credentials, request: Request, response: Response, conn: Conn):
    _same_site(request)
    path = request.app.state.settings.legacy_db
    with db.transaction(conn):
        first, allowed = _registration_open(request, conn)
        if not allowed:
            raise HTTPException(403, "Ask your administrator for an account.")
        uid = auth.create_user(conn, body.username, body.password, is_admin=first)
        migrated = legacy.migrate(conn, uid, path) if first and legacy.available(path) else 0
        token = auth.start_session(conn, uid)
    _set_cookie(request, response, token)
    return {"migrated": migrated}


@router.post("/login", status_code=204)
def login(body: Credentials, request: Request, response: Response, conn: Conn):
    _same_site(request)
    throttle: auth.Throttle = request.app.state.throttle
    key = (body.username.strip().lower(), request.client.host if request.client else "")
    if throttle.blocked(key):
        raise HTTPException(429, "Too many attempts. Try again in 15 minutes.")
    user = auth.login(conn, body.username, body.password)
    if not user:
        throttle.fail(key)
        raise HTTPException(401, "That username and password do not match.")
    throttle.clear(key)
    _set_cookie(request, response, auth.start_session(conn, user.id))


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, conn: Conn):
    _same_site(request)
    if token := request.cookies.get(COOKIE):
        auth.end_session(conn, token)
    response.delete_cookie(COOKIE)


class PasswordChange(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(max_length=200)


@router.post("/password", status_code=204)
def change_password(
    body: PasswordChange, request: Request, response: Response, user: SignedIn, conn: Conn
):
    auth.change_password(conn, user, body.current, body.new)
    _set_cookie(request, response, auth.start_session(conn, user.id))


@router.get("/users")
def users(_: Admin, conn: Conn):
    return db.rows(conn.execute("SELECT id, username, is_admin, created_at FROM users ORDER BY id"))


@router.post("/users", status_code=201)
def add_user(body: Credentials, _: Admin, conn: Conn):
    with db.transaction(conn):
        return {"id": auth.create_user(conn, body.username, body.password)}


class TokenIn(BaseModel):
    name: str
    can_write: bool = False


@router.get("/tokens")
def tokens(user: SignedIn, conn: Conn):
    return auth.list_tokens(conn, user.id)


@router.post("/tokens", status_code=201)
def add_token(body: TokenIn, user: SignedIn, conn: Conn):
    return auth.create_token(conn, user.id, body.name, body.can_write)


@router.delete("/tokens/{token_id}", status_code=204)
def delete_token(token_id: int, user: SignedIn, conn: Conn):
    auth.revoke_token(conn, user.id, token_id)


class SettingsIn(BaseModel):
    fy_start_month: int = Field(ge=1, le=12)


@router.put("/settings", status_code=204)
def save_settings(body: SettingsIn, user: Me, conn: Conn):
    conn.execute("UPDATE users SET fy_start_month = ? WHERE id = ?", (body.fy_start_month, user.id))


# --- Importing ----------------------------------------------------------------------------


class ImportOptions(BaseModel):
    account_id: int | None = None
    account_name: str | None = None
    layout: dict | None = None
    include: list[int] = []


@router.post("/imports")
def import_csv(
    user: Me,
    conn: Conn,
    files: Annotated[list[Upload], File()],
    options: Annotated[
        str, Form(description="JSON list with one object per file: account_id or account_name, "
                  "layout, include (line numbers to add despite a possible duplicate)")
    ] = "",
    dry_run: Annotated[bool, Form(description="Only report what would be imported")] = False,
):  # fmt: skip
    uploads = []
    for f in files[:50]:
        data = f.file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, f"{f.filename} is larger than 10 MB.")
        uploads.append((f.filename or "upload.csv", data))
    try:
        raw = json.loads(options) if options else [{} for _ in uploads]
        parsed = [importer.FileOptions(**ImportOptions(**o).model_dump()) for o in raw]
    except (ValueError, TypeError) as e:
        raise Invalid("The import options are not valid.") from e
    return (importer.preview if dry_run else importer.commit)(conn, user.id, uploads, parsed)


@router.get("/imports")
def imports(user: Me, conn: Conn):
    return {
        "imports": importer.history(conn, user.id),
        "accounts": importer.coverage(conn, user.id),
    }


@router.delete("/imports/{import_id}")
def undo_import(import_id: int, user: Me, conn: Conn):
    return {"removed": importer.undo(conn, user.id, import_id)}


class Name(BaseModel):
    name: str = Field(min_length=1, max_length=100)


@router.patch("/accounts/{account_id}", status_code=204)
def rename_account(account_id: int, body: Name, user: Me, conn: Conn):
    try:
        done = conn.execute(
            "UPDATE accounts SET name = ? WHERE id = ? AND user_id = ?",
            (body.name.strip(), account_id, user.id),
        ).rowcount
    except sqlite3.IntegrityError as e:
        raise Invalid("You already have an account with that name.") from e
    if not done:
        raise NotFound("No such account.")


# --- Transactions -------------------------------------------------------------------------


def filters(
    q: Annotated[str, Query(max_length=200)] = "",
    date_from: str | None = None,
    date_to: str | None = None,
    category: Annotated[str | None, Query(description="Category id, or 'none'")] = None,
    account_id: int | None = None,
    import_id: int | None = None,
    kind: Literal["income", "expense"] | None = None,
    min_amount: Annotated[int | None, Query(description="Cents, ignoring sign")] = None,
    max_amount: Annotated[int | None, Query(description="Cents, ignoring sign")] = None,
    counted_only: Annotated[bool, Query(description="Leave out transfers")] = False,
    deleted: bool = False,
) -> ledger.Filters:
    return ledger.Filters(
        q, date_from and check_date(date_from), date_to and check_date(date_to), category,
        account_id, import_id, kind, min_amount, max_amount, counted_only, deleted,
    )  # fmt: skip


Where = Annotated[ledger.Filters, Depends(filters)]


@router.get("/transactions")
def transactions(
    user: Me,
    conn: Conn,
    where: Where,
    sort: Literal["date", "amount", "description", "category"] = "date",
    descending: bool = True,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return ledger.search(conn, user.id, where, sort, descending, limit, offset)


@router.get("/transactions/export.csv")
def export(user: Me, request: Request, where: Where):
    # Validate before streaming starts, while an error can still be reported.
    where.where(user.id)

    def stream():
        # The request's own connection may be closed before the body is sent.
        conn = db.connect(request.app.state.settings.db_path)
        try:
            yield from ledger.export_csv(conn, user.id, where)
        finally:
            conn.close()

    name = f"budgie-{date.today().isoformat()}.csv"
    return StreamingResponse(
        stream(), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )  # fmt: skip


class Ids(BaseModel):
    ids: list[int]


class Categorise(Ids):
    category_id: int
    title: str | None = None


@router.post("/transactions/categorise")
def categorise(body: Categorise, user: Me, conn: Conn):
    with db.transaction(conn):
        n = ledger.categorise(conn, user.id, body.ids, body.category_id, body.title)
    return {"updated": n}


@router.post("/transactions/reset")
def reset(body: Ids, user: Me, conn: Conn):
    with db.transaction(conn):
        return {"updated": ledger.reset(conn, user.id, body.ids)}


@router.post("/transactions/delete")
def delete(body: Ids, user: Me, conn: Conn):
    with db.transaction(conn):
        return {"updated": ledger.delete(conn, user.id, body.ids)}


@router.post("/transactions/restore")
def restore(body: Ids, user: Me, conn: Conn):
    with db.transaction(conn):
        return {"updated": ledger.restore(conn, user.id, body.ids)}


class Note(BaseModel):
    note: str


@router.put("/transactions/{tx_id}/note", status_code=204)
def note(tx_id: int, body: Note, user: Me, conn: Conn):
    ledger.set_note(conn, user.id, tx_id, body.note)


# --- Categories and rules -----------------------------------------------------------------


@router.get("/categories")
def categories(user: Me, conn: Conn):
    return db.rows(
        conn.execute(
            "SELECT c.id, c.name, c.is_transfer, c.excluded, "
            "(SELECT COUNT(*) FROM transactions t WHERE t.user_id = c.user_id "
            " AND t.category_id = c.id AND t.deleted_at IS NULL) AS count "
            "FROM categories c WHERE c.user_id = ? ORDER BY c.name",
            (user.id,),
        )
    )


@router.post("/categories", status_code=201)
def add_category(body: Name, user: Me, conn: Conn):
    if not body.name.strip():
        raise Invalid("Enter a name.")
    try:
        cur = conn.execute(
            "INSERT INTO categories (user_id, name) VALUES (?, ?)", (user.id, body.name.strip())
        )
    except sqlite3.IntegrityError as e:
        raise Invalid("You already have a category with that name.") from e
    return {"id": cur.lastrowid}


class CategoryEdit(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    excluded: bool | None = None


@router.patch("/categories/{category_id}", status_code=204)
def edit_category(category_id: int, body: CategoryEdit, user: Me, conn: Conn):
    try:
        done = conn.execute(
            "UPDATE categories SET name = COALESCE(?, name), excluded = COALESCE(?, excluded) "
            "WHERE id = ? AND user_id = ?",
            (body.name and body.name.strip(), body.excluded, category_id, user.id),
        ).rowcount
    except sqlite3.IntegrityError as e:
        raise Invalid("You already have a category with that name.") from e
    if not done:
        raise NotFound("No such category.")


@router.delete("/categories/{category_id}", status_code=204)
def remove_category(category_id: int, user: Me, conn: Conn):
    with db.transaction(conn):
        rules.delete_category(conn, user.id, category_id)


class RuleIn(BaseModel):
    pattern: str
    title: str = ""
    category_id: int


@router.get("/rules")
def list_rules(user: Me, conn: Conn):
    return db.rows(
        conn.execute(
            "SELECT r.id, r.pattern, r.title, r.category_id, "
            "(SELECT COUNT(*) FROM transactions t WHERE t.rule_id = r.id AND t.is_manual = 0 "
            " AND t.deleted_at IS NULL) AS count "
            "FROM rules r WHERE r.user_id = ? ORDER BY r.title COLLATE NOCASE",
            (user.id,),
        )
    )


@router.get("/rules/preview")
def preview_rule(pattern: Annotated[str, Query(max_length=200)], user: Me, conn: Conn):
    return rules.preview(conn, user.id, pattern)


@router.post("/rules", status_code=201)
def add_rule(body: RuleIn, user: Me, conn: Conn):
    with db.transaction(conn):
        return rules.save(conn, user.id, body.pattern, body.title, body.category_id)


@router.put("/rules/{rule_id}")
def edit_rule(rule_id: int, body: RuleIn, user: Me, conn: Conn):
    with db.transaction(conn):
        return rules.save(conn, user.id, body.pattern, body.title, body.category_id, rule_id)


@router.delete("/rules/{rule_id}", status_code=204)
def remove_rule(rule_id: int, user: Me, conn: Conn):
    with db.transaction(conn):
        rules.delete_rule(conn, user.id, rule_id)


# --- Budgets and insight ------------------------------------------------------------------


class BudgetChange(BaseModel):
    category_id: int
    kind: Literal["income", "expense"] = "expense"
    amount: int = Field(ge=0, description="Cents; 0 removes the budget")


class BudgetIn(BaseModel):
    changes: list[BudgetChange]
    only_this_month: bool = False


@router.get("/budgets/{month}")
def budget(month: str, user: Me, conn: Conn):
    return analytics.budget_status(conn, user.id, month)


@router.patch("/budgets/{month}")
def save_budget(month: str, body: BudgetIn, user: Me, conn: Conn):
    """Applies from this month until the next saved change, unless only_this_month is set."""
    with db.transaction(conn):
        budgets.save(
            conn, user.id, month, [c.model_dump() for c in body.changes], body.only_this_month
        )
    return analytics.budget_status(conn, user.id, month)


@router.delete("/budgets/{month}", status_code=204)
def delete_budget(month: str, user: Me, conn: Conn):
    budgets.delete_version(conn, user.id, month)


@router.get("/overview")
def overview(user: Me, conn: Conn, month: str | None = None):
    return analytics.overview(conn, user.id, month)


@router.get("/trends")
def trends(first: str, last: str, user: Me, conn: Conn):
    return analytics.trends(conn, user.id, first, last)


@router.get("/merchants")
def top_merchants(
    date_from: str,
    date_to: str,
    user: Me,
    conn: Conn,
    category: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
):
    return analytics.merchants(
        conn, user.id, check_date(date_from), check_date(date_to), limit, category
    )


@router.get("/uncategorised")
def uncategorised(user: Me, conn: Conn):
    return analytics.uncategorised(conn, user.id)


@router.get("/recurring")
def recurring(user: Me, conn: Conn):
    return analytics.recurring(conn, user.id)


class Anchor(BaseModel):
    balance: int = Field(description="Cents")


@router.get("/balance-anchors")
def list_anchors(user: Me, conn: Conn):
    return budgets.anchors(conn, user.id)


@router.put("/balance-anchors/{day}", status_code=204)
def save_anchor(day: str, body: Anchor, user: Me, conn: Conn):
    """The total held across all accounts at the start of that month."""
    budgets.set_anchor(conn, user.id, check_date(day), body.balance)


@router.delete("/balance-anchors/{day}", status_code=204)
def delete_anchor(day: str, user: Me, conn: Conn):
    conn.execute("DELETE FROM balance_anchors WHERE user_id = ? AND date = ?", (user.id, day))
