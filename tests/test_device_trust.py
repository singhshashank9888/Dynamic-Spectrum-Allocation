from app.database.database import Database
from app.monitoring.wifi_scanner import AccessPoint
from app.security.device_trust import DeviceTrustManager


def test_device_trust_allow_list(tmp_path):
    db = Database(tmp_path / "trust.db")
    db.upsert_access_points([
        AccessPoint("LabWiFi", "aa:bb:cc:dd:ee:ff", 1, -50.0, "WPA2")
    ])
    manager = DeviceTrustManager(db)

    assert manager.check_device("aa:bb:cc:dd:ee:ff")["trust"] == "untrusted"
    assert manager.set_trusted("AA-BB-CC-DD-EE-FF") is True
    assert manager.check_device("aa:bb:cc:dd:ee:ff")["trust"] == "trusted"
    assert manager.check_device("00:11:22:33:44:55")["trust"] == "unknown"
    db.close()
