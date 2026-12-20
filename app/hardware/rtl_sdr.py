"""RTL-SDR hardware control.

This file only talks to the USB dongle. It has NO UI code and NO signal
processing. It gives raw IQ samples to the monitoring code.

Usage:
    with RtlSdrController(gain=30.0) as sdr:
        samples = sdr.read_samples(center_hz=100e6)
"""
from __future__ import annotations

import numpy as np


class RtlSdrError(Exception):
    """Any problem with the dongle (not found, busy, library missing)."""


class RtlSdrController:
    DEFAULT_SAMPLE_RATE = 2_048_000      # 2.048 MS/s, a safe rate for RTL-SDR
    SETTLE_SAMPLES = 16_384              # thrown away after every retune
    WARMUP_SAMPLES = 2_097_152           # about 1 second of data, thrown away on the FIRST
                                         # read after connect (the dongle's start-up effect)

    def __init__(self, sample_rate=DEFAULT_SAMPLE_RATE, gain=30.0, ppm=0,
                 device_index=0, simulate=False):
        """
        gain     : number in dB (fixed gain keeps power comparable between
                   frequencies), or the text "auto".
        simulate : True = fake signals for testing without a dongle.
        """
        self.sample_rate = float(sample_rate)
        self.gain = gain
        self.ppm = ppm
        self.device_index = device_index
        self.simulate = simulate
        self.actual_gain_db = None
        self._sdr = None
        self._connected = False
        self._needs_warmup = False
        self._rng = np.random.default_rng(1)
        # (frequency in Hz, strength) of the fake FM stations
        self._sim_stations = [(91.0e6, 0.10), (95.2e6, 0.06),
                              (100.0e6, 0.12), (104.4e6, 0.08)]

    # ---------- connection ----------
    @property
    def is_connected(self):
        return self._connected

    def connect(self):
        if self._connected:
            return
        if self.simulate:
            self._connected = True
            return

        try:
            from rtlsdr import RtlSdr   # imported here so the app still starts without it
        except Exception as exc:
            raise RtlSdrError(
                "The RTL-SDR Python library could not be loaded. Install it with: "
                ".venv\\Scripts\\python -m pip install pyrtlsdr[lib]  "
                f"(details: {exc})") from exc

        try:
            sdr = RtlSdr(device_index=self.device_index)
        except Exception as exc:
            raise RtlSdrError(
                "Could not open the RTL-SDR dongle. Check that it is plugged in, "
                "that SDR++ is closed, and that the Zadig WinUSB driver is installed. "
                f"(details: {exc})") from exc

        try:
            sdr.sample_rate = self.sample_rate
            if self.ppm:
                sdr.freq_correction = int(self.ppm)
            sdr.gain = self._pick_gain(sdr)
            self.actual_gain_db = sdr.gain if self.gain != "auto" else "auto"
        except Exception as exc:
            try:
                sdr.close()
            except Exception:
                pass
            raise RtlSdrError(f"Could not configure the dongle: {exc}") from exc

        self._sdr = sdr
        self._connected = True
        self._needs_warmup = True       # the first capture after opening is unreliable

    def _pick_gain(self, sdr):
        """The tuner accepts only certain gain steps, so use the nearest one."""
        if self.gain == "auto":
            return "auto"
        wanted = float(self.gain)
        try:
            valid = list(sdr.valid_gains_db)
            return min(valid, key=lambda g: abs(g - wanted))
        except Exception:
            return wanted

    def disconnect(self):
        if self._sdr is not None:
            try:
                self._sdr.close()
            except Exception:
                pass
        self._sdr = None
        self._connected = False
        self._needs_warmup = False

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *exc_info):
        self.disconnect()

    # ---------- reading ----------
    def _discard(self, n_samples):
        """Read n_samples and throw them away (in pieces, to save memory)."""
        chunk = 524_288
        while n_samples > 0:
            self._sdr.read_samples(min(chunk, n_samples))
            n_samples -= chunk

    def read_samples(self, center_hz, n_samples=262_144):
        """Tune to center_hz and return n_samples complex IQ samples."""
        if not self._connected:
            raise RtlSdrError("Not connected. Call connect() first.")
        n_samples = max(1024, int(round(n_samples / 1024)) * 1024)

        if self.simulate:
            return self._simulate(center_hz, n_samples)

        try:
            self._sdr.center_freq = float(center_hz)
            if self._needs_warmup and self.WARMUP_SAMPLES > 0:
                # Start-up effect: right after opening, the first data is a few dB
                # too high. Read it and throw it away before the real capture.
                self._discard(self.WARMUP_SAMPLES)
            self._needs_warmup = False
            self._sdr.read_samples(self.SETTLE_SAMPLES)       # tuner settling, discard
            samples = self._sdr.read_samples(n_samples)
        except Exception as exc:
            raise RtlSdrError(f"Failed to read samples: {exc}") from exc
        return np.asarray(samples, dtype=np.complex64)

    # ---------- fake data (testing only) ----------
    def _simulate(self, center_hz, n):
        rng = self._rng
        x = 0.02 * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
        x += 0.02                                   # DC offset, like a real dongle
        freqs = np.fft.fftfreq(n, 1.0 / self.sample_rate)
        for f_station, rms in self._sim_stations:
            offset = f_station - center_hz
            if abs(offset) < self.sample_rate * 0.48:
                spec = rng.standard_normal(n) + 1j * rng.standard_normal(n)
                spec *= np.abs(freqs - offset) < 75_000      # 150 kHz wide
                sig = np.fft.ifft(spec)
                sig *= rms / np.sqrt(np.mean(np.abs(sig) ** 2))
                x += sig
        return x.astype(np.complex64)