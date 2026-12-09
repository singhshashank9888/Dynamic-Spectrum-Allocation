import time

from app.database.database import Database
from app.monitoring.wifi_scanner import AccessPoint

FEATURES = {
    "mean_power_db": -50.0, "std_power_db": 2.0, "max_power_db": -20.0, "noise_floor_db": -55.0,
    "peak_to_floor_db": 35.0, "spectral_flatness": 0.2, "occupied_ratio": 0.1, "num_peaks": 2.0,
}


def test_database_saves_spectrum_wifi_and_alerts(tmp_path):
    db = Database(tmp_path / "test.db")
    db.add_spectrum_record(FEATURES, 88e6, 108e6, risk=5.0)
    assert db.recent_features().shape == (1, 8)

    aps = [AccessPoint("Test", "aa:bb:cc:dd:ee:ff", 6, -45.0, "WPA2")]
    assert len(db.upsert_access_points(aps)) == 1
    assert db.upsert_access_points(aps) == []              # second scan: nothing new
    assert db.set_trusted("aa:bb:cc:dd:ee:ff") is True
    assert db.access_points()[0]["trusted"] == 1

    db.add_alert("wifi", "info", "Test alert")
    assert db.count_alerts() == 1
    db.close()


def test_alert_deduplication(tmp_path):
    db = Database(tmp_path / "d.db")
    assert db.add_alert("rf", "high", "same", dedupe_s=60) is not None
    assert db.add_alert("rf", "high", "same", dedupe_s=60) is None
    assert db.count_alerts() == 1
    db.close()


def test_training_data_excludes_anomalies_and_filters_by_band(tmp_path):
    db = Database(tmp_path / "t.db")
    db.add_spectrum_record(FEATURES, 88e6, 108e6)
    db.add_spectrum_record(FEATURES, 88e6, 108e6, is_anomaly=True)
    db.add_spectrum_record(FEATURES, 400e6, 410e6)
    assert db.recent_features(start_hz=88e6, stop_hz=108e6).shape[0] == 1
    assert db.recent_features(only_normal=False).shape[0] == 3
    db.close()


def test_prune_removes_old_rows(tmp_path):
    db = Database(tmp_path / "p.db")
    db.add_spectrum_record(FEATURES, 88e6, 108e6, ts=time.time() - 30 * 86400)
    db.add_spectrum_record(FEATURES, 88e6, 108e6)
    assert db.prune(max_age_days=7) == 1
    assert db.recent_features().shape[0] == 1
    db.close()


def test_old_database_is_upgraded(tmp_path):
    """A database made by an earlier version (no location/notes columns) must still open."""
    import sqlite3

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE access_points (bssid TEXT PRIMARY KEY, ssid TEXT, channel INTEGER, security TEXT, "
                 "best_signal_dbm REAL, first_seen REAL NOT NULL, last_seen REAL NOT NULL, "
                 "seen_count INTEGER NOT NULL DEFAULT 1, trusted INTEGER NOT NULL DEFAULT 0)")
    conn.execute("INSERT INTO access_points (bssid, ssid, first_seen, last_seen) VALUES ('aa:bb:cc:dd:ee:ff','Old',1,2)")
    conn.commit()
    conn.close()
    db = Database(path)
    assert db.get_access_point("aa:bb:cc:dd:ee:ff")["ssid"] == "Old"
    assert db.set_access_point_info("aa:bb:cc:dd:ee:ff", "Room 1", "kept") is True
    db.close()
