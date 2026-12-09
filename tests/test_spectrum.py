from app.hardware.rtl_sdr import RTLSDRDevice, SDRConfig
from app.monitoring.spectrum import FEATURE_NAMES, SpectrumAnalyzer


def test_simulated_sdr_produces_features():
    config = SDRConfig(center_freq=100e6, sample_rate=2.4e6, num_samples=65536)
    with RTLSDRDevice(config, simulate=True) as sdr:
        analyzer = SpectrumAnalyzer()
        frame = analyzer.sweep(sdr, 99.2e6, 100.8e6)
        features = analyzer.extract_features(frame)

    assert len(frame.freqs_hz) > 0
    assert list(features) == FEATURE_NAMES
