import pytest

from app.hardware.rtl_sdr import RTLSDRDevice, SDRConfig, SDRError


def test_simulated_device_returns_iq_samples():
    with RTLSDRDevice(SDRConfig(num_samples=4096), simulate=True) as sdr:
        samples = sdr.read_samples()
    assert samples.shape == (4096,) and samples.dtype.kind == "c"


def test_sample_count_must_be_multiple_of_256():
    with RTLSDRDevice(simulate=True) as sdr:
        with pytest.raises(ValueError):
            sdr.read_samples(1000)


def test_reading_a_closed_device_fails_cleanly():
    with pytest.raises(SDRError):
        RTLSDRDevice().read_samples(256)
