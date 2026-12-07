"""
app/monitoring/spectrum.py
--------------------------
Turns raw IQ samples from the RTL-SDR into spectrum data:

  * compute_psd()       -> power spectral density (dB) for one capture
  * sweep()             -> stitch several captures into a wide scan
  * find_peaks()        -> detect transmitters above the noise floor
  * extract_features()  -> fixed-length feature vector for Isolation Forest
  * SpectrumMonitor     -> background thread that keeps scanning and calls
                           your callback (hook this to a QThread/signal later)

Run a quick test from the project root:
    python -m app.monitoring.spectrum
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

import numpy as np
from scipy.signal import find_peaks as _scipy_find_peaks

from app.hardware.rtl_sdr import RTLSDRDevice, SDRConfig

logger = logging.getLogger(__name__)

# Order matters: this is the column order the AI model is trained on.
FEATURE_NAMES = [
    "mean_power_db",
    "std_power_db",
    "max_power_db",
    "noise_floor_db",
    "peak_to_floor_db",
    "spectral_flatness",
    "occupied_ratio",
    "num_peaks",
]


@dataclass
class SpectrumFrame:
    freqs_hz: np.ndarray                 # absolute frequency of each bin
    power_db: np.ndarray                 # relative power (dBFS-like)
    center_freq: float
    sample_rate: float
    timestamp: float = field(default_factory=time.time)


@dataclass
class Peak:
    freq_hz: float
    power_db: float
    prominence_db: float


class SpectrumAnalyzer:
    def __init__(self, fft_size: int = 1024) -> None:
        self.fft_size = fft_size
        self._window = np.hanning(fft_size).astype(np.float32)

    # ------------------------------------------------------------------ #
    def compute_psd(
        self, samples: np.ndarray, center_freq: float, sample_rate: float
    ) -> SpectrumFrame:
        """Welch-style averaged FFT (Hann window, no overlap)."""
        n = self.fft_size
        usable = (len(samples) // n) * n
        if usable == 0:
            raise ValueError(f"Need at least {n} samples, got {len(samples)}")

        segments = samples[:usable].reshape(-1, n) * self._window
        spectrum = np.fft.fftshift(np.fft.fft(segments, axis=1), axes=1)
        power = np.mean(np.abs(spectrum) ** 2, axis=0) / (n * np.sum(self._window**2))
        power_db = 10.0 * np.log10(power + 1e-12)

        freqs = center_freq + np.fft.fftshift(np.fft.fftfreq(n, d=1.0 / sample_rate))
        return SpectrumFrame(freqs, power_db, center_freq, sample_rate)

    # ------------------------------------------------------------------ #
    def capture(self, sdr: RTLSDRDevice) -> SpectrumFrame:
        samples = sdr.read_samples()
        return self.compute_psd(samples, sdr.config.center_freq, sdr.config.sample_rate)

    def sweep(self, sdr: RTLSDRDevice, start_hz: float, stop_hz: float) -> SpectrumFrame:
        """
        Scan [start_hz, stop_hz] by retuning the SDR. Only the central 80% of
        each capture is kept because the edges roll off.
        """
        if stop_hz <= start_hz:
            raise ValueError("stop_hz must be greater than start_hz")

        fs = sdr.config.sample_rate
        step = 0.8 * fs
        centers = np.arange(start_hz + step / 2, stop_hz + step / 2, step)

        all_f: List[np.ndarray] = []
        all_p: List[np.ndarray] = []
        for fc in centers:
            sdr.set_center_freq(fc)
            time.sleep(0.01)                  # let the tuner settle
            frame = self.capture(sdr)
            n = len(frame.freqs_hz)
            lo, hi = int(n * 0.1), int(n * 0.9)
            all_f.append(frame.freqs_hz[lo:hi])
            all_p.append(frame.power_db[lo:hi])

        freqs = np.concatenate(all_f)
        power = np.concatenate(all_p)
        mask = (freqs >= start_hz) & (freqs <= stop_hz)
        return SpectrumFrame(
            freqs[mask], power[mask], float((start_hz + stop_hz) / 2), fs
        )

    # ------------------------------------------------------------------ #
    @staticmethod
    def noise_floor(frame: SpectrumFrame) -> float:
        return float(np.median(frame.power_db))

    def find_peaks(
        self, frame: SpectrumFrame, threshold_db: float = 10.0
    ) -> List[Peak]:
        """Peaks at least ``threshold_db`` above the noise floor."""
        floor = self.noise_floor(frame)
        idx, props = _scipy_find_peaks(
            frame.power_db, height=floor + threshold_db, prominence=threshold_db / 2
        )
        return [
            Peak(
                float(frame.freqs_hz[i]),
                float(frame.power_db[i]),
                float(props["prominences"][k]),
            )
            for k, i in enumerate(idx)
        ]

    def extract_features(self, frame: SpectrumFrame) -> Dict[str, float]:
        p = frame.power_db
        floor = self.noise_floor(frame)
        linear = 10 ** (p / 10.0)
        flatness = float(np.exp(np.mean(np.log(linear + 1e-20))) / (np.mean(linear) + 1e-20))
        return {
            "mean_power_db": float(np.mean(p)),
            "std_power_db": float(np.std(p)),
            "max_power_db": float(np.max(p)),
            "noise_floor_db": floor,
            "peak_to_floor_db": float(np.max(p) - floor),
            "spectral_flatness": flatness,
            "occupied_ratio": float(np.mean(p > floor + 6.0)),
            "num_peaks": float(len(self.find_peaks(frame))),
        }

    @staticmethod
    def to_vector(features: Dict[str, float]) -> np.ndarray:
        """Feature dict -> 1-D array in FEATURE_NAMES order (for scikit-learn)."""
        return np.array([features[k] for k in FEATURE_NAMES], dtype=np.float64)


# ---------------------------------------------------------------------- #
class SpectrumMonitor:
    """Continuously sweeps a band in a background thread."""

    def __init__(
        self,
        sdr: RTLSDRDevice,
        start_hz: float,
        stop_hz: float,
        analyzer: Optional[SpectrumAnalyzer] = None,
        interval_s: float = 0.5,
    ) -> None:
        self.sdr = sdr
        self.start_hz = start_hz
        self.stop_hz = stop_hz
        self.analyzer = analyzer or SpectrumAnalyzer()
        self.interval_s = interval_s
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self.on_frame: Optional[Callable[[SpectrumFrame, Dict[str, float]], None]] = None

    def start(self, on_frame: Callable[[SpectrumFrame, Dict[str, float]], None]) -> None:
        if self._thread and self._thread.is_alive():
            return
        self.on_frame = on_frame
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="SpectrumMonitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                frame = self.analyzer.sweep(self.sdr, self.start_hz, self.stop_hz)
                features = self.analyzer.extract_features(frame)
                if self.on_frame:
                    self.on_frame(frame, features)
            except Exception:
                logger.exception("Spectrum sweep failed")
                time.sleep(1.0)
            self._stop.wait(self.interval_s)


# ---------------------------------------------------------------------- #
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    analyzer = SpectrumAnalyzer()
    cfg = SDRConfig(center_freq=100e6, sample_rate=2.4e6)

    with RTLSDRDevice(cfg, simulate=True) as sdr:          # set simulate=False for real hardware
        for label, anomaly in (("NORMAL", False), ("ANOMALY", True)):
            sdr.inject_anomaly = anomaly
            frame = analyzer.sweep(sdr, 99e6, 102e6)
            feats = analyzer.extract_features(frame)
            print(f"\n[{label}] {len(frame.freqs_hz)} bins")
            for name in FEATURE_NAMES:
                print(f"  {name:18s} {feats[name]:10.3f}")
            for pk in analyzer.find_peaks(frame):
                print(f"  peak {pk.freq_hz/1e6:9.3f} MHz  {pk.power_db:7.1f} dB")