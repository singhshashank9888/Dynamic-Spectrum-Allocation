"""
app/ui/rf_monitor.py
--------------------
Live RF spectrum panel.

* SpectrumWorker  - QThread that opens the RTL-SDR, sweeps a band forever,
                    feeds every sweep to the AI detectors and the database, and
                    emits each frame (so the UI never freezes). If the USB link
                    hiccups it reconnects instead of dying. AI or database
                    problems never disturb the SDR connection.
* RFMonitorWidget - pyqtgraph plot + controls (band, start/stop, simulation,
                    relearn). Click anywhere on the graph to inspect that
                    frequency: power, a "score" (dB above the noise floor) and
                    the AI verdict (known signal / new signal).

Install:  pip install pyqtgraph PySide6
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Dict, List, Optional

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QDoubleSpinBox, QGroupBox, QHBoxLayout, QLabel,
    QPushButton, QVBoxLayout, QWidget,
)

from app.hardware.rtl_sdr import RTLSDRDevice, SDRConfig
from app.monitoring.spectrum import Peak, SpectrumAnalyzer, SpectrumFrame
from app.ai.anomaly_detection import AnomalyDetector, BandBaseline, DetectorState
from app.database.database import Database

logger = logging.getLogger(__name__)

MAX_SPAN_MHZ = 300.0           # keep one sweep fast enough to feel "live"
MAX_CONSECUTIVE_ERRORS = 5     # USB glitches tolerated before giving up
PEAK_MATCH_MHZ = 0.1           # click this close to a detected peak = "signal"
RECORD_EVERY = 5               # store every Nth sweep (anomalous sweeps are always stored)
STALL_WARN_S = 20              # no data from the SDR for this long -> warn
STALL_STOP_S = 60              # ... and stop the scan after this long
ALERT_COOLDOWN_S = 30.0        # same alert is not repeated within this time


class SpectrumWorker(QThread):
    frame_ready = Signal(object, object, object)   # SpectrumFrame, features dict, peaks list
    status = Signal(str)
    failed = Signal(str)
    ai_status = Signal(str)
    alert_detected = Signal(str)

    def __init__(
        self,
        start_hz: float,
        stop_hz: float,
        simulate: bool,
        database: Database,
        detector: AnomalyDetector,
        baseline: BandBaseline,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.start_hz = start_hz
        self.stop_hz = stop_hz
        self.simulate = simulate
        self.database = database
        self.detector = detector
        self.baseline = baseline
        self.inject_anomaly = False        # only used in simulation mode
        self._running = True
        self._relearn = threading.Event()
        self.frame_consumed = threading.Event()      # set by the window once it drew the last frame
        self.frame_consumed.set()
        self._frame_count = 0
        self._last_alert: Dict[str, float] = {}

    def stop(self) -> None:
        self._running = False

    def request_relearn(self) -> None:
        """Ask the worker thread to forget the baseline (done safely inside the thread)."""
        self._relearn.set()

    def _open_device(self) -> RTLSDRDevice:
        cfg = SDRConfig(center_freq=self.start_hz, sample_rate=2.4e6, num_samples=64 * 1024)
        return RTLSDRDevice(cfg, simulate=self.simulate).open()

    # ------------------------------------------------------------------ #
    def _alert(self, key: str, severity: str, message: str,
               freq_hz: Optional[float] = None, score: Optional[float] = None) -> None:
        """Store + announce an alert, at most once per ALERT_COOLDOWN_S per key."""
        now = time.monotonic()
        if now - self._last_alert.get(key, -1e9) < ALERT_COOLDOWN_S:
            return
        self._last_alert[key] = now
        self.database.add_alert("rf", severity, message, freq_hz=freq_hz, score=score)
        self.alert_detected.emit(message)

    def _analyse(self, frame: SpectrumFrame, features: Dict[str, float]) -> None:
        """AI + database for one sweep. Errors here are logged, never fatal."""
        try:
            if self._relearn.is_set():
                self._relearn.clear()
                self.detector.reset()
                self.baseline.reset()
                self._last_alert.clear()

            detection = self.detector.process(features)
            new_signals = self.baseline.process(frame)
            anomaly = detection.is_anomaly or bool(new_signals)

            if detection.state == DetectorState.LEARNING:
                progress = max(detection.progress, self.baseline.progress)
                self.ai_status.emit(f"Learning normal RF pattern ({progress:.0%})")
            elif anomaly:
                risk = max(detection.risk, 80.0 if new_signals else 0.0)
                self.ai_status.emit(f"ANOMALY \u00b7 risk {risk:.0f}/100")
            else:
                self.ai_status.emit(f"Monitoring \u00b7 risk {detection.risk:.0f}/100")

            if detection.is_anomaly:
                detail = ", ".join(detection.reasons) or "unusual spectrum features"
                self._alert("rf-anomaly", "high", f"RF anomaly confirmed: {detail}", score=detection.risk)
            for event in new_signals[:3]:
                self._alert(
                    f"rf-signal-{event.freq_hz / 1e5:.0f}",          # one key per 0.1 MHz
                    "medium",
                    f"New RF signal near {event.freq_hz / 1e6:.3f} MHz "
                    f"({event.excess_db:.1f} dB above learned baseline)",
                    freq_hz=event.freq_hz,
                    score=event.excess_db,
                )

            self._frame_count += 1
            if anomaly or self._frame_count % RECORD_EVERY == 0:
                self.database.add_spectrum_record(
                    features=features,
                    start_hz=self.start_hz,
                    stop_hz=self.stop_hz,
                    risk=max(detection.risk, 80.0 if new_signals else 0.0),
                    is_anomaly=anomaly,
                    ts=frame.timestamp,
                )
        except Exception:
            logger.exception("AI/database step failed (SDR keeps running)")

    # ------------------------------------------------------------------ #
    def run(self) -> None:
        analyzer = SpectrumAnalyzer()
        sdr: Optional[RTLSDRDevice] = None
        errors = 0
        connected_once = False
        try:
            while self._running:
                try:
                    if sdr is None:
                        sdr = self._open_device()
                        connected_once = True
                        self.status.emit(
                            "Simulated SDR running" if self.simulate else "RTL-SDR connected"
                        )
                    sdr.inject_anomaly = self.inject_anomaly
                    frame = analyzer.sweep(sdr, self.start_hz, self.stop_hz)
                    features = analyzer.extract_features(frame)
                    peaks = analyzer.find_peaks(frame)
                    errors = 0
                except Exception as exc:
                    errors += 1
                    logger.warning("SDR error (%d/%d): %s", errors, MAX_CONSECUTIVE_ERRORS, exc)
                    if sdr is not None:
                        try:
                            sdr.close()
                        except Exception:
                            pass
                        sdr = None
                    # never connected (e.g. driver missing) or too many failures -> give up
                    if not connected_once or errors >= MAX_CONSECUTIVE_ERRORS:
                        self.failed.emit(str(exc))
                        return
                    self.status.emit("Reconnecting...")
                    self.msleep(500)
                    continue

                if self.frame_consumed.is_set():                  # never queue frames faster than the window draws
                    self.frame_consumed.clear()
                    self.frame_ready.emit(frame, features, peaks)
                self._analyse(frame, features)
                self.msleep(200)
        finally:
            if sdr is not None:
                try:
                    sdr.close()
                except Exception:
                    pass


class RFMonitorWidget(QWidget):
    sdr_status = Signal(str)               # for the dashboard header
    features_ready = Signal(object)        # full-band feature dict
    ai_status = Signal(str)
    alert_detected = Signal(str)
    point_selected = Signal(float, float, float)

    def __init__(self, database: Database, parent=None) -> None:
        super().__init__(parent)
        self.database = database
        self._worker: Optional[SpectrumWorker] = None
        self._last_frame: Optional[SpectrumFrame] = None
        self._last_peaks: List[Peak] = []
        self._selected_mhz: Optional[float] = None
        self._detector = AnomalyDetector()
        self._baseline = BandBaseline()
        self._orphans: List[SpectrumWorker] = []     # workers that did not stop in time
        self._last_frame_time = time.monotonic()
        self._watchdog = QTimer(self)                # notices a dongle that stopped answering
        self._watchdog.timeout.connect(self._check_stalled)
        self._watchdog.start(5000)
        self._build_ui()

    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        box = QGroupBox("RF Spectrum")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(box)
        layout = QVBoxLayout(box)

        # controls
        row = QHBoxLayout()
        self.start_spin = self._mhz_spinbox(88.0)
        self.stop_spin = self._mhz_spinbox(108.0)
        self.sim_check = QCheckBox("Simulation")
        self.sim_check.setToolTip("Use fake data instead of the RTL-SDR")
        self.anomaly_check = QCheckBox("Inject test anomaly")
        self.anomaly_check.setToolTip(
            "Simulation only: adds a test carrier at 101.7 MHz. Enable after AI baseline learning."
        )
        self.anomaly_check.toggled.connect(self._on_anomaly_toggled)
        self.toggle_btn = QPushButton("Start")
        self.toggle_btn.clicked.connect(self.toggle)
        self.relearn_btn = QPushButton("Relearn baseline")
        self.relearn_btn.setToolTip("Forget the learned normal spectrum and learn the current one")
        self.relearn_btn.setEnabled(False)
        self.relearn_btn.clicked.connect(self.relearn)

        row.addWidget(QLabel("Start (MHz)"))
        row.addWidget(self.start_spin)
        row.addWidget(QLabel("Stop (MHz)"))
        row.addWidget(self.stop_spin)
        row.addWidget(self.sim_check)
        row.addWidget(self.anomaly_check)
        row.addStretch(1)
        row.addWidget(self.relearn_btn)
        row.addWidget(self.toggle_btn)
        layout.addLayout(row)

        # plot
        self.plot = pg.PlotWidget(background="#0f1318")
        self.plot.setLabel("bottom", "Frequency", units="MHz")
        self.plot.setLabel("left", "Power", units="dB")
        self.plot.showGrid(x=True, y=True, alpha=0.25)
        self.plot.setYRange(-100, 0)
        self.plot.setMouseEnabled(x=True, y=False)
        self.plot.setDownsampling(auto=True, mode="peak")
        self.plot.setClipToView(True)
        self.curve = self.plot.plot(pen=pg.mkPen("#3ddc97", width=1), skipFiniteCheck=True)
        self.peak_marks = pg.ScatterPlotItem(size=9, brush=pg.mkBrush("#ff5c5c"), pen=None)
        self.plot.addItem(self.peak_marks)

        # click-to-inspect marker
        self.sel_line = pg.InfiniteLine(
            angle=90, movable=False, pen=pg.mkPen("#00e5ff", width=1, style=Qt.DashLine)
        )
        self.sel_dot = pg.ScatterPlotItem(
            size=13, symbol="o", pen=pg.mkPen("#00e5ff", width=2), brush=pg.mkBrush(0, 229, 255, 70)
        )
        self.sel_line.setVisible(False)
        self.sel_dot.setVisible(False)
        self.plot.addItem(self.sel_line)
        self.plot.addItem(self.sel_dot)
        self.plot.scene().sigMouseClicked.connect(self._on_plot_clicked)
        layout.addWidget(self.plot, 1)

        # info lines
        self.sel_label = QLabel("Click on the graph to inspect a frequency")
        self.sel_label.setStyleSheet("font-weight: 600;")
        layout.addWidget(self.sel_label)
        self.verdict_label = QLabel("")
        layout.addWidget(self.verdict_label)
        self.info = QLabel("Stopped")
        layout.addWidget(self.info)

    @staticmethod
    def _mhz_spinbox(value: float) -> QDoubleSpinBox:
        sb = QDoubleSpinBox()
        sb.setRange(24.0, 1700.0)          # RTL-SDR tuner range (approx.)
        sb.setDecimals(1)
        sb.setSingleStep(1.0)
        sb.setValue(value)
        return sb

    # ------------------------------------------------------------------ #
    def toggle(self) -> None:
        if self._worker and self._worker.isRunning():
            self.stop()
        else:
            self.start()

    def start(self) -> None:
        start_mhz, stop_mhz = self.start_spin.value(), self.stop_spin.value()
        if stop_mhz <= start_mhz:
            self.info.setText("Stop frequency must be higher than start frequency")
            return
        if stop_mhz - start_mhz > MAX_SPAN_MHZ:
            self.info.setText(f"Span too wide. Keep it under {MAX_SPAN_MHZ:.0f} MHz.")
            return

        # every Start learns the chosen band from scratch
        self._detector = AnomalyDetector()
        self._baseline = BandBaseline()
        self._worker = SpectrumWorker(
            start_mhz * 1e6, stop_mhz * 1e6, self.sim_check.isChecked(),
            self.database, self._detector, self._baseline, self,
        )
        self._worker.inject_anomaly = self.anomaly_check.isChecked()
        self._worker.frame_ready.connect(self._on_frame)
        self._worker.status.connect(self._on_status)
        self._worker.failed.connect(self._on_failed)
        self._worker.ai_status.connect(self.ai_status)
        self._worker.alert_detected.connect(self.alert_detected)
        self._worker.start()

        self._last_frame = None
        self._last_frame_time = time.monotonic()
        self._selected_mhz = None
        self.sel_line.setVisible(False)
        self.sel_dot.setVisible(False)
        self.sel_label.setText("Click on the graph to inspect a frequency")
        self.verdict_label.setText("")
        self.plot.setXRange(start_mhz, stop_mhz)
        self.toggle_btn.setText("Stop")
        self.relearn_btn.setEnabled(True)
        for w in (self.start_spin, self.stop_spin, self.sim_check):
            w.setEnabled(False)
        self.info.setText("Starting...")

    def stop(self, status: str = "Stopped") -> None:
        if self._worker:
            self._worker.stop()
            if not self._worker.wait(8000):          # a stuck USB read must not freeze the window
                logger.warning("SDR worker did not stop in time; leaving it to finish")
                self._orphans.append(self._worker)
            self._worker = None
        self.relearn_btn.setEnabled(False)
        self.toggle_btn.setText("Start")
        for w in (self.start_spin, self.stop_spin, self.sim_check):
            w.setEnabled(True)
        self.info.setText("Stopped")
        self.sdr_status.emit(status)
        self.ai_status.emit("Idle (press Start to learn the band)")

    # ------------------------------------------------------------------ #
    def relearn(self) -> None:
        if self._worker:
            self._worker.request_relearn()
            self.verdict_label.setText("")
            self.ai_status.emit("Relearning normal RF pattern (0%)")

    def _on_anomaly_toggled(self, checked: bool) -> None:
        if self._worker:
            self._worker.inject_anomaly = checked

    def _on_status(self, text: str) -> None:
        self.sdr_status.emit(text)

    def _on_failed(self, message: str) -> None:
        self.stop(status="Error")
        self.info.setText(f"Error: {message}")

    def _on_frame(self, frame: SpectrumFrame, features: Dict[str, float], peaks: List[Peak]) -> None:
        try:
            self._draw_frame(frame, features, peaks)
        finally:
            self._last_frame_time = time.monotonic()
            if self._worker is not None:
                self._worker.frame_consumed.set()

    def _check_stalled(self) -> None:
        if not (self._worker and self._worker.isRunning()):
            return
        silent = time.monotonic() - self._last_frame_time
        if silent > STALL_STOP_S:
            self._on_failed("The SDR stopped responding. Unplug and re-plug the dongle, then press Start.")
        elif silent > STALL_WARN_S:
            self.info.setText(f"No data from the SDR for {silent:.0f} s ... waiting (it will stop by itself if this continues)")

    def _draw_frame(self, frame: SpectrumFrame, features: Dict[str, float], peaks: List[Peak]) -> None:
        self._last_frame = frame
        self._last_peaks = peaks
        self.curve.setData(frame.freqs_hz / 1e6, frame.power_db)
        self.peak_marks.setData(
            x=[p.freq_hz / 1e6 for p in peaks], y=[p.power_db for p in peaks]
        )
        strongest = max(peaks, key=lambda p: p.power_db) if peaks else None
        text = (
            f"Noise floor {features['noise_floor_db']:.1f} dB   |   "
            f"Peak-to-floor {features['peak_to_floor_db']:.1f} dB   |   "
            f"Signals {len(peaks)}"
        )
        if strongest:
            text += f"   |   Strongest {strongest.freq_hz / 1e6:.3f} MHz"
        self.info.setText(text)
        self._update_selection(emit=False)          # keep the readout live
        self.features_ready.emit(features)

    # ------------------------------------------------------------------ #
    # click-to-inspect
    # ------------------------------------------------------------------ #
    def _on_plot_clicked(self, ev) -> None:
        if ev.button() != Qt.LeftButton or ev.double():
            return
        vb = self.plot.getPlotItem().vb
        if not vb.sceneBoundingRect().contains(ev.scenePos()):
            return
        self._select_at(vb.mapSceneToView(ev.scenePos()).x())

    def _select_at(self, mhz: float) -> None:
        self._selected_mhz = float(mhz)
        self._update_selection(emit=True)

    def _update_selection(self, emit: bool) -> None:
        if self._selected_mhz is None:
            return
        frame = self._last_frame
        if frame is None:
            self.sel_label.setText("No data yet. Press Start, then click the graph.")
            return

        freqs_mhz = frame.freqs_hz / 1e6
        if not (freqs_mhz[0] <= self._selected_mhz <= freqs_mhz[-1]):
            self.sel_label.setText("That point is outside the scanned range")
            self.sel_line.setVisible(False)
            self.sel_dot.setVisible(False)
            return

        idx = int(np.argmin(np.abs(freqs_mhz - self._selected_mhz)))
        f_mhz = float(freqs_mhz[idx])
        power = float(frame.power_db[idx])
        score = power - SpectrumAnalyzer.noise_floor(frame)
        is_signal = any(abs(p.freq_hz / 1e6 - f_mhz) <= PEAK_MATCH_MHZ for p in self._last_peaks)

        self.sel_line.setPos(f_mhz)
        self.sel_dot.setData(x=[f_mhz], y=[power])
        self.sel_line.setVisible(True)
        self.sel_dot.setVisible(True)
        self.sel_label.setText(
            f"Selected {f_mhz:.3f} MHz   |   Power {power:.1f} dB   |   "
            f"Score {score:+.1f} dB above noise floor   |   "
            f"{'Signal detected' if is_signal else 'Noise only'}"
        )
        self._show_verdict(f_mhz * 1e6, power)
        if emit:
            self.point_selected.emit(f_mhz * 1e6, power, score)

    def _show_verdict(self, freq_hz: float, power_db: float) -> None:
        try:
            verdict = self._baseline.check_point(freq_hz, power_db)
        except Exception:                      # baseline may be resetting in the worker thread
            return
        self.verdict_label.setText(verdict.text)
        self.verdict_label.setStyleSheet(
            "color: #c0392b; font-weight: 600;" if verdict.is_new else "color: #1e8449;"
        )

    def shutdown(self) -> None:
        self._watchdog.stop()
        for worker in [self._worker, *self._orphans]:
            if worker is not None and worker.isRunning():
                worker.stop()
                worker.wait(5000)