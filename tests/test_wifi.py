def test_wifi_scanner_exists():
    from app.monitoring.wifi_scanner import WiFiScanner
    assert WiFiScanner is not None
