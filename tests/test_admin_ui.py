"""Admin panel, device details window and login screens (offscreen)."""
import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QDialog

from app.database.database import Database
from app.monitoring.wifi_scanner import AccessPoint
from app.security.auth import AuthManager, Session
from app.security.device_info import device_id, estimate_distance_m, is_randomized_mac, signal_quality
from app.security.device_trust import DeviceTrustManager
from app.ui.admin_panel import AdminPanel
from app.ui.device_dialog import DeviceDetailsDialog
from app.ui.login_dialog import LoginDialog, SetupDialog

FEATURES = {"mean_power_db": -50.0, "std_power_db": 2.0, "max_power_db": -20.0, "noise_floor_db": -55.0,
            "peak_to_floor_db": 35.0, "spectral_flatness": 0.2, "occupied_ratio": 0.1, "num_peaks": 2.0}


@pytest.fixture
def env(tmp_path):
    app = QApplication.instance() or QApplication([])
    db = Database(tmp_path / "ui.db")
    yield app, db, AuthManager(db)
    Session.end()
    db.close()


def test_device_info_helpers():
    assert device_id("AA:BB:CC:DD:EE:FF") == device_id("aa:bb:cc:dd:ee:ff")
    assert device_id("aa:bb:cc:dd:ee:ff").startswith("CS-") and len(device_id("aa:bb:cc:dd:ee:ff")) == 12
    assert is_randomized_mac("02:00:00:00:00:01") and not is_randomized_mac("00:11:22:33:44:55")
    assert signal_quality(-45) == "excellent" and signal_quality(-80) == "weak" and signal_quality(None) == "unknown"
    assert estimate_distance_m(-40) == 1.0 and estimate_distance_m(-70) > estimate_distance_m(-50)


def test_device_dialog_trust_location_and_audit(env):
    app, db, auth = env
    ap = AccessPoint("Lab", "aa:bb:cc:dd:ee:ff", 6, -52.0, "WPA2")
    db.upsert_access_points([ap])
    Session.start("admin")
    dialog = DeviceDetailsDialog(db, DeviceTrustManager(db), ap)
    changes = []
    dialog.changed.connect(lambda: changes.append(1))

    assert "NOT TRUSTED" in dialog.trust_label.text()
    dialog._toggle_trust()
    assert "TRUSTED" in dialog.trust_label.text() and "NOT" not in dialog.trust_label.text()
    dialog.location_edit.setText("Lab room 2")
    dialog.notes_edit.setPlainText("owner: IT")
    dialog._save()

    rec = db.get_access_point("aa:bb:cc:dd:ee:ff")
    assert rec["trusted"] == 1 and rec["location_note"] == "Lab room 2" and rec["notes"] == "owner: IT"
    assert len(changes) == 2
    audit = db.table_page("audit_log")[1]
    assert {"wifi.trust", "wifi.note"} <= {r[3] for r in audit} and audit[0][2] == "admin"


def test_admin_panel_shows_database_content(env):
    app, db, auth = env
    db.add_alert("rf", "high", "Rogue signal at 101.7 MHz")
    db.add_spectrum_record(FEATURES, 88e6, 108e6, risk=3.0)
    db.upsert_access_points([AccessPoint("Lab", "aa:bb:cc:dd:ee:ff", 6, -52.0, "WPA2")])
    auth.create_admin("admin", "Strong-pass-1")
    auth.login("admin", "Strong-pass-1")
    panel = AdminPanel(db, auth)
    panel.show()
    for name, page in panel.pages.items():
        page.load()
        assert page.grid.rowCount() >= 1, name
    alerts = panel.pages["Alerts"]
    alerts.search.setText("rogue")
    alerts._reset_and_load()
    assert alerts.grid.rowCount() == 1
    alerts.search.setText("nothing-matches-this")
    alerts._reset_and_load()
    assert alerts.grid.rowCount() == 0
    assert "admin" in panel.account.who.text()


def test_database_view_refuses_unknown_tables(env):
    _, db, _ = env
    with pytest.raises(ValueError):
        db.table_page("admin_accounts")                       # password hashes can never be browsed


def test_setup_and_login_dialogs(env):
    app, db, auth = env
    setup = SetupDialog(auth)
    setup.user_edit.setText("boss")
    setup.pw_edit.setText("Strong-pass-1")
    setup.pw2_edit.setText("different-1")
    setup._create()
    assert "not the same" in setup.error.text() and not auth.has_admin()
    auth.create_admin("boss", "Strong-pass-1")
    login = LoginDialog(auth)
    login.user_edit.setText("boss")
    login.pw_edit.setText("wrong-pass-1")
    login._login()
    assert "Wrong username or password" in login.error.text()
    login.pw_edit.setText("Strong-pass-1")
    login._login()
    assert login.result() == QDialog.Accepted and Session.user == "boss"


def test_main_window_builds_with_both_tabs(env):
    app, db, auth = env
    auth.create_admin("admin", "Strong-pass-1")
    auth.login("admin", "Strong-pass-1")
    from app.ui.main_window import CogniShieldWindow

    window = CogniShieldWindow(db, auth)
    window.show()
    assert window.tabs.count() == 2 and "admin" in window.user_label.text()
    window.dashboard.shutdown()
