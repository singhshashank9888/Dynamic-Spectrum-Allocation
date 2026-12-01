def test_anomaly_detector_exists():
    from app.ai.anomaly_detection import AnomalyDetector
    assert AnomalyDetector is not None
