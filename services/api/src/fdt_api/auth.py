"""Accounts, Argon2id password hashing, opaque session tokens, login throttling.

* Tokens: 256-bit random, only ``sha256(token)`` is stored. Idle + absolute expiry; revoke one / revoke all.
* Login failures are counted per (username) and per (remote address) in the DB, whether or not the account exists, and
  the response (status, body, work done) is identical for unknown user / wrong password / locked account, so the
  endpoint does not reveal which usernames exist.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from .config import Settings
from .db import Database

ROLES = ("admin", "clinician", "viewer")
_USERNAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]{2,63}$")
_COMMON = {
    "password", "passw0rd", "letmein", "qwerty", "qwertyuiop", "iloveyou", "admin", "administrator", "welcome",
    "changeme", "changeit", "abc123", "monkey", "dragon", "football", "baseball", "master", "login", "princess",
    "sunshine", "trustno1", "123456", "12345678", "123456789", "1234567890", "111111", "000000", "asdfgh", "zxcvbn",
    "clinician", "doctor", "hospital", "patient", "secret", "default", "test", "demo",
}
_hasher = PasswordHasher()  # argon2-cffi defaults = RFC 9106 low-memory profile, Argon2id
_DUMMY_HASH: Optional[str] = None


class AuthError(Exception):
    pass


class PasswordPolicyError(AuthError):
    pass


class LoginFailed(AuthError):
    """Generic: unknown user, wrong password or disabled account."""


class LoginLocked(AuthError):
    def __init__(self, retry_after: int):
        super().__init__("too many failed attempts")
        self.retry_after = retry_after


@dataclass
class Principal:
    user_id: str
    username: str
    role: str
    session_id: Optional[str] = None

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def can_write(self) -> bool:
        return self.role in ("admin", "clinician")


def check_password_policy(password: str, username: str = "") -> None:
    if len(password) < 12:
        raise PasswordPolicyError("password must be at least 12 characters long")
    if len(password) > 256:
        raise PasswordPolicyError("password must be at most 256 characters long")
    low = password.lower()
    stripped = re.sub(r"[^a-z]", "", low)
    if low in _COMMON or stripped in _COMMON or (stripped and any(c == stripped for c in _COMMON)):
        raise PasswordPolicyError("password is on the list of trivially guessable passwords")
    if username and username.lower() in low and len(low) < len(username) + 8:
        raise PasswordPolicyError("password must not be (essentially) the username")
    if len(set(password)) < 5:
        raise PasswordPolicyError("password uses too few distinct characters")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored: str, password: str) -> bool:
    try:
        return _hasher.verify(stored, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def _dummy_hash() -> str:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = _hasher.hash("fdt-timing-equalisation-" + secrets.token_hex(8))
    return _DUMMY_HASH


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class AuthService:
    def __init__(self, db: Database, settings: Settings):
        self.db, self.st = db, settings

    # ------------------------------------------------------------------ users
    def create_user(self, username: str, password: str, role: str = "clinician") -> str:
        if role not in ROLES:
            raise AuthError(f"role must be one of {ROLES}")
        if not _USERNAME.match(username or ""):
            raise AuthError("username must be 3-64 characters: letters, digits, . _ @ - (starting with a letter or digit)")
        check_password_policy(password, username)
        uid = str(uuid.uuid4())
        h = hash_password(password)
        with self.db.tx() as c:
            if c.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
                raise AuthError("username already exists")
            c.execute("INSERT INTO users(id,username,password_hash,role,created_at,password_changed_at) VALUES(?,?,?,?,?,?)",
                      (uid, username, h, role, _now_iso(), _now_iso()))
        return uid

    def get_user(self, user_id: str) -> Optional[dict]:
        r = self.db.one("SELECT * FROM users WHERE id=?", (user_id,))
        return dict(r) if r else None

    def user_by_name(self, username: str) -> Optional[dict]:
        r = self.db.one("SELECT * FROM users WHERE username=?", (username,))
        return dict(r) if r else None

    def list_users(self) -> list[dict]:
        return [{k: r[k] for k in ("id", "username", "role", "disabled", "created_at")}
                for r in self.db.all("SELECT * FROM users ORDER BY username")]

    def count_users(self) -> int:
        return int(self.db.one("SELECT COUNT(*) n FROM users")["n"])

    def set_role(self, username: str, role: str) -> None:
        if role not in ROLES:
            raise AuthError(f"role must be one of {ROLES}")
        u = self.user_by_name(username)
        if not u:
            raise AuthError("no such user")
        with self.db.tx() as c:
            c.execute("UPDATE users SET role=? WHERE id=?", (role, u["id"]))
            c.execute("UPDATE sessions SET revoked=1 WHERE user_id=?", (u["id"],))  # role change: re-authenticate

    def set_disabled(self, username: str, disabled: bool) -> None:
        u = self.user_by_name(username)
        if not u:
            raise AuthError("no such user")
        with self.db.tx() as c:
            c.execute("UPDATE users SET disabled=? WHERE id=?", (1 if disabled else 0, u["id"]))
            if disabled:
                c.execute("UPDATE sessions SET revoked=1 WHERE user_id=?", (u["id"],))

    def reset_password(self, username: str, new_password: str) -> None:
        u = self.user_by_name(username)
        if not u:
            raise AuthError("no such user")
        check_password_policy(new_password, u["username"])
        with self.db.tx() as c:
            c.execute("UPDATE users SET password_hash=?, password_changed_at=? WHERE id=?",
                      (hash_password(new_password), _now_iso(), u["id"]))
            c.execute("UPDATE sessions SET revoked=1 WHERE user_id=?", (u["id"],))

    def change_password(self, user_id: str, current: str, new: str) -> None:
        u = self.get_user(user_id)
        if not u or not verify_password(u["password_hash"], current):
            raise LoginFailed("current password is incorrect")
        check_password_policy(new, u["username"])
        with self.db.tx() as c:
            c.execute("UPDATE users SET password_hash=?, password_changed_at=? WHERE id=?",
                      (hash_password(new), _now_iso(), user_id))
            c.execute("UPDATE sessions SET revoked=1 WHERE user_id=?", (user_id,))  # revoke ALL sessions

    def bootstrap_admin(self) -> Optional[str]:
        """Create the first admin from FDT_BOOTSTRAP_ADMIN_USER / _PASSWORD(_FILE) iff there are no users yet."""
        if self.count_users() > 0 or not self.st.bootstrap_admin_user:
            return None
        pw = self.st.bootstrap_admin_password()
        if not pw:
            return None
        return self.create_user(self.st.bootstrap_admin_user, pw, "admin")

    def demo_principal(self) -> Principal:
        """auth_mode=disabled: every request acts as this single built-in clinician account (no password login possible)."""
        u = self.user_by_name("demo")
        if u is None:
            uid = str(uuid.uuid4())
            with self.db.tx() as c:
                if not c.execute("SELECT 1 FROM users WHERE username='demo'").fetchone():
                    c.execute("INSERT INTO users(id,username,password_hash,role,disabled,created_at,password_changed_at) "
                              "VALUES(?,?,?,?,1,?,?)", (uid, "demo", "!disabled", "clinician", _now_iso(), _now_iso()))
            u = self.user_by_name("demo")
        return Principal(u["id"], "demo", "clinician", None)

    # ------------------------------------------------------------------ login throttling
    def _keys(self, username: str, remote: Optional[str]) -> tuple[str, str]:
        return ("u:" + hashlib.sha256(username.strip().lower().encode()).hexdigest(), "ip:" + (remote or "?"))

    def _lock_state(self, key: str, limit: int) -> int:
        """Seconds until the key is allowed again (0 = not locked)."""
        now = time.time()
        rows = self.db.all("SELECT ts FROM login_attempts WHERE key=? AND ts>? ORDER BY ts", (key, now - self.st.login_window_s))
        if len(rows) >= limit:
            # locked until the (len-limit+1)-th oldest failure leaves the window
            pivot = rows[len(rows) - limit]["ts"]
            return max(1, int(pivot + self.st.login_window_s - now) + 1)
        return 0

    def _record_failure(self, key: str) -> None:
        self.db.run("INSERT INTO login_attempts(key,ts) VALUES(?,?)", (key, time.time()))
        self.db.run("DELETE FROM login_attempts WHERE ts<?", (time.time() - 2 * self.st.login_window_s,))

    # ------------------------------------------------------------------ login / sessions
    def login(self, username: str, password: str, remote: Optional[str] = None) -> tuple[str, float, Principal]:
        ukey, ikey = self._keys(username or "", remote)
        wait = max(self._lock_state(ukey, self.st.login_max_failures),
                   self._lock_state(ikey, self.st.login_ip_max_failures))
        if wait:
            _ = verify_password(_dummy_hash(), password or "")  # same work as a real attempt
            raise LoginLocked(wait)
        u = self.user_by_name((username or "")[:128])
        ok = False
        if u is None or u["disabled"]:
            verify_password(_dummy_hash(), password or "")
        else:
            ok = verify_password(u["password_hash"], password or "")
        if not ok:
            self._record_failure(ukey)
            self._record_failure(ikey)
            raise LoginFailed("invalid username or password")
        self.db.run("DELETE FROM login_attempts WHERE key=?", (ukey,))
        token = "fdt_" + secrets.token_urlsafe(32)
        now = time.time()
        abs_exp = now + self.st.session_max_hours * 3600
        sid = str(uuid.uuid4())
        self.db.run("INSERT INTO sessions(id,token_hash,user_id,created_at,last_seen,idle_expires,abs_expires,remote) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    (sid, token_hash(token), u["id"], now, now, min(abs_exp, now + self.st.session_idle_min * 60), abs_exp, remote))
        self.db.run("DELETE FROM sessions WHERE abs_expires<? OR (revoked=1 AND last_seen<?)", (now, now - 86400))
        return token, min(abs_exp, now + self.st.session_idle_min * 60), Principal(u["id"], u["username"], u["role"], sid)

    def principal_for_token(self, token: str) -> Optional[Principal]:
        if not token or len(token) > 512:
            return None
        th = token_hash(token)
        r = self.db.one("SELECT s.*, u.username, u.role, u.disabled FROM sessions s JOIN users u ON u.id=s.user_id "
                        "WHERE s.token_hash=?", (th,))
        if r is None or not hmac.compare_digest(r["token_hash"], th):
            return None
        now = time.time()
        if r["revoked"] or r["disabled"] or now > r["idle_expires"] or now > r["abs_expires"]:
            return None
        if now - r["last_seen"] > 15:  # sliding idle window; throttle the write
            self.db.run("UPDATE sessions SET last_seen=?, idle_expires=? WHERE id=?",
                        (now, min(r["abs_expires"], now + self.st.session_idle_min * 60), r["id"]))
        return Principal(r["user_id"], r["username"], r["role"], r["id"])

    def revoke_session(self, session_id: str) -> None:
        self.db.run("UPDATE sessions SET revoked=1 WHERE id=?", (session_id,))

    def revoke_all(self, user_id: str) -> int:
        return self.db.run("UPDATE sessions SET revoked=1 WHERE user_id=? AND revoked=0", (user_id,))
