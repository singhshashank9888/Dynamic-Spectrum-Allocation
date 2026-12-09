"""
app/database/database.py
------------------------
SQLite storage for CogniShield (standard library only, no extra install).

Tables
  spectrum_records  one row per analysed sweep: the 8 spectrum features,
                    AI risk score and whether it was flagged.
  alerts            everything the system wants the user to see.
  access_points     every Wi-Fi BSSID ever seen (first/last seen, best signal,
                    trusted flag) so NEW access points can be detected.

The database lives in  <project root>/data/cognishield.db  by default.
It is safe to call from several threads (one connection + a lock).
"""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from app.monitoring.spectrum import FEATURE_NAMES
from app.paths import user_data_dir

logger = logging.getLogger(__name__)

DEFAULT_DB_PATH = user_data_dir() / "cognishield.db"   # writable in dev AND when installed

_FEATURE_COLS = ",\n    ".join(f"{name} REAL" for name in FEATURE_NAMES)

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS spectrum_records (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          REAL NOT NULL,
    start_hz    REAL,
    stop_hz     REAL,
    {_FEATURE_COLS},
    risk        REAL,
    is_anomaly  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_spectrum_ts ON spectrum_records(ts);

CREATE TABLE IF NOT EXISTS alerts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            REAL NOT NULL,
    source        TEXT NOT NULL,          -- 'rf' or 'wifi'
    severity      TEXT NOT NULL,          -- 'info' | 'medium' | 'high'
    message       TEXT NOT NULL,
    freq_hz       REAL,
    score         REAL,
    acknowledged  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_alerts_ts ON alerts(ts);

CREATE TABLE IF NOT EXISTS access_points (
    bssid            TEXT PRIMARY KEY,
    ssid             TEXT,
    channel          INTEGER,
    security         TEXT,
    best_signal_dbm  REAL,
    first_seen       REAL NOT NULL,
    last_seen        REAL NOT NULL,
    seen_count       INTEGER NOT NULL DEFAULT 1,
    trusted          INTEGER NOT NULL DEFAULT 0,
    location_note    TEXT,
    notes            TEXT
);

CREATE TABLE IF NOT EXISTS admin_accounts (
    username         TEXT PRIMARY KEY,
    salt             BLOB NOT NULL,
    pw_hash          BLOB NOT NULL,
    iterations       INTEGER NOT NULL,
    recovery_salt    BLOB,
    recovery_hash    BLOB,
    created_at       REAL NOT NULL,
    failed_attempts  INTEGER NOT NULL DEFAULT 0,
    locked_until     REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS audit_log (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      REAL NOT NULL,
    actor   TEXT,
    action  TEXT NOT NULL,
    detail  TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts);
"""


class Database:
    def __init__(self, path: Optional[Path | str] = None) -> None:
        self.path = Path(path) if path else DEFAULT_DB_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.executescript(SCHEMA)
            self._migrate()
            self._conn.commit()
        logger.info("Database ready: %s", self.path)

    def _migrate(self) -> None:
        """Upgrade databases created by older versions (adds the new columns)."""
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(access_points)")}
        for name in ("location_note", "notes"):
            if name not in cols:
                self._conn.execute(f"ALTER TABLE access_points ADD COLUMN {name} TEXT")

    # ------------------------------------------------------------------ #
    def _execute(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def _query(self, sql: str, params: Sequence[Any] = ()) -> List[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass

    # ------------------------------------------------------------------ #
    # spectrum records
    # ------------------------------------------------------------------ #
    def add_spectrum_record(
        self,
        features: Dict[str, float],
        start_hz: float,
        stop_hz: float,
        risk: Optional[float] = None,
        is_anomaly: bool = False,
        ts: Optional[float] = None,
    ) -> int:
        cols = ["ts", "start_hz", "stop_hz", *FEATURE_NAMES, "risk", "is_anomaly"]
        vals = [
            ts if ts is not None else time.time(),
            float(start_hz),
            float(stop_hz),
            *[float(features[n]) for n in FEATURE_NAMES],
            None if risk is None else float(risk),
            int(is_anomaly),
        ]
        sql = f"INSERT INTO spectrum_records ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"
        return int(self._execute(sql, vals).lastrowid)

    def recent_features(
        self,
        limit: int = 500,
        start_hz: Optional[float] = None,
        stop_hz: Optional[float] = None,
        only_normal: bool = True,
    ) -> np.ndarray:
        """
        Feature matrix (oldest first, columns = FEATURE_NAMES) for training the
        AI from history. Optionally limited to one band and to non-anomalous rows.
        """
        where, params = [], []
        if only_normal:
            where.append("is_anomaly = 0")
        if start_hz is not None and stop_hz is not None:
            where.append("ABS(start_hz - ?) < 1 AND ABS(stop_hz - ?) < 1")
            params += [start_hz, stop_hz]
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        rows = self._query(
            f"SELECT {','.join(FEATURE_NAMES)} FROM spectrum_records {clause} "
            "ORDER BY ts DESC LIMIT ?",
            [*params, int(limit)],
        )
        if not rows:
            return np.empty((0, len(FEATURE_NAMES)))
        return np.array([[r[n] for n in FEATURE_NAMES] for r in reversed(rows)], dtype=float)

    # ------------------------------------------------------------------ #
    # alerts
    # ------------------------------------------------------------------ #
    def add_alert(
        self,
        source: str,
        severity: str,
        message: str,
        freq_hz: Optional[float] = None,
        score: Optional[float] = None,
        dedupe_s: float = 0.0,
    ) -> Optional[int]:
        """Store an alert. With dedupe_s > 0, skip it if the same message was stored recently."""
        now = time.time()
        with self._lock:
            if dedupe_s > 0:
                dup = self._conn.execute(
                    "SELECT 1 FROM alerts WHERE source=? AND message=? AND ts>? LIMIT 1",
                    (source, message, now - dedupe_s),
                ).fetchone()
                if dup:
                    return None
            cur = self._conn.execute(
                "INSERT INTO alerts (ts, source, severity, message, freq_hz, score) "
                "VALUES (?,?,?,?,?,?)",
                (now, source, severity, message, freq_hz, score),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def recent_alerts(self, limit: int = 50) -> List[Dict[str, Any]]:
        rows = self._query("SELECT * FROM alerts ORDER BY ts DESC LIMIT ?", [int(limit)])
        return [dict(r) for r in rows]

    def count_alerts(self, since_ts: float = 0.0) -> int:
        row = self._query("SELECT COUNT(*) AS n FROM alerts WHERE ts >= ?", [since_ts])[0]
        return int(row["n"])

    def acknowledge_all_alerts(self) -> None:
        self._execute("UPDATE alerts SET acknowledged = 1 WHERE acknowledged = 0")

    # ------------------------------------------------------------------ #
    # Wi-Fi access points
    # ------------------------------------------------------------------ #
    def access_point_count(self) -> int:
        return int(self._query("SELECT COUNT(*) AS n FROM access_points")[0]["n"])

    def upsert_access_points(self, aps: Sequence[Any]) -> List[Dict[str, Any]]:
        """
        Record a scan. ``aps`` are objects with ssid, bssid, channel, signal_dbm
        and security (e.g. wifi_scanner.AccessPoint).
        Returns the access points that were never seen before.
        """
        now = time.time()
        new: List[Dict[str, Any]] = []
        with self._lock:
            for ap in aps:
                bssid = (ap.bssid or "").lower()
                if not bssid:
                    continue
                row = self._conn.execute(
                    "SELECT best_signal_dbm FROM access_points WHERE bssid = ?", (bssid,)
                ).fetchone()
                if row is None:
                    self._conn.execute(
                        "INSERT INTO access_points "
                        "(bssid, ssid, channel, security, best_signal_dbm, first_seen, last_seen) "
                        "VALUES (?,?,?,?,?,?,?)",
                        (bssid, ap.ssid, ap.channel, ap.security, ap.signal_dbm, now, now),
                    )
                    new.append(
                        {"bssid": bssid, "ssid": ap.ssid, "channel": ap.channel, "security": ap.security}
                    )
                else:
                    best = row["best_signal_dbm"]
                    if ap.signal_dbm is not None and (best is None or ap.signal_dbm > best):
                        best = ap.signal_dbm
                    self._conn.execute(
                        "UPDATE access_points SET last_seen=?, seen_count=seen_count+1, "
                        "best_signal_dbm=?, channel=COALESCE(?, channel), security=?, "
                        "ssid=CASE WHEN ?='<hidden>' THEN ssid ELSE ? END WHERE bssid=?",
                        (now, best, ap.channel, ap.security, ap.ssid, ap.ssid, bssid),
                    )
            self._conn.commit()
        return new

    def access_points(self) -> List[Dict[str, Any]]:
        return [dict(r) for r in self._query("SELECT * FROM access_points ORDER BY last_seen DESC")]

    def set_trusted(self, bssid: str, trusted: bool = True) -> bool:
        cur = self._execute(
            "UPDATE access_points SET trusted=? WHERE bssid=?",
            (int(trusted), bssid.lower()),
        )
        return cur.rowcount > 0

    # ------------------------------------------------------------------ #
    # maintenance
    # ------------------------------------------------------------------ #
    def prune(self, max_age_days: float = 7.0, alert_max_age_days: float = 60.0) -> int:
        """Delete old spectrum rows and very old alerts so the database stays small."""
        now = time.time()
        removed = self._execute(
            "DELETE FROM spectrum_records WHERE ts < ?", (now - max_age_days * 86400,)
        ).rowcount
        removed += self._execute(
            "DELETE FROM alerts WHERE ts < ?", (now - alert_max_age_days * 86400,)
        ).rowcount
        return removed

    # ------------------------------------------------------------------ #
    # device details (location / notes entered by the admin)
    # ------------------------------------------------------------------ #
    def get_access_point(self, bssid: str) -> Optional[Dict[str, Any]]:
        rows = self._query("SELECT * FROM access_points WHERE bssid = ?", [bssid.lower()])
        return dict(rows[0]) if rows else None

    def set_access_point_info(self, bssid: str, location_note: str, notes: str) -> bool:
        cur = self._execute(
            "UPDATE access_points SET location_note=?, notes=? WHERE bssid=?",
            (location_note.strip(), notes.strip(), bssid.lower()),
        )
        return cur.rowcount > 0

    # ------------------------------------------------------------------ #
    # admin accounts + audit log
    # ------------------------------------------------------------------ #
    def admin_count(self) -> int:
        return int(self._query("SELECT COUNT(*) AS n FROM admin_accounts")[0]["n"])

    def get_admin(self, username: str) -> Optional[Dict[str, Any]]:
        rows = self._query("SELECT * FROM admin_accounts WHERE username = ?", [username])
        return dict(rows[0]) if rows else None

    def create_admin(self, username: str, salt: bytes, pw_hash: bytes, iterations: int,
                     recovery_salt: bytes, recovery_hash: bytes) -> None:
        self._execute(
            "INSERT INTO admin_accounts (username, salt, pw_hash, iterations, recovery_salt, "
            "recovery_hash, created_at) VALUES (?,?,?,?,?,?,?)",
            (username, salt, pw_hash, iterations, recovery_salt, recovery_hash, time.time()),
        )

    _ADMIN_FIELDS = {"salt", "pw_hash", "iterations", "recovery_salt", "recovery_hash",
                     "failed_attempts", "locked_until"}

    def update_admin(self, username: str, **fields: Any) -> None:
        bad = set(fields) - self._ADMIN_FIELDS
        if bad or not fields:
            raise ValueError(f"Invalid admin fields: {sorted(bad)}")
        sets = ", ".join(f"{k}=?" for k in fields)
        self._execute(f"UPDATE admin_accounts SET {sets} WHERE username=?", [*fields.values(), username])

    def log_audit(self, actor: str, action: str, detail: str = "") -> None:
        self._execute("INSERT INTO audit_log (ts, actor, action, detail) VALUES (?,?,?,?)",
                      (time.time(), actor, action, detail))

    # ------------------------------------------------------------------ #
    # read-only paging for the admin viewer (table names are whitelisted)
    # ------------------------------------------------------------------ #
    _VIEW_SEARCH = {
        "alerts": ("message", "source", "severity"),
        "spectrum_records": (),
        "access_points": ("ssid", "bssid", "location_note", "notes"),
        "audit_log": ("actor", "action", "detail"),
    }
    _VIEW_ORDER = {"alerts": "ts DESC", "spectrum_records": "ts DESC",
                   "access_points": "last_seen DESC", "audit_log": "ts DESC"}

    def table_page(self, table: str, limit: int = 200, offset: int = 0, search: str = ""):
        """Returns (column names, rows, total matching rows)."""
        if table not in self._VIEW_SEARCH:
            raise ValueError(f"Table not viewable: {table}")
        cols = self._VIEW_SEARCH[table]
        where, params = "", []
        if search and cols:
            where = "WHERE " + " OR ".join(f"{c} LIKE ?" for c in cols)
            params = [f"%{search}%"] * len(cols)
        with self._lock:
            cur = self._conn.execute(
                f"SELECT * FROM {table} {where} ORDER BY {self._VIEW_ORDER[table]} LIMIT ? OFFSET ?",
                [*params, int(limit), int(offset)],
            )
            names = [d[0] for d in cur.description]
            rows = [tuple(r) for r in cur.fetchall()]
            total = int(self._conn.execute(f"SELECT COUNT(*) FROM {table} {where}", params).fetchone()[0])
        return names, rows, total
