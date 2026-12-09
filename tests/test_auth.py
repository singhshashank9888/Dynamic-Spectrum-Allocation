import time

import pytest

from app.database.database import Database
from app.security.auth import AuthError, AuthManager, MAX_FAILED, Session


@pytest.fixture
def auth(tmp_path):
    db = Database(tmp_path / "auth.db")
    yield AuthManager(db)
    Session.end()
    db.close()


def test_first_run_creates_admin_and_login_works(auth):
    assert not auth.has_admin()
    code = auth.create_admin("Admin", "Strong-pass-1")
    assert auth.has_admin() and len(code.replace("-", "")) == 20
    assert auth.login("admin", "Strong-pass-1") and Session.user == "admin"      # username not case sensitive
    assert not auth.login("admin", "wrong-pass-1")


def test_password_is_not_stored_in_plain_text(auth):
    auth.create_admin("admin", "Strong-pass-1")
    rec = auth.db.get_admin("admin")
    assert b"Strong-pass-1" not in rec["pw_hash"] and len(rec["pw_hash"]) == 32 and rec["iterations"] >= 200_000


def test_second_admin_and_weak_passwords_are_refused(auth):
    for weak in ("short1", "onlyletters", "12345678"):
        with pytest.raises(AuthError):
            auth.create_admin("admin", weak)
    auth.create_admin("admin", "Strong-pass-1")
    with pytest.raises(AuthError):
        auth.create_admin("other", "Strong-pass-1")


def test_lockout_after_repeated_failures(auth):
    auth.create_admin("admin", "Strong-pass-1")
    for _ in range(MAX_FAILED):
        assert not auth.login("admin", "bad-pass-123")
    with pytest.raises(AuthError, match="Too many"):
        auth.login("admin", "Strong-pass-1")                 # even the right password is refused while locked
    auth.db.update_admin("admin", locked_until=time.time() - 1)
    assert auth.login("admin", "Strong-pass-1")


def test_change_password_and_audit_log(auth):
    auth.create_admin("admin", "Strong-pass-1")
    auth.login("admin", "Strong-pass-1")
    with pytest.raises(AuthError):
        auth.change_password("admin", "wrong-old-1", "New-pass-2024")
    auth.change_password("admin", "Strong-pass-1", "New-pass-2024")
    assert not auth.login("admin", "Strong-pass-1") and auth.login("admin", "New-pass-2024")
    actions = [r[3] for r in auth.db.table_page("audit_log")[1]]
    assert {"account.created", "login.success", "login.failure", "password.changed"} <= set(actions)


def test_recovery_code_resets_password_once(auth):
    code = auth.create_admin("admin", "Strong-pass-1")
    with pytest.raises(AuthError):
        auth.reset_with_recovery("admin", "0000-0000-0000-0000-0000", "Another-pass-9")
    new_code = auth.reset_with_recovery("admin", code.lower().replace("-", " "), "Another-pass-9")
    assert auth.login("admin", "Another-pass-9") and new_code != code
    with pytest.raises(AuthError):                            # the old code is used up
        auth.reset_with_recovery("admin", code, "Third-pass-77")
