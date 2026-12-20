"""RF monitor screen: live FM band scan, spectrum plot, busy channels, best channel.

This file is UI only. The dongle is handled by app/hardware/rtl_sdr.py and the
maths by app/monitoring/spectrum.py. The scan runs in a background thread, so
the window never freezes while the dongle is working.

Other parts of the app can listen to the signal:
    scan_finished(dict)   sent after every scan, with the full result of scan_band()
"""
from __future__ import annotations

import time

from PySide6.QtCore import QObject, QThread, Qt, Signal, Slot
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox,
                               QDoubleSpinBox, QHBoxLayout, QHeaderView, QLabel,
                               QPushButton, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)
import pyqtgraph as pg   # imported after PySide6 so it uses PySide6

from app.hardware.rtl_sdr import RtlSdrController, RtlSdrError
from app.monitoring.spectrum import scan_band

BUSY_MIN_OCCUPANCY = 0.05    # a channel with 5 % or more busy bins is drawn as busy
TABLE_ROWS = 5               # how many best channels the table shows


class ScanWorker(QObject):
    """Runs in a background thread: owns the dongle and does the scans."""

    result = Signal(object)    # full result dict of one scan
    info = Signal(str)
    error = Signal(str)
    finished = Signal()

    def __init__(self, gain, start_hz, stop_hz, simulate, continuous):
        super().__init__()
        self.gain = gain
        self.start_hz = start_hz
        self.stop_hz = stop_hz
        self.simulate = simulate
        self.continuous = continuous
        self._stop = False

    def stop(self):
        self._stop = True

    @Slot()
    def run(self):
        sdr = RtlSdrController(gain=self.gain, simulate=self.simulate)
        try:
            sdr.connect()
            if self.simulate:
                self.info.emit("Using FAKE data (no dongle).")
            else:
                self.info.emit(f"Dongle connected. Gain used: {sdr.actual_gain_db} dB")
            while not self._stop:
                t0 = time.time()
                res = scan_band(sdr, self.start_hz, self.stop_hz,
                                should_stop=lambda: self._stop)
                if res is None:          # Stop was pressed during the scan
                    break
                res["scan_seconds"] = time.time() - t0
                res["gain_db"] = "fake data" if self.simulate else sdr.actual_gain_db
                self.result.emit(res)
                if not self.continuous:
                    break
        except RtlSdrError as exc:
            self.error.emit(str(exc))
        except Exception as exc:         # never let the thread die silently
            self.error.emit(f"Unexpected error: {exc}")
        finally:
            sdr.disconnect()
            self.finished.emit()


class RFMonitorScreen(QWidget):
    scan_finished = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._thread = None
        self._worker = None
        self._regions = []
        self._scan_count = 0

        root = QVBoxLayout(self)

        # ----- controls -----
        controls = QHBoxLayout()
        self.start_spin = self._spin(88.0, 24.0, 1700.0, 1.0, " MHz")
        self.stop_spin = self._spin(108.0, 24.0, 1700.0, 1.0, " MHz")
        self.gain_spin = self._spin(40.0, 0.0, 49.6, 0.5, " dB")
        self.gain_spin.setToolTip("The dongle uses the nearest valid gain step "
                                  "(for example 40.2 or 43.4 dB).")
        self.fake_check = QCheckBox("Use fake data (no dongle)")
        self.btn_once = QPushButton("Scan once")
        self.btn_live = QPushButton("Start live scan")
        self.btn_stop = QPushButton("Stop")
        self.btn_stop.setEnabled(False)

        for text, widget in (("Start:", self.start_spin), ("Stop:", self.stop_spin),
                             ("Gain:", self.gain_spin)):
            controls.addWidget(QLabel(text))
            controls.addWidget(widget)
        controls.addWidget(self.fake_check)
        controls.addStretch(1)
        controls.addWidget(self.btn_once)
        controls.addWidget(self.btn_live)
        controls.addWidget(self.btn_stop)
        root.addLayout(controls)

        # ----- best channel + status -----
        self.best_label = QLabel("Best channel: (no scan yet)")
        self.best_label.setStyleSheet("font-size: 22px; font-weight: bold;")
        self.status_label = QLabel("Close SDR++ before scanning. Press Scan once to start.")
        self.status_label.setWordWrap(True)
        root.addWidget(self.best_label)
        root.addWidget(self.status_label)

        # ----- spectrum plot -----
        self.plot = pg.PlotWidget()
        self.plot.setBackground("w")
        for axis in ("bottom", "left"):
            self.plot.getAxis(axis).setPen("k")
            self.plot.getAxis(axis).setTextPen("k")
        self.plot.showGrid(x=True, y=True, alpha=0.3)
        self.plot.setLabel("bottom", "Frequency", units="MHz")
        self.plot.setLabel("left", "Power", units="dB (relative)")
        self.curve = self.plot.plot(pen=pg.mkPen((20, 60, 160), width=1))
        self.curve.setDownsampling(auto=True, method="peak")
        self.curve.setClipToView(True)
        self.threshold_line = pg.InfiniteLine(
            angle=0, pen=pg.mkPen((200, 120, 0), width=1, style=Qt.PenStyle.DashLine))
        self.plot.addItem(self.threshold_line)
        root.addWidget(self.plot, 3)
        root.addWidget(QLabel("Red = busy channel, green = best channel, "
                              "dashed orange line = busy threshold."))

        # ----- table of the best channels -----
        self.table = QTableWidget(TABLE_ROWS, 5)
        self.table.setHorizontalHeaderLabels(["Rank", "Channel (MHz)", "Power (dB)",
                                              "Busy (%)", "Score"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setFixedHeight(self.table.horizontalHeader().sizeHint().height()
                                  + TABLE_ROWS * self.table.verticalHeader().defaultSectionSize()
                                  + 6)
        root.addWidget(self.table)

        # ----- connections -----
        self.btn_once.clicked.connect(lambda: self._start(continuous=False))
        self.btn_live.clicked.connect(lambda: self._start(continuous=True))
        self.btn_stop.clicked.connect(self._request_stop)
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.shutdown)   # stop the thread when the app closes

    # ---------- small helpers ----------
    @staticmethod
    def _spin(value, low, high, step, suffix):
        box = QDoubleSpinBox()
        box.setRange(low, high)
        box.setDecimals(1)
        box.setSingleStep(step)
        box.setValue(value)
        box.setSuffix(suffix)
        return box

    def _set_status(self, text, error=False):
        self.status_label.setText(text)
        self.status_label.setStyleSheet("color: #b00020; font-weight: bold;" if error else "")

    def _set_running(self, running):
        for w in (self.start_spin, self.stop_spin, self.gain_spin, self.fake_check,
                  self.btn_once, self.btn_live):
            w.setEnabled(not running)
        self.btn_stop.setEnabled(running)

    # ---------- start / stop ----------
    def _start(self, continuous):
        if self._thread is not None:
            return
        start_mhz, stop_mhz = self.start_spin.value(), self.stop_spin.value()
        if stop_mhz < start_mhz + 0.2:
            self._set_status("Stop frequency must be at least 0.2 MHz above start.", error=True)
            return

        self._thread = QThread(self)
        self._worker = ScanWorker(self.gain_spin.value(), start_mhz * 1e6, stop_mhz * 1e6,
                                  self.fake_check.isChecked(), continuous)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.result.connect(self._on_result)
        self._worker.info.connect(self._on_info)
        self._worker.error.connect(self._on_error)
        self._worker.finished.connect(self._thread.quit)
        self._thread.finished.connect(self._on_thread_finished)

        self._set_running(True)
        self._set_status("Starting ...")
        self._thread.start()

    def _request_stop(self):
        if self._worker is not None:
            self._worker.stop()
            self._set_status("Stopping ...")

    def shutdown(self):
        """Stop the scan and wait for the thread. Called when the app closes."""
        if self._worker is not None:
            self._worker.stop()
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(5000)

    def closeEvent(self, event):
        self.shutdown()
        super().closeEvent(event)

    # ---------- messages from the worker ----------
    @Slot(str)
    def _on_info(self, text):
        self._set_status(text)

    @Slot(str)
    def _on_error(self, text):
        self._set_status("ERROR: " + text, error=True)

    @Slot()
    def _on_thread_finished(self):
        if self._thread is not None:
            self._thread.deleteLater()
        self._thread = None
        self._worker = None
        self._set_running(False)

    @Slot(object)
    def _on_result(self, res):
        self._scan_count += 1
        self._show_spectrum(res)
        self._show_table(res)

        best = res["best_channel"]
        if best is not None:
            self.best_label.setText(
                f"BEST CHANNEL: {best['center_mhz']:.1f} MHz   "
                f"(power {best['mean_db']:.1f} dB, busy {best['occupancy'] * 100:.0f}%)")
            self.best_label.setStyleSheet("font-size: 22px; font-weight: bold; color: #1b7a34;")
        gain = res.get("gain_db")
        gain_text = gain if isinstance(gain, str) else f"{gain} dB"   # "fake data" / "auto" / number
        self._set_status(
            f"Scan {self._scan_count} done in {res.get('scan_seconds', 0):.1f} s   |   "
            f"gain: {gain_text}   |   noise floor: {res['noise_floor_db']:.1f} dB   |   "
            f"busy threshold: {res['threshold_db']:.1f} dB")
        self.scan_finished.emit(res)

    # ---------- drawing ----------
    def _show_spectrum(self, res):
        self.curve.setData(res["freq_hz"] / 1e6, res["psd_db"])
        self.threshold_line.setValue(res["threshold_db"])
        self.plot.setXRange(res["start_hz"] / 1e6, res["stop_hz"] / 1e6, padding=0)

        for item in self._regions:
            self.plot.removeItem(item)
        self._regions.clear()

        width = res["channel_width_hz"]
        for ch in res["channels"]:
            if ch["occupancy"] >= BUSY_MIN_OCCUPANCY:
                self._add_region(ch, width, (220, 50, 50, 70))
        if res["best_channel"] is not None:
            self._add_region(res["best_channel"], width, (30, 160, 60, 120))

    def _add_region(self, channel, width_hz, rgba):
        low = (channel["center_hz"] - width_hz / 2) / 1e6
        high = (channel["center_hz"] + width_hz / 2) / 1e6
        region = pg.LinearRegionItem(values=(low, high), movable=False,
                                     brush=pg.mkBrush(*rgba))
        region.setZValue(-10)
        self.plot.addItem(region)
        self._regions.append(region)

    def _show_table(self, res):
        for row, ch in enumerate(res["ranked"][:TABLE_ROWS]):
            values = [ch["rank"], f"{ch['center_mhz']:.1f}", f"{ch['mean_db']:.1f}",
                      f"{ch['occupancy'] * 100:.0f}", f"{ch['score']:.3f}"]
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, col, item)