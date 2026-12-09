"""AI detectors: they must stay quiet on normal sweeps and react to a rogue signal."""
import numpy as np
import pytest

from app.ai.anomaly_detection import AnomalyDetector, BandBaseline, DetectorState
from app.hardware.rtl_sdr import RTLSDRDevice, SDRConfig
from app.monitoring.spectrum import SpectrumAnalyzer

BAND = (99e6, 102e6)


@pytest.fixture(scope="module")
def trained():
    analyzer = SpectrumAnalyzer()
    detector, baseline = AnomalyDetector(), BandBaseline()
    sdr = RTLSDRDevice(SDRConfig(num_samples=64 * 1024), simulate=True).open()
    for _ in range(40):
        frame = analyzer.sweep(sdr, *BAND)
        detector.process(analyzer.extract_features(frame))
        baseline.process(frame)
    yield analyzer, detector, baseline, sdr
    sdr.close()


def test_learning_phase_then_monitoring(trained):
    _, detector, baseline, _ = trained
    assert detector.is_ready and baseline.ready


def test_no_false_alarms_on_normal_sweeps(trained):
    analyzer, detector, baseline, sdr = trained
    sdr.inject_anomaly = False
    flagged = events = 0
    for _ in range(40):
        frame = analyzer.sweep(sdr, *BAND)
        result = detector.process(analyzer.extract_features(frame))
        assert result.state == DetectorState.MONITORING
        flagged += result.raw_flag
        events += bool(baseline.process(frame))
    assert flagged == 0 and events == 0


def test_rogue_signal_is_found_at_the_right_frequency(trained):
    analyzer, detector, baseline, sdr = trained
    sdr.inject_anomaly = True
    found, confirmed = [], 0
    for _ in range(6):
        frame = analyzer.sweep(sdr, *BAND)
        confirmed += detector.process(analyzer.extract_features(frame)).is_anomaly
        found += baseline.process(frame)
    sdr.inject_anomaly = False
    assert confirmed >= 1
    assert found and abs(found[0].freq_hz - 101.7e6) < 0.05e6


def test_click_verdicts(trained):
    analyzer, _, baseline, sdr = trained
    sdr.inject_anomaly = True
    frame = analyzer.sweep(sdr, *BAND)
    sdr.inject_anomaly = False
    mhz = frame.freqs_hz / 1e6

    def verdict(at):
        k = int(np.argmin(np.abs(mhz - at)))
        return baseline.check_point(frame.freqs_hz[k], frame.power_db[k])

    assert verdict(101.7).is_new                       # the rogue carrier
    assert not verdict(100.3).is_new                   # a known station
    assert "known signal" in verdict(100.3).text


def test_baseline_resets_when_the_band_changes(trained):
    analyzer, _, _, sdr = trained
    other = BandBaseline()
    other.process(analyzer.sweep(sdr, 99e6, 102e6))
    other.process(analyzer.sweep(sdr, 103e6, 106e6))
    assert other.progress == pytest.approx(1 / other.min_frames)


def test_detector_needs_enough_training_rows():
    with pytest.raises(ValueError):
        AnomalyDetector().fit(np.zeros((3, 8)))
