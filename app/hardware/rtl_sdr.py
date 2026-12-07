"""
app/hardware/rtl_sdr.py
-----------------------
RTL-SDR interface for CogniShield.

Wraps pyrtlsdr so the rest of the app never touches the driver directly.
If no dongle (or driver) is present you can use ``simulate=True`` to get
realistic fake IQ data, so the UI, spectrum code and AI model can be
developed and tested without hardware.

Install:  pip install pyrtlsdr numpy
Windows:  the RTL-SDR v5 needs the WinUSB driver (install with Zadig) and
          librtlsdr.dll on PATH.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Union

import numpy as np

logger = logging.getLogger(__name__)

def _add_driver_dirs() -> None:
    """
    Windows: let Python find librtlsdr.dll / libusb-1.0.dll without touching
    the (read-only) Microsoft Store Python folder. Drop both DLLs into a
    folder named `drivers` in the project root (or app/hardware/drivers).
    """
    if os.name != "nt":
        return
    here = Path(__file__).resolve().parent
    for folder in (here / "drivers", here.parent.parent / "drivers"):
        if folder.is_dir():
            os.add_dll_directory(str(folder))
            os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")
            logger.info("Using SDR driver folder: %s", folder)


_add_driver_dirs()

_IMPORT_ERROR = ""
try:
    from rtlsdr import RtlSdr

    RTLSDR_AVAILABLE = True
except Exception as exc:  # ImportError, or missing librtlsdr DLL
    RtlSdr = None
    RTLSDR_AVAILABLE = False
    _IMPORT_ERROR = f"{type(exc).__name__}: {exc}"
    logger.warning("pyrtlsdr not usable (%s). Simulation mode only.", _IMPORT_ERROR)


class SDRError(RuntimeError):
    """Raised when the SDR cannot be opened or read."""


@dataclass
class SDRConfig:
    center_freq: float = 100e6          # Hz
    sample_rate: float = 2.4e6          # Hz (2.4e6 is stable on most dongles)
    gain: Union[float, str] = "auto"    # dB or "auto"
    freq_correction_ppm: int = 0
    num_samples: int = 256 * 1024       # must be a multiple of 256


# Fake transmitters used in simulation mode: (absolute frequency Hz, amplitude)
_SIM_SIGNALS = [
    (100.3e6, 0.20),
    (100.9e6, 0.12),
    (433.92e6, 0.15),
    (868.3e6, 0.10),
]


_SIM_ROGUE_FREQ = 101.7e6   # where the injected test anomaly appears


class RTLSDRDevice:
    """Thin, safe wrapper around an RTL-SDR (or a simulated one)."""

    def __init__(
        self,
        config: Optional[SDRConfig] = None,
        simulate: bool = False,
        device_index: int = 0,
    ) -> None:
        self.config = config or SDRConfig()
        self.simulate = simulate
        self.device_index = device_index
        self.inject_anomaly = False     # simulation only: adds a rogue burst
        self._sdr = None
        self._rng = np.random.default_rng()
        self._sample_counter = 0

    # ------------------------------------------------------------------ #
    # lifecycle
    # ------------------------------------------------------------------ #
    @staticmethod
    def is_available() -> bool:
        return RTLSDR_AVAILABLE

    def open(self) -> "RTLSDRDevice":
        if self.simulate:
            logger.info("RTL-SDR running in SIMULATION mode")
            return self
        if not RTLSDR_AVAILABLE:
            raise SDRError(
                f"RTL-SDR driver not loadable ({_IMPORT_ERROR}). "
                "Install pyrtlsdr and put librtlsdr.dll + libusb-1.0.dll in a 'drivers' folder, "
                "or tick Simulation."
            )
        try:
            self._sdr = RtlSdr(device_index=self.device_index)
            self._apply_config()
        except Exception as exc:
            self._sdr = None
            raise SDRError(f"Could not open RTL-SDR: {exc}") from exc
        logger.info("RTL-SDR opened (index %d)", self.device_index)
        return self

    def close(self) -> None:
        if self._sdr is not None:
            try:
                self._sdr.close()
            finally:
                self._sdr = None
                logger.info("RTL-SDR closed")

    def __enter__(self) -> "RTLSDRDevice":
        return self.open()

    def __exit__(self, *exc_info) -> None:
        self.close()

    @property
    def is_open(self) -> bool:
        return self.simulate or self._sdr is not None

    # ------------------------------------------------------------------ #
    # configuration
    # ------------------------------------------------------------------ #
    def _apply_config(self) -> None:
        c = self.config
        self._sdr.sample_rate = c.sample_rate
        self._sdr.center_freq = c.center_freq
        if c.freq_correction_ppm:
            self._sdr.freq_correction = c.freq_correction_ppm
        self._sdr.gain = c.gain

    def set_center_freq(self, freq_hz: float) -> None:
        self.config.center_freq = float(freq_hz)
        if self._sdr is not None:
            self._sdr.center_freq = self.config.center_freq

    def set_gain(self, gain: Union[float, str]) -> None:
        self.config.gain = gain
        if self._sdr is not None:
            self._sdr.gain = gain

    # ------------------------------------------------------------------ #
    # acquisition
    # ------------------------------------------------------------------ #
    def read_samples(self, num_samples: Optional[int] = None) -> np.ndarray:
        """Return ``num_samples`` complex IQ samples (values roughly -1..1)."""
        if not self.is_open:
            raise SDRError("Device is not open. Call open() first.")
        n = num_samples or self.config.num_samples
        if n % 256:
            raise ValueError("num_samples must be a multiple of 256")

        if self.simulate:
            return self._simulate(n)
        try:
            return np.asarray(self._sdr.read_samples(n), dtype=np.complex64)
        except Exception as exc:
            raise SDRError(f"Read failed: {exc}") from exc

    def _simulate(self, n: int) -> np.ndarray:
        fs = self.config.sample_rate
        fc = self.config.center_freq
        t = (np.arange(n) + self._sample_counter) / fs
        self._sample_counter += n

        noise = (self._rng.normal(size=n) + 1j * self._rng.normal(size=n)) * 0.01
        iq = noise.astype(np.complex128)

        for freq, amp in _SIM_SIGNALS:
            offset = freq - fc
            if abs(offset) < 0.45 * fs:          # only if inside the visible band
                iq += amp * np.exp(2j * np.pi * offset * t)

        if self.inject_anomaly:                  # strong unknown carrier + wideband junk
            rogue_offset = _SIM_ROGUE_FREQ - fc  # fixed absolute frequency, like a real rogue TX
            if abs(rogue_offset) < 0.45 * fs:
                iq += 0.5 * np.exp(2j * np.pi * rogue_offset * t)
            iq += (self._rng.normal(size=n) + 1j * self._rng.normal(size=n)) * 0.03

        return iq.astype(np.complex64)