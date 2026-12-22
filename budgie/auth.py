import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from . import db
from .errors import Invalid, NotFound

SESSION_DAYS = 30
TOKEN_PREFIX = "budgie_"
_N, _R, _P = 2**15, 8, 3


@dataclass(frozen=True)
class User:
    id: int
    username: str
    is_admin: bool
    fy_start_month: int
    can_write: bool = True
    via_token: bool = False


def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=128 * 1024 * 1024, dklen=32
    )


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt${salt.hex()}${_scrypt(password, salt).hex()}"


def verify_password(password: str, stored: str) -> bool:
    _, salt, digest = stored.split("$")
    return hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)), bytes.fromhex(digest))


# Checked when the username is unknown, so response time does not reveal who has an account.
_DUMMY_HASH = f"scrypt${'00' * 16}${'00' * 32}"


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _user(row, **extra) -> User:
    return User(row["id"], row["username"], bool(row["is_admin"]), row["fy_start_month"], **extra)


def check_password_rules(password: str) -> None:
    if len(password) < 10:
        raise Invalid("Use a password of at least 10 characters.")
    if len(password) > 200:
        raise Invalid("That password is too long.")


def create_user(conn, username: str, password: str, is_admin: bool = False) -> int:
    username = username.strip()
    if not 1 <= len(username) <= 100:
        raise Invalid("Enter a username.")
    check_password_rules(password)
    if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
        raise Invalid("That username is taken.")
    uid = conn.execute(
        "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, ?, ?)",
        (username, hash_password(password), int(is_admin), db.now()),
    ).lastrowid
    conn.execute(
        "INSERT INTO categories (user_id, name, is_transfer) VALUES (?, 'Transfers', 1)", (uid,)
    )
    return uid


def login(conn, username: str, password: str) -> User | None:
    row = conn.execute("SELECT * FROM users WHERE username = ?", (username.strip(),)).fetchone()
    ok = verify_password(password[:200], row["password_hash"] if row else _DUMMY_HASH)
    return _user(row) if row and ok else None


def start_session(conn, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    expires = (datetime.now(UTC) + timedelta(days=SESSION_DAYS)).isoformat(timespec="seconds")
    conn.execute("DELETE FROM sessions WHERE expires_at < ?", (db.now(),))
    conn.execute("INSERT INTO sessions VALUES (?, ?, ?)", (_digest(token), user_id, expires))
    return token


def end_session(conn, token: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_digest(token),))


def session_user(conn, token: str) -> User | None:
    row = conn.execute(
        "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id "
        "WHERE s.token_hash = ? AND s.expires_at > ?",
        (_digest(token), db.now()),
    ).fetchone()
    return _user(row) if row else None


def change_password(conn, user: User, current: str, new: str) -> None:
    """Changes the password and signs out every session. API tokens keep working."""
    if not login(conn, user.username, current):
        raise Invalid("Your current password is not right.")
    check_password_rules(new)
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(new), user.id))
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user.id,))


def create_token(conn, user_id: int, name: str, can_write: bool) -> dict:
    name = name.strip()
    if not 1 <= len(name) <= 100:
        raise Invalid("Give the token a name.")
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    tid = conn.execute(
        "INSERT INTO api_tokens (user_id, name, token_hash, hint, can_write, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, name, _digest(token), token[-4:], int(can_write), db.now()),
    ).lastrowid
    return {"id": tid, "token": token}


def list_tokens(conn, user_id: int) -> list[dict]:
    return db.rows(
        conn.execute(
            "SELECT id, name, hint, can_write, created_at, last_used_at FROM api_tokens "
            "WHERE user_id = ? ORDER BY id DESC",
            (user_id,),
        )
    )


def revoke_token(conn, user_id: int, token_id: int) -> None:
    if not conn.execute(
        "DELETE FROM api_tokens WHERE id = ? AND user_id = ?", (token_id, user_id)
    ).rowcount:
        raise NotFound("No such token.")


def token_user(conn, authorization: str | None) -> User | None:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token.startswith(TOKEN_PREFIX):
        return None
    row = conn.execute(
        "SELECT u.*, t.id AS token_id, t.can_write, t.last_used_at "
        "FROM api_tokens t JOIN users u ON u.id = t.user_id WHERE t.token_hash = ?",
        (_digest(token.strip()),),
    ).fetchone()
    if not row:
        return None
    # Minute resolution is plenty, and avoids a write on every request.
    stamp = db.now()
    if (row["last_used_at"] or "")[:16] != stamp[:16]:
        conn.execute(
            "UPDATE api_tokens SET last_used_at = ? WHERE id = ?", (stamp, row["token_id"])
        )
    return _user(row, can_write=bool(row["can_write"]), via_token=True)


class Throttle:
    """Slows password guessing: five failures lock that username + address for a while."""

    def __init__(self, limit: int = 5, window: float = 900):
        self.limit, self.window = limit, window
        self._failures: dict[tuple, list[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def blocked(self, key: tuple) -> bool:
        cutoff = time.monotonic() - self.window
        with self._lock:
            for k in [k for k, v in self._failures.items() if v[-1] < cutoff]:
                del self._failures[k]
            return len([t for t in self._failures.get(key, []) if t >= cutoff]) >= self.limit

    def fail(self, key: tuple) -> None:
        with self._lock:
            self._failures[key].append(time.monotonic())

    def clear(self, key: tuple) -> None:
        with self._lock:
            self._failures.pop(key, None)
