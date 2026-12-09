"""
app/security/auth.py
--------------------
Admin accounts for CogniShield.

* The first start asks the main user to create the admin account.
* Every later start asks for the login before anything is shown.
* Passwords are never stored: only a salted PBKDF2-HMAC-SHA256 hash (240,000 rounds).
* 5 wrong attempts lock the login for 60 seconds. Every login, failure and
  change is written to the audit log (visible in the Admin tab).
* A one-time RECOVERY CODE is shown at setup. It is the only way to reset a
  forgotten password, so the admin must keep it somewhere safe.

This protects access to the application and its data views. It does not encrypt
the database file on disk (use Windows BitLocker / a standard user account for that).
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import time
from typing import Optional

from app.database.database import Database

ITERATIONS = 240_000
MIN_PASSWORD_LENGTH = 8
MAX_FAILED = 5
LOCK_SECONDS = 60
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


class AuthError(Exception):
    """A problem the user should read (bad password, locked, ...)."""


class Session:
    """Who is signed in right now (used for the audit log)."""
    user: Optional[str] = None

    @classmethod
    def start(cls, username: str) -> None:
        cls.user = username

    @classmethod
    def end(cls) -> None:
        cls.user = None

    @classmethod
    def actor(cls) -> str:
        return cls.user or "system"


def _hash(secret: str, salt: bytes, iterations: int = ITERATIONS) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt, iterations)


def _normalize_code(code: str) -> str:
    return re.sub(r"[^0-9A-Fa-f]", "", code).upper()


def _new_recovery_code() -> str:
    raw = secrets.token_hex(10).upper()               # 80 bits
    return "-".join(raw[i:i + 4] for i in range(0, len(raw), 4))


class AuthManager:
    def __init__(self, database: Database) -> None:
        self.db = database

    # ------------------------------------------------------------------ #
    def has_admin(self) -> bool:
        return self.db.admin_count() > 0

    @staticmethod
    def validate_username(username: str) -> str:
        username = username.strip()
        if not _USERNAME_RE.match(username):
            raise AuthError("Username must be 3-32 characters: letters, numbers, . _ -")
        return username.lower()

    @staticmethod
    def validate_password(password: str, username: str = "") -> None:
        if len(password) < MIN_PASSWORD_LENGTH:
            raise AuthError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
        if not (re.search(r"[A-Za-z]", password) and re.search(r"\d", password)):
            raise AuthError("Password needs at least one letter and one number.")
        if username and password.lower() == username.lower():
            raise AuthError("Password must not be the same as the username.")

    # ------------------------------------------------------------------ #
    def create_admin(self, username: str, password: str) -> str:
        """Create the first admin. Returns the one-time recovery code."""
        if self.has_admin():
            raise AuthError("An admin account already exists.")
        user = self.validate_username(username)
        self.validate_password(password, user)
        code = _new_recovery_code()
        salt, rsalt = os.urandom(16), os.urandom(16)
        self.db.create_admin(user, salt, _hash(password, salt), ITERATIONS,
                             rsalt, _hash(_normalize_code(code), rsalt))
        self.db.log_audit(user, "account.created", "first admin account")
        return code

    def _locked_message(self, rec: dict) -> Optional[str]:
        remaining = rec["locked_until"] - time.time()
        return f"Too many failed attempts. Try again in {int(remaining) + 1} seconds." if remaining > 0 else None

    def _register_failure(self, user: str, rec: Optional[dict], action: str) -> None:
        if rec:
            failed = rec["failed_attempts"] + 1
            if failed >= MAX_FAILED:
                self.db.update_admin(user, failed_attempts=0, locked_until=time.time() + LOCK_SECONDS)
            else:
                self.db.update_admin(user, failed_attempts=failed)
        self.db.log_audit(user or "?", action, "wrong credentials")

    def login(self, username: str, password: str) -> bool:
        user = username.strip().lower()
        rec = self.db.get_admin(user)
        if rec:
            message = self._locked_message(rec)
            if message:
                raise AuthError(message)
            ok = hmac.compare_digest(_hash(password, rec["salt"], rec["iterations"]), rec["pw_hash"])
        else:
            _hash(password, b"\0" * 16)               # same time for unknown users
            ok = False
        if ok:
            self.db.update_admin(user, failed_attempts=0, locked_until=0)
            Session.start(user)
            self.db.log_audit(user, "login.success")
            return True
        self._register_failure(user, rec, "login.failure")
        return False

    def change_password(self, username: str, old_password: str, new_password: str) -> None:
        user = username.strip().lower()
        rec = self.db.get_admin(user)
        if not rec or not hmac.compare_digest(_hash(old_password, rec["salt"], rec["iterations"]), rec["pw_hash"]):
            raise AuthError("The current password is not correct.")
        self.validate_password(new_password, user)
        salt = os.urandom(16)
        self.db.update_admin(user, salt=salt, pw_hash=_hash(new_password, salt), iterations=ITERATIONS)
        self.db.log_audit(user, "password.changed")

    def reset_with_recovery(self, username: str, recovery_code: str, new_password: str) -> str:
        """Forgot-password path. Returns a NEW recovery code (the old one is used up)."""
        user = username.strip().lower()
        rec = self.db.get_admin(user)
        if rec:
            message = self._locked_message(rec)
            if message:
                raise AuthError(message)
        ok = bool(rec and rec["recovery_hash"]) and hmac.compare_digest(
            _hash(_normalize_code(recovery_code), rec["recovery_salt"], rec["iterations"]), rec["recovery_hash"]
        )
        if not ok:
            self._register_failure(user, rec, "recovery.failure")
            raise AuthError("Username or recovery code is not correct.")
        self.validate_password(new_password, user)
        salt, rsalt, code = os.urandom(16), os.urandom(16), _new_recovery_code()
        self.db.update_admin(
            user, salt=salt, pw_hash=_hash(new_password, salt), iterations=ITERATIONS,
            recovery_salt=rsalt, recovery_hash=_hash(_normalize_code(code), rsalt),
            failed_attempts=0, locked_until=0,
        )
        self.db.log_audit(user, "password.reset", "via recovery code")
        return code
