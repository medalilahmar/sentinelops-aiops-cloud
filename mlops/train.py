#!/usr/bin/env python3
"""
SentinelOps - Entraînement et évaluation (semaine 5)
LSTM autoencoder vs Isolation Forest, split par run, seuil calibré sur val,
score final mesuré une seule fois sur test.

Usage :
  python mlops/train.py --smoke                 # test à blanc (données synthétiques)
  python mlops/train.py                         # entraînement réel
  python mlops/train.py --use-slow-ratio        # variante : demo_slow_ratio à la place de p95
  python mlops/train.py --mlflow --mlflow-uri http://localhost:5000
"""
import argparse
import json
import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, TensorDataset
from sklearn.ensemble import IsolationForest
from sklearn.metrics import (confusion_matrix, f1_score, precision_score,
                             recall_score, roc_auc_score)
from sklearn.preprocessing import StandardScaler

# demo_memory_bytes et demo_cpu_spike sont volontairement EXCLUES (quasi-étiquettes)
BASE_FEATURES = [
    "demo_requests_rate", "demo_errors_rate", "demo_p95_latency",
    "container_cpu_rate", "container_mem_bytes",
    "container_net_rx", "container_net_tx",
]
REQUIRED_COLS = ["timestamp", "run_id", "label"]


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


def make_windows(df, feats, scaler, window):
    """Fenêtres glissantes DANS chaque run (jamais à cheval sur deux runs).
    Une fenêtre est anormale si au moins un de ses points l'est."""
    X, y = [], []
    for _, g in df.sort_values("timestamp").groupby("run_id"):
        v = scaler.transform(g[feats])
        lab = g["label"].values
        for i in range(len(g) - window + 1):
            X.append(v[i:i + window])
            y.append(int(lab[i:i + window].max()))
    return np.array(X, dtype=np.float32), np.array(y)


def best_threshold(scores, y):
    """Seuil qui maximise le F1 sur val."""
    best_t, best_f = None, -1.0
    for t in np.unique(np.percentile(scores, np.linspace(50, 99.5, 200))):
        f = f1_score(y, (scores > t).astype(int), zero_division=0)
        if f > best_f:
            best_t, best_f = t, f
    return float(best_t), float(best_f)


def evaluate(scores, y, t):
    pred = (scores > t).astype(int)
    return {
        "precision": float(precision_score(y, pred, zero_division=0)),
        "recall": float(recall_score(y, pred, zero_division=0)),
        "f1": float(f1_score(y, pred, zero_division=0)),
        "auc": float(roc_auc_score(y, scores)) if len(set(y)) > 1 else float("nan"),
        "confusion": confusion_matrix(y, pred, labels=[0, 1]).tolist(),
    }


def smoke_data(feats):
    """Données synthétiques : 8 runs, 4 points d'anomalie évidents par run."""
    rng = np.random.default_rng(0)
    rows = []
    for run in range(1, 9):
        split = "train" if run <= 4 else "val" if run <= 6 else "test"
        for k in range(60):
            a = 1 if 40 <= k < 44 else 0
            r = {"timestamp": k * 15, "run_id": run, "label": a, "split": split}
            for f in feats:
                r[f] = rng.normal(1, 0.1) + a * 3
            rows.append(r)
    d = pd.DataFrame(rows)
    return [d[d.split == s].copy() for s in ("train", "val", "test")]


def load_real(data_dir, feats):
    d = Path(data_dir)
    out = []
    for s in ("train", "val", "test"):
        p = d / f"{s}.csv"
        if not p.exists():
            sys.exit(f"❌ {p} introuvable : lance d'abord scripts/prepare_dataset.py")
        df = pd.read_csv(p)
        missing = [c for c in REQUIRED_COLS + feats if c not in df.columns]
        if missing:
            sys.exit(f"❌ colonnes manquantes dans {p.name} : {missing}\n"
                     f"   (ancien format ? régénère avec scripts/prepare_dataset.py)")
        out.append(df)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--data-dir", default="mlops/data/processed")
    ap.add_argument("--out-dir", default="mlops/models")
    ap.add_argument("--window", type=int, default=10)
    ap.add_argument("--epochs", type=int, default=100)
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--use-slow-ratio", action="store_true",
                    help="demo_slow_ratio à la place de demo_p95_latency")
    ap.add_argument("--threads", type=int, default=0, help="limite les threads CPU (0 = défaut)")
    ap.add_argument("--smoke", action="store_true", help="test à blanc sur données synthétiques")
    ap.add_argument("--mlflow", action="store_true", help="logger les résultats dans MLflow")
    ap.add_argument("--mlflow-uri", default=None, help="ex: http://localhost:5000")
    ap.add_argument("--experiment", default="sentinelops-anomaly")
    a = ap.parse_args()

    if a.threads:
        torch.set_num_threads(a.threads)
    torch.manual_seed(42)
    np.random.seed(42)

    feats = [("demo_slow_ratio" if a.use_slow_ratio and f == "demo_p95_latency" else f)
             for f in BASE_FEATURES]

    if a.smoke:
        tr, va, te = smoke_data(feats)
        a.epochs = min(a.epochs, 5)
    else:
        tr, va, te = load_real(a.data_dir, feats)

    for df in (tr, va, te):
        df[feats] = df[feats].fillna(0).astype(float)

    # Scaler ajusté sur le train normal uniquement
    scaler = StandardScaler().fit(tr.loc[tr["label"] == 0, feats])

    Xtr, ytr = make_windows(tr, feats, scaler, a.window)
    Xva, yva = make_windows(va, feats, scaler, a.window)
    Xte, yte = make_windows(te, feats, scaler, a.window)
    Xn = Xtr[ytr == 0]  # entraînement : fenêtres 100 % normales

    print(f"features : {feats}")
    print(f"train normal {Xn.shape} | val {Xva.shape} anomalies={int(yva.sum())} "
          f"| test {Xte.shape} anomalies={int(yte.sum())}")
    if len(Xn) == 0:
        sys.exit("❌ aucune fenêtre normale dans train")
    if yva.sum() == 0 or yte.sum() == 0:
        sys.exit("❌ pas d'anomalie dans val ou test : vérifie prepare_dataset.py")

    # ---------- Baseline : Isolation Forest ----------
    flat = lambda X: X.reshape(len(X), -1)
    iso = IsolationForest(n_estimators=200, random_state=42).fit(flat(Xn))
    s_va_if = -iso.score_samples(flat(Xva))
    s_te_if = -iso.score_samples(flat(Xte))
    t_if, f1_val_if = best_threshold(s_va_if, yva)
    m_if = evaluate(s_te_if, yte, t_if)

    # ---------- LSTM autoencoder ----------
    model = LSTMAutoencoder(len(feats))
    opt = torch.optim.Adam(model.parameters(), lr=a.lr)
    crit = nn.MSELoss()
    loader = DataLoader(TensorDataset(torch.from_numpy(Xn)),
                        batch_size=a.batch_size, shuffle=True)

    losses = []
    for ep in range(a.epochs):
        model.train()
        tot = 0.0
        for (b,) in loader:
            opt.zero_grad()
            loss = crit(model(b), b)
            loss.backward()
            opt.step()
            tot += loss.item()
        losses.append(tot / len(loader))
        if (ep + 1) % 10 == 0 or a.smoke:
            print(f"epoch {ep + 1:3d}/{a.epochs} | loss {losses[-1]:.6f}")

    model.eval()

    def recon_err(X):
        with torch.no_grad():
            t = torch.from_numpy(X)
            return torch.mean((model(t) - t) ** 2, dim=(1, 2)).numpy()

    t_ls, f1_val_ls = best_threshold(recon_err(Xva), yva)
    m_ls = evaluate(recon_err(Xte), yte, t_ls)

    # ---------- Résultats ----------
    print(f"\nF1 sur val  | IsoForest {f1_val_if:.3f} | LSTM {f1_val_ls:.3f}")
    print(f"\n{'TEST':<10}{'IsoForest':>12}{'LSTM':>12}")
    for k in ("precision", "recall", "f1", "auc"):
        print(f"{k:<10}{m_if[k]:>12.3f}{m_ls[k]:>12.3f}")
    print("confusion IsoForest :", m_if["confusion"])
    print("confusion LSTM      :", m_ls["confusion"])
    print("(scores préliminaires : peu d'épisodes d'anomalie)")

    results = {
        "isolation_forest": m_if,
        "lstm_autoencoder": m_ls,
        "threshold_iforest": t_if,
        "threshold_lstm": t_ls,
        "window": a.window,
        "features": feats,
        "n_windows": {"train_normal": int(len(Xn)), "val": int(len(Xva)), "test": int(len(Xte))},
        "n_anomaly_windows": {"val": int(yva.sum()), "test": int(yte.sum())},
        "note": "scores préliminaires : peu d'épisodes d'anomalie",
    }

    if a.smoke:
        print("\n✅ smoke OK (rien n'est sauvegardé)")
        return

    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), out / "lstm_autoencoder.pt")
    with open(out / "scaler.pkl", "wb") as f:
        pickle.dump(scaler, f)
    with open(out / "isolation_forest.pkl", "wb") as f:
        pickle.dump(iso, f)
    with open(out / "results.json", "w") as f:
        json.dump(results, f, indent=2)
    print(f"\n✅ sauvegardé dans {out}/")

    if a.mlflow:
        import mlflow
        if a.mlflow_uri:
            mlflow.set_tracking_uri(a.mlflow_uri)
        mlflow.set_experiment(a.experiment)
        with mlflow.start_run(run_name="lstm_vs_iforest"):
            mlflow.log_params({"window": a.window, "epochs": a.epochs,
                               "batch_size": a.batch_size, "lr": a.lr,
                               "features": ",".join(feats)})
            for name, m in (("iforest", m_if), ("lstm", m_ls)):
                for k in ("precision", "recall", "f1", "auc"):
                    mlflow.log_metric(f"{name}_{k}", m[k])
            for i, l in enumerate(losses):
                mlflow.log_metric("lstm_train_loss", l, step=i)
            mlflow.log_artifacts(str(out))
        print("✅ run MLflow enregistré")


if __name__ == "__main__":
    main()