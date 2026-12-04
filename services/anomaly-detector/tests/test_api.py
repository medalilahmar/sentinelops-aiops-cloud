import os
os.environ["MODEL_DIR"] = "/tmp/test-models"

from fastapi.testclient import TestClient
from src.main import app

client = TestClient(app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert "status" in r.json()


def test_predict_shape():
    r = client.post("/predict", json={"sequence": [[0.1] * 7] * 10})
    assert r.status_code == 200
    data = r.json()
    assert "is_anomaly" in data
    assert "reconstruction_error" in data


def test_predict_wrong_shape():
    r = client.post("/predict", json={"sequence": [[0.1] * 7] * 5})
    assert r.status_code == 400


def test_metrics():
    r = client.get("/metrics")
    assert r.status_code == 200
    assert b"anomaly_predictions_total" in r.content