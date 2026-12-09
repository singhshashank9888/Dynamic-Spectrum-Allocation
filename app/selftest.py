"""
app/selftest.py
---------------
Headless self-check: python -m app.main --selftest
(also: CogniShield.exe --selftest for the installed app)

Runs the whole pipeline without a window or hardware:
simulated SDR -> spectrum features -> AI learning and detection -> database,
plus the Wi-Fi parser. The result is printed AND written to
<user data folder>/selftest.txt, so it also works from the windowed .exe.
Exit code 0 = everything works.
"""
from __future__ import annotations

import logging
import tempfile
import time
from pathlib import Path
from typing import List

from app.paths import user_data_dir

_SAMPLE_NETSH = """
SSID 1 : SelfTestNet
    Authentication          : WPA2-Personal
    Encryption              : CCMP
    BSSID 1                 : aa:bb:cc:dd:ee:01
         Signal             : 80%
         Channel            : 6
"""


def run_selftest() -> int:
    lines: List[str] = []
    ok = True

    def check(name: str, passed: bool, detail: str = "", required: bool = True) -> None:
        nonlocal ok
        if required:
            ok &= passed
        tag = "PASS" if passed else ("FAIL" if required else "WARN")
        lines.append(f"[{tag}] {name}" + (f" - {detail}" if detail else ""))

    try:
        import numpy as np

        from app import __version__
        from app.ai.anomaly_detection import AnomalyDetector, BandBaseline
        from app.database.database import Database
        from app.hardware.rtl_sdr import RTLSDRDevice, SDRConfig
        from app.monitoring.spectrum import SpectrumAnalyzer
        from app.monitoring.wifi_scanner import WiFiScanner, find_suspicious

        lines.append(f"CogniShield {__version__} self-test")
        check("RTL-SDR driver loadable", RTLSDRDevice.is_available(),
              "" if RTLSDRDevice.is_available() else "not found: real hardware needs it, Simulation does not",
              required=False)

        analyzer = SpectrumAnalyzer()
        detector, baseline = AnomalyDetector(), BandBaseline()
        with RTLSDRDevice(SDRConfig(num_samples=64 * 1024), simulate=True) as sdr:
            for _ in range(40):
                frame = analyzer.sweep(sdr, 99e6, 102e6)
                features = analyzer.extract_features(frame)
                detector.process(features)
                baseline.process(frame)
            check("simulated spectrum + AI learning", detector.is_ready and baseline.ready)

            sdr.inject_anomaly = True
            confirmed = events = 0
            for _ in range(6):
                frame = analyzer.sweep(sdr, 99e6, 102e6)
                result = detector.process(analyzer.extract_features(frame))
                confirmed += result.is_anomaly
                events += bool(baseline.process(frame))
            check("AI detects an injected rogue signal", events >= 3 and confirmed >= 1,
                  f"baseline events {events}/6, confirmed anomalies {confirmed}")

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "selftest.db")
            db.add_spectrum_record(features, 99e6, 102e6, risk=1.0)
            db.add_alert("rf", "info", "selftest")
            check("database read/write", db.recent_features().shape == (1, 8) and db.count_alerts() == 1)
            db.close()

        with tempfile.TemporaryDirectory() as tmp:
            from app.security.auth import AuthManager
            db = Database(Path(tmp) / "auth.db")
            auth = AuthManager(db)
            code = auth.create_admin("selftest", "Self-test-123")
            check("admin login", auth.login("selftest", "Self-test-123") and not auth.login("selftest", "wrong")
                  and bool(code))
            db.close()

        aps = WiFiScanner._parse_netsh(_SAMPLE_NETSH)
        check("Wi-Fi parser", len(aps) == 1 and aps[0].channel == 6 and not find_suspicious(aps))
        import pyqtgraph, PySide6  # noqa: F401  (make sure the GUI libraries are bundled)
        check("GUI libraries present", True)
    except Exception as exc:                      # noqa: BLE001
        logging.getLogger(__name__).exception("self-test crashed")
        check("self-test ran without crashing", False, f"{type(exc).__name__}: {exc}")

    lines.append("RESULT: " + ("ALL OK" if ok else "FAILED"))
    text = "\n".join(lines)
    print(text)
    try:
        (user_data_dir() / "selftest.txt").write_text(text + f"\n{time.ctime()}\n", encoding="utf-8")
    except OSError:
        pass
    return 0 if ok else 1
