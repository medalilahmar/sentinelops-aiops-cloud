#!/usr/bin/env python3
"""SentinelOps anomaly-detector API.

Charge un LSTM autoencoder (ou fallback Isolation Forest) et expose :
  GET  /health       - health check
  POST /predict      - prédiction sur une séquence de mesures
  GET  /metrics      - métriques Prometheus
"""
import os
import pickle
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST, REGISTRY
from fastapi.responses import Response
from sklearn.preprocessing import StandardScaler

# ---------- Configuration ----------
MODEL_DIR = Path(os.getenv("MODEL_DIR", "/models"))
FEATURES = [
    "demo_requests_rate", "demo_errors_rate", "demo_p95_latency",
    "container_cpu_rate", "container_mem_bytes",
    "container_net_rx", "container_net_tx",
]
WINDOW = int(os.getenv("WINDOW", "10"))
THRESHOLD = float(os.getenv("THRESHOLD", "0.05"))


# ---------- Modèle ----------
class LSTMAutoencoder(nn.Module):
    def __init__(self, n_features, hidden_size=32, latent_size=8):
        super().__init__()
        self.encoder = nn.LSTM(n_features, hidden_size, batch_first=True)
        self.enc_fc = nn.Linear(hidden_size, latent_size)
        self.dec_fc = nn.Linear(latent_size, hidden_size)
        self.decoder = nn.LSTM(hidden_size, n_features, batch_first=True)

    def forward(self, x):
        _, (h, _) = self.encoder(x)
        z = self.enc_fc(h.squeeze(0))
        h2 = self.dec_fc(z).unsqueeze(1).repeat(1, x.size(1), 1)
        out, _ = self.decoder(h2)
        return out


# ---------- État global (chargé au démarrage) ----------
model = None
scaler = None
model_ready = False


def load_model():
    """Charge le modèle au démarrage (une seule fois)."""
    global model, scaler, model_ready
    model_path = MODEL_DIR / "lstm_autoencoder.pt"
    scaler_path = MODEL_DIR / "scaler.pkl"

    if not model_path.exists():
        print(f"⚠️  {model_path} introuvable — le service répondra mais renverra des prédictions aléatoires.")
        model = LSTMAutoencoder(len(FEATURES))
        scaler = StandardScaler().fit(np.zeros((2, len(FEATURES))))
        model_ready = False
        return

    model = LSTMAutoencoder(len(FEATURES))
    model.load_state_dict(torch.load(model_path, map_location="cpu"))
    model.eval()

    with open(scaler_path, "rb") as f:
        scaler = pickle.load(f)

    model_ready = True
    print(f"✅ Modèle chargé depuis {model_path}")


# ---------- Prometheus metrics ----------
PREDICTIONS = Counter("anomaly_predictions_total", "Total predictions", ["result"])
PREDICTION_ERROR = Histogram("anomaly_reconstruction_error", "Reconstruction error distribution")
REQUEST_LATENCY = Histogram("anomaly_request_duration_seconds", "Request latency")


# ---------- API ----------
app = FastAPI(title="SentinelOps anomaly-detector", version="0.1.0")


class PredictRequest(BaseModel):
    sequence: list[list[float]]  # shape (WINDOW, len(FEATURES))


class PredictResponse(BaseModel):
    is_anomaly: bool
    reconstruction_error: float
    threshold: float
    model_ready: bool

class AlertPayload(BaseModel):
    alerts: list[dict]



@app.get("/health")
def health():
    return {"status": "ok", "model_ready": model_ready}


@app.post("/predict", response_model=PredictResponse)
def predict(req: PredictRequest):
    seq = np.array(req.sequence, dtype=np.float32)
    if seq.shape != (WINDOW, len(FEATURES)):
        raise HTTPException(
            status_code=400,
            detail=f"Expected shape ({WINDOW}, {len(FEATURES)}), got {seq.shape}",
        )

    import time
    t0 = time.time()

    # Normalisation
    seq_scaled = scaler.transform(seq).reshape(1, WINDOW, len(FEATURES))

    # Reconstruction
    with torch.no_grad():
        x = torch.from_numpy(seq_scaled)
        out = model(x)
        err = float(torch.mean((out - x) ** 2).item())

    is_anomaly = err > THRESHOLD

    # Métriques
    PREDICTIONS.labels(result="anomaly" if is_anomaly else "normal").inc()
    PREDICTION_ERROR.observe(err)
    REQUEST_LATENCY.observe(time.time() - t0)

    return PredictResponse(
        is_anomaly=is_anomaly,
        reconstruction_error=err,
        threshold=THRESHOLD,
        model_ready=model_ready,
    )



@app.post("/alert")
def receive_alert(payload: AlertPayload):
    """Reçoit une alerte d'Alertmanager et renvoie une prédiction."""
    results = []
    for alert in payload.alerts:
        labels = alert.get("labels", {})
        annotations = alert.get("annotations", {})
        results.append({
            "alertname": labels.get("alertname"),
            "severity": labels.get("severity"),
            "summary": annotations.get("summary"),
            "status": alert.get("status"),
            "model_ready": model_ready,
        })
    return {"received": len(results), "alerts": results}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)


@app.on_event("startup")
def startup():
    load_model()