import pytest

from app.monitoring.wifi_scanner import AccessPoint, WiFiScanner, find_suspicious

NETSH = """
SSID 1 : HomeNet
    Authentication          : WPA2-Personal
    Encryption              : CCMP
    BSSID 1                 : AA:BB:CC:DD:EE:01
         Signal             : 80%
         Channel            : 6
SSID 2 : HomeNet
    Authentication          : Open
    Encryption              : None
    BSSID 1                 : aa:bb:cc:dd:ee:99
         Signal             : 60%
         Channel            : 36
"""


def test_parse_netsh_output():
    aps = WiFiScanner._parse_netsh(NETSH)
    assert [a.bssid for a in aps] == ["aa:bb:cc:dd:ee:01", "aa:bb:cc:dd:ee:99"]
    assert aps[0].signal_dbm == -60 and aps[0].band == "2.4 GHz"
    assert aps[1].band == "5 GHz" and aps[1].is_open


def test_evil_twin_and_open_network_warnings():
    warnings = " ".join(find_suspicious(WiFiScanner._parse_netsh(NETSH))).lower()
    assert "evil twin" in warnings and "open network" in warnings


def test_clean_network_has_no_warnings():
    ap = AccessPoint("Safe", "aa:bb:cc:00:00:01", 1, -50.0, "WPA2/CCMP")
    assert find_suspicious([ap]) == []


def test_parse_netsh_tolerates_case_and_hidden_ssid():
    output = """
ssid 1 : 
    authentication : Open
    encryption : None
    bssid 1 : 00:11:22:33:44:55
         signal : 42%
         channel : 11
"""
    aps = WiFiScanner._parse_netsh(output)
    assert len(aps) == 1
    assert aps[0].ssid == "<hidden>"
    assert aps[0].bssid == "00:11:22:33:44:55"
    assert aps[0].channel == 11
    assert aps[0].is_open


def test_scan_retries_before_reporting_no_networks(monkeypatch):
    """Windows sometimes returns an empty list first; the scanner must try again."""
    import subprocess

    from app.monitoring import wifi_scanner as ws

    answers = ["", "", NETSH]
    calls = []

    def fake_run(self, args, timeout=15):
        calls.append(args[0])
        return subprocess.CompletedProcess(args, 0, stdout=answers[min(len(calls) - 1, 2)], stderr="")

    monkeypatch.setattr(ws.WiFiScanner, "_run_windows_command", fake_run)
    monkeypatch.setattr(ws.WiFiScanner, "_windows_diagnostics", lambda self: "")
    monkeypatch.setattr(ws, "trigger_wlan_scan", lambda: False)
    monkeypatch.setattr(ws.time, "sleep", lambda s: None)

    scanner = ws.WiFiScanner(backend="netsh")
    assert len(scanner._scan_netsh()) == 2 and len(calls) == 3


def test_scan_gives_up_after_all_attempts(monkeypatch):
    import subprocess

    from app.monitoring import wifi_scanner as ws

    monkeypatch.setattr(ws.WiFiScanner, "_run_windows_command",
                        lambda self, args, timeout=15: subprocess.CompletedProcess(args, 0, stdout="", stderr=""))
    monkeypatch.setattr(ws.WiFiScanner, "_windows_diagnostics", lambda self: "interface: disconnected")
    monkeypatch.setattr(ws, "trigger_wlan_scan", lambda: False)
    monkeypatch.setattr(ws.time, "sleep", lambda s: None)
    scanner = ws.WiFiScanner(backend="netsh")
    assert scanner._scan_netsh() == [] and "disconnected" in scanner.last_raw


def test_permission_error_is_not_retried(monkeypatch):
    import subprocess

    from app.monitoring import wifi_scanner as ws

    calls = []

    def fake_run(self, args, timeout=15):
        calls.append(1)
        return subprocess.CompletedProcess(args, 1, stdout="", stderr="location permission is required")

    monkeypatch.setattr(ws.WiFiScanner, "_run_windows_command", fake_run)
    monkeypatch.setattr(ws.WiFiScanner, "_windows_diagnostics", lambda self: "")
    monkeypatch.setattr(ws, "trigger_wlan_scan", lambda: False)
    monkeypatch.setattr(ws.time, "sleep", lambda s: None)
    with pytest.raises(ws.WiFiScanError):
        ws.WiFiScanner(backend="netsh")._scan_netsh()
    assert len(calls) == 1
