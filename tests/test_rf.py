def test_rf_module_exists():
    from app.hardware.rtl_sdr import RTLSDRController
    assert RTLSDRController is not None
