"""
app/ai/anomaly_detection.py
---------------------------
Two complementary detectors that learn what "normal" looks like for the band
you are scanning:

1. AnomalyDetector  (Isolation Forest, scikit-learn)
   Looks at the 8 spectrum features of each sweep. Catches changes in the
   overall shape of the spectrum: raised noise floor, jamming, wideband junk.
   Output: risk score 0-100, plus human-readable reasons.

2. BandBaseline  (per-frequency statistics)
   Learns the normal power at every frequency bin. Catches a NEW narrow signal
   (rogue transmitter) at a specific frequency, and answers "is the point I
   clicked normal?".

Both learn automatically from the first `min_samples` sweeps after you press
Start. Make sure nothing unusual is happening during that learning phase.
They reset by themselves when you change the band; call reset() to relearn.

Install:  pip install scikit-learn numpy
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional

import numpy as np
from sklearn.ensemble import IsolationForest

from app.monitoring.spectrum import FEATURE_NAMES, SpectrumFrame

logger = logging.getLogger(__name__)

_LABELS = {
    "mean_power_db": "average power",
    "std_power_db": "power variation",
    "max_power_db": "strongest signal",
    "noise_floor_db": "noise floor",
    "peak_to_floor_db": "peak-to-floor ratio",
    "spectral_flatness": "spectral flatness",
    "occupied_ratio": "occupied bandwidth",
    "num_peaks": "number of signals",
}


# Smallest "normal spread" allowed per feature, so a very quiet training period
# cannot turn tiny natural changes into huge z-scores.
_MIN_SCALE = {
    "mean_power_db": 1.0,
    "std_power_db": 0.3,
    "max_power_db": 1.0,
    "noise_floor_db": 1.0,
    "peak_to_floor_db": 1.0,
    "spectral_flatness": 0.02,
    "occupied_ratio": 0.02,
    "num_peaks": 0.7,
}


class DetectorState(str, Enum):
    LEARNING = "learning"
    MONITORING = "monitoring"


# ====================================================================== #
# 1. Isolation Forest on spectrum features
# ====================================================================== #
@dataclass
class DetectionResult:
    state: DetectorState
    progress: float = 0.0              # learning progress 0..1
    risk: float = 0.0                  # 0 (normal) .. 100 (very unusual)
    raw_flag: bool = False             # this single sweep looks anomalous
    is_anomaly: bool = False           # confirmed: several sweeps in a row
    reasons: List[str] = field(default_factory=list)   # e.g. "noise floor +9.8σ"


class AnomalyDetector:
    def __init__(
        self,
        min_samples: int = 40,
        contamination: float = 0.01,
        n_estimators: int = 150,
        risk_threshold: float = 60.0,
        z_gate: float = 4.0,
        z_extreme: float = 8.0,
        confirm_frames: int = 3,
        random_state: int = 42,
    ) -> None:
        self.min_samples = min_samples
        self.contamination = contamination
        self.n_estimators = n_estimators
        self.risk_threshold = risk_threshold    # risk needed to flag a sweep
        self.z_gate = z_gate                    # a feature must deviate at least this many σ
        self.z_extreme = z_extreme              # one feature this far off is flagged on its own
        self.confirm_frames = confirm_frames    # consecutive flagged sweeps = confirmed anomaly
        self.random_state = random_state
        self.reset()

    # ------------------------------------------------------------------ #
    def reset(self) -> None:
        self._samples: List[np.ndarray] = []
        self._forest: Optional[IsolationForest] = None
        self._mean: Optional[np.ndarray] = None
        self._scale: Optional[np.ndarray] = None
        self._d_med = 0.0          # typical forest score of normal sweeps
        self._d_sigma = 1.0        # spread of that score
        self._streak = 0

    @property
    def is_ready(self) -> bool:
        return self._forest is not None

    @property
    def progress(self) -> float:
        return 1.0 if self.is_ready else min(1.0, len(self._samples) / self.min_samples)

    # ------------------------------------------------------------------ #
    def fit(self, X: np.ndarray) -> None:
        """Train on a feature matrix (rows = sweeps, columns = FEATURE_NAMES)."""
        X = np.nan_to_num(np.asarray(X, dtype=float))
        if X.ndim != 2 or X.shape[1] != len(FEATURE_NAMES) or len(X) < 10:
            raise ValueError("Need at least 10 rows with one column per feature")
        self._mean = X.mean(axis=0)
        floors = np.array([_MIN_SCALE[n] for n in FEATURE_NAMES])
        self._scale = np.maximum(X.std(axis=0), floors)
        Z = (X - self._mean) / self._scale
        self._forest = IsolationForest(
            n_estimators=self.n_estimators,
            contamination=self.contamination,
            random_state=self.random_state,
        ).fit(Z)
        # Calibrate the raw forest score against the training sweeps, so the risk
        # value means "how unusual compared with what was normal here".
        d_train = self._forest.decision_function(Z)
        self._d_med = float(np.median(d_train))
        iqr = float(np.percentile(d_train, 75) - np.percentile(d_train, 25))
        self._d_sigma = max(iqr / 1.349, 0.01)
        self._samples = []
        logger.info("Anomaly detector trained on %d sweeps", len(X))

    def process(self, features: Dict[str, float]) -> DetectionResult:
        """Feed one sweep. While learning it collects data; afterwards it scores."""
        x = np.nan_to_num(np.array([features[n] for n in FEATURE_NAMES], dtype=float))

        if not self.is_ready:
            self._samples.append(x)
            if len(self._samples) >= self.min_samples:
                self.fit(np.vstack(self._samples))
                return DetectionResult(DetectorState.LEARNING, progress=1.0)
            return DetectionResult(DetectorState.LEARNING, progress=self.progress)

        z = (x - self._mean) / self._scale
        d = float(self._forest.decision_function(z.reshape(1, -1))[0])
        zd = (d - self._d_med) / self._d_sigma          # strongly negative = unusual
        risk = float(100.0 / (1.0 + np.exp(1.2 * (zd + 4.0))))   # ~50 at 4 robust sigma

        order = np.argsort(-np.abs(z))[:3]
        reasons = [
            f"{_LABELS[FEATURE_NAMES[i]]} {z[i]:+.1f}σ" for i in order if abs(z[i]) >= self.z_gate
        ]
        extreme = bool(np.max(np.abs(z)) >= self.z_extreme)
        if extreme:
            risk = max(risk, 80.0)
        raw_flag = extreme or (risk >= self.risk_threshold and bool(reasons))
        self._streak = self._streak + 1 if raw_flag else 0
        return DetectionResult(
            DetectorState.MONITORING,
            progress=1.0,
            risk=risk,
            raw_flag=raw_flag,
            is_anomaly=self._streak >= self.confirm_frames,
            reasons=reasons if raw_flag else [],
        )


# ====================================================================== #
# 2. Per-frequency baseline (rogue / new signal detector)
# ====================================================================== #
@dataclass
class SignalEvent:
    freq_hz: float
    power_db: float
    baseline_db: float
    excess_db: float           # how far above the learned normal
    width_hz: float


@dataclass
class PointVerdict:
    text: str
    is_new: bool = False
    ready: bool = True


class BandBaseline:
    def __init__(
        self,
        min_frames: int = 40,
        z_threshold: float = 5.0,
        min_excess_db: float = 8.0,
        min_sigma_db: float = 1.0,
        max_margin_db: float = 4.0,
        min_bins: int = 2,
    ) -> None:
        self.min_frames = min_frames
        self.z_threshold = z_threshold          # must exceed this many σ ...
        self.min_excess_db = min_excess_db      # ... and at least this many dB
        self.min_sigma_db = min_sigma_db        # floor on σ (real stations fluctuate)
        self.max_margin_db = max_margin_db      # must also beat the loudest learned value by this much
        self.min_bins = min_bins
        self.reset()

    def reset(self) -> None:
        self._n = 0
        self._mean: Optional[np.ndarray] = None
        self._m2: Optional[np.ndarray] = None
        self._max: Optional[np.ndarray] = None   # loudest value seen per bin while learning
        self._freqs: Optional[np.ndarray] = None
        self._sig = None

    @property
    def ready(self) -> bool:
        return self._n >= self.min_frames

    @property
    def progress(self) -> float:
        return min(1.0, self._n / self.min_frames)

    # ------------------------------------------------------------------ #
    def process(self, frame: SpectrumFrame) -> List[SignalEvent]:
        """Learn from the frame, or (once learned) return new/unexpected signals."""
        sig = (len(frame.freqs_hz), round(float(frame.freqs_hz[0])), round(float(frame.freqs_hz[-1])))
        if sig != self._sig:                      # band changed -> start over
            self.reset()
            self._sig = sig
            self._freqs = frame.freqs_hz.copy()
            self._mean = np.zeros(len(frame.freqs_hz))
            self._m2 = np.zeros(len(frame.freqs_hz))
            self._max = np.full(len(frame.freqs_hz), -np.inf)

        if not self.ready:
            self._update(frame.power_db)
            return []
        return self._detect(frame)

    def _update(self, power_db: np.ndarray) -> None:          # Welford running mean/variance
        self._n += 1
        delta = power_db - self._mean
        self._mean += delta / self._n
        self._m2 += delta * (power_db - self._mean)
        np.maximum(self._max, power_db, out=self._max)

    def _sigma(self) -> np.ndarray:
        std = np.sqrt(self._m2 / max(self._n - 1, 1))
        return np.maximum(std, self.min_sigma_db)

    def _detect(self, frame: SpectrumFrame) -> List[SignalEvent]:
        p = frame.power_db
        excess = p - self._mean
        threshold = np.maximum(self.z_threshold * self._sigma(), self.min_excess_db)
        # a fading FM station can peak above its average, so also require the sweep to
        # exceed the loudest value ever seen at that frequency during learning
        beats_max = p > self._max + self.max_margin_db
        idx = np.flatnonzero((excess > threshold) & beats_max)
        if idx.size == 0:
            return []

        bin_hz = float(np.median(np.diff(frame.freqs_hz)))
        events: List[SignalEvent] = []
        for group in np.split(idx, np.flatnonzero(np.diff(idx) > 3) + 1):
            if len(group) < self.min_bins:
                continue
            k = int(group[np.argmax(excess[group])])
            events.append(
                SignalEvent(
                    freq_hz=float(frame.freqs_hz[k]),
                    power_db=float(p[k]),
                    baseline_db=float(self._mean[k]),
                    excess_db=float(excess[k]),
                    width_hz=len(group) * bin_hz,
                )
            )
        events.sort(key=lambda e: -e.excess_db)
        return events

    # ------------------------------------------------------------------ #
    def check_point(self, freq_hz: float, power_db: float) -> PointVerdict:
        """Verdict for one clicked frequency."""
        freqs, mean, loudest = self._freqs, self._mean, self._max      # local refs: reset-safe
        if freqs is None or mean is None or loudest is None or not self.ready:
            return PointVerdict(f"AI: still learning the normal spectrum ({self.progress:.0%})", ready=False)
        if not (freqs[0] <= freq_hz <= freqs[-1]):
            return PointVerdict("AI: outside the learned band", ready=False)

        k = int(np.argmin(np.abs(freqs - freq_hz)))
        excess = float(power_db - mean[k])
        sigma = float(self._sigma()[k])
        z = excess / sigma
        is_new = excess > max(self.z_threshold * sigma, self.min_excess_db) and (
            power_db > loudest[k] + self.max_margin_db
        )

        if is_new:
            return PointVerdict(
                f"AI verdict: NEW / unexpected signal ({excess:+.1f} dB above normal, {z:+.1f}\u03c3)", True
            )
        was_signal = (mean[k] - float(np.median(mean))) > 6.0
        if was_signal:
            return PointVerdict(f"AI verdict: known signal, matches the learned baseline ({excess:+.1f} dB)")
        return PointVerdict(f"AI verdict: normal, nothing unusual here ({excess:+.1f} dB vs baseline)")
