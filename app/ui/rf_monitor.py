"""
app/ui/rf_monitor.py
--------------------
Live RF spectrum panel.

* SpectrumWorker  - QThread that opens the RTL-SDR, sweeps a band forever and
                    emits each frame (so the UI never freezes). If the USB
                    link hiccups it reconnects instead of dying.
* RFMonitorWidget - pyqtgraph plot + controls (band, start/stop, simulation).
                    Click anywhere on the graph to inspect that frequency:
                    you get its power and a "score" (dB above the noise floor).
                    The `point_selected` signal is the hook for the AI part.

Install:  pip install pyqtgraph PySide6
"""
from __future__ import annotations

import logging
from typing import Dict, List, Optional

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QDoubleSpinBox, QGroupBox, QHBoxLayout, QLabel,
    QPushButton, QVBoxLayout, QWidget,
)

from app.hardware.rtl_sdr import RTLSDRDevice, SDRConfig, SDRError
from app.monitoring.spectrum import Peak, SpectrumAnalyzer, SpectrumFrame

logger = logging.getLogger(__name__)

MAX_SPAN_MHZ = 300.0           # keep one sweep fast enough to feel "live"
MAX_CONSECUTIVE_ERRORS = 5     # USB glitches tolerated before giving up
PEAK_MATCH_MHZ = 0.1           # click this close to a detected peak = "signal"


class SpectrumWorker(QThread):
    frame_ready = Signal(object, object, object)   # SpectrumFrame, features dict, peaks list
    status = Signal(str)
    failed = Signal(str)

    def __init__(self, start_hz: float, stop_hz: float, simulate: bool, parent=None) -> None:
        super().__init__(parent)
        self.start_hz = start_hz
        self.stop_hz = stop_hz
        self.simulate = simulate
        self.inject_anomaly = False        # only used in simulation mode
        self._running = True

    def stop(self) -> None:
        self._running = False

    def _open_device(self) -> RTLSDRDevice:
        cfg = SDRConfig(center_freq=self.start_hz, sample_rate=2.4e6, num_samples=64 * 1024)
        return RTLSDRDevice(cfg, simulate=self.simulate).open()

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
                    self.frame_ready.emit(frame, features, peaks)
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
                self.msleep(100)
        finally:
            if sdr is not None:
                try:
                    sdr.close()
                except Exception:
                    pass


class RFMonitorWidget(QWidget):
    sdr_status = Signal(str)               # for the dashboard header
    features_ready = Signal(object)        # full-band feature dict, feed the AI model
    point_selected = Signal(float, float, float)   # freq_hz, power_db, score_db (AI hook)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._worker: Optional[SpectrumWorker] = None
        self._last_frame: Optional[SpectrumFrame] = None
        self._last_peaks: List[Peak] = []
        self._selected_mhz: Optional[float] = None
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
        self.anomaly_check.setToolTip("Simulation only: adds a rogue carrier at 101.7 MHz")
        self.anomaly_check.toggled.connect(self._on_anomaly_toggled)
        self.toggle_btn = QPushButton("Start")
        self.toggle_btn.clicked.connect(self.toggle)

        row.addWidget(QLabel("Start (MHz)"))
        row.addWidget(self.start_spin)
        row.addWidget(QLabel("Stop (MHz)"))
        row.addWidget(self.stop_spin)
        row.addWidget(self.sim_check)
        row.addWidget(self.anomaly_check)
        row.addStretch(1)
        row.addWidget(self.toggle_btn)
        layout.addLayout(row)

        # plot
        self.plot = pg.PlotWidget(background="#0f1318")
        self.plot.setLabel("bottom", "Frequency", units="MHz")
        self.plot.setLabel("left", "Power", units="dB")
        self.plot.showGrid(x=True, y=True, alpha=0.25)
        self.plot.setYRange(-100, 0)
        self.plot.setMouseEnabled(x=True, y=False)
        self.curve = self.plot.plot(pen=pg.mkPen("#3ddc97", width=1))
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

        self._worker = SpectrumWorker(start_mhz * 1e6, stop_mhz * 1e6, self.sim_check.isChecked(), self)
        self._worker.inject_anomaly = self.anomaly_check.isChecked()
        self._worker.frame_ready.connect(self._on_frame)
        self._worker.status.connect(self._on_status)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

        self._last_frame = None
        self._selected_mhz = None
        self.sel_line.setVisible(False)
        self.sel_dot.setVisible(False)
        self.sel_label.setText("Click on the graph to inspect a frequency")
        self.plot.setXRange(start_mhz, stop_mhz)
        self.toggle_btn.setText("Stop")
        for w in (self.start_spin, self.stop_spin, self.sim_check):
            w.setEnabled(False)
        self.info.setText("Starting...")

    def stop(self, status: str = "Stopped") -> None:
        if self._worker:
            self._worker.stop()
            self._worker.wait(5000)
            self._worker = None
        self.toggle_btn.setText("Start")
        for w in (self.start_spin, self.stop_spin, self.sim_check):
            w.setEnabled(True)
        self.info.setText("Stopped")
        self.sdr_status.emit(status)

    # ------------------------------------------------------------------ #
    def _on_anomaly_toggled(self, checked: bool) -> None:
        if self._worker:
            self._worker.inject_anomaly = checked

    def _on_status(self, text: str) -> None:
        self.sdr_status.emit(text)

    def _on_failed(self, message: str) -> None:
        self.stop(status="Error")
        self.info.setText(f"Error: {message}")

    def _on_frame(self, frame: SpectrumFrame, features: Dict[str, float], peaks: List[Peak]) -> None:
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
        if emit:
            self.point_selected.emit(f_mhz * 1e6, power, score)

    def shutdown(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.stop()
            self._worker.wait(5000)