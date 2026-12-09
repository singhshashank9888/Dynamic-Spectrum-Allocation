"""End-to-end GUI test in simulation mode (offscreen)."""
import time

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")

from PySide6.QtWidgets import QApplication

from app.database.database import Database
from app.ui.dashboard import Dashboard


def wait_until(app, condition, timeout=40.0):
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    return False


def test_dashboard_learns_detects_and_explains(tmp_path):
    app = QApplication.instance() or QApplication([])
    db = Database(tmp_path / "ui.db")
    dash = Dashboard(database=db)
    dash.show()
    rf = dash.rf

    rf.sim_check.setChecked(True)
    rf.start_spin.setValue(99.0)
    rf.stop_spin.setValue(102.0)
    rf.start()

    assert wait_until(app, lambda: rf._baseline.ready), "baseline never finished learning"
    assert db.count_alerts() == 0                           # normal sweeps must stay quiet

    rf._select_at(100.3)                                    # click a known station
    assert wait_until(app, lambda: "known signal" in rf.verdict_label.text())

    rf.anomaly_check.setChecked(True)                       # a rogue carrier appears
    assert wait_until(app, lambda: db.count_alerts() > 0), "no alert for the rogue signal"
    assert any("101.7" in a["message"] or "anomaly" in a["message"].lower()
               for a in db.recent_alerts(10))

    rf._select_at(101.7)
    assert wait_until(app, lambda: "NEW" in rf.verdict_label.text())
    assert wait_until(app, lambda: dash.alert_list.count() > 0)

    rf.stop()
    assert db.recent_features().shape[0] > 0                # sweeps were stored
    dash.shutdown()
