#!/usr/bin/env python3
"""Export de métriques Prometheus -> CSV (demo-app + cAdvisor).

Exemples :
  # les 5 dernières minutes
  python3 scripts/export_metrics.py --label normal --duration 300 \
      --pod-pattern "demo-app.*" --namespace default --out normal.csv

  # une plage précise (epoch), utilisée après collect_sessions.sh
  python3 scripts/export_metrics.py --label raw --rate-window 1m --step 15 \
      --pod-pattern "demo-app.*" --namespace default \
      --start 1764000000 --end 1764008000 --out mlops/data/raw/session_raw.csv
"""
import argparse
import csv
import json
import math
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

PROM_URL = "http://localhost:9090"
MAX_POINTS = 11000  # limite Prometheus par requête et par série

# Placeholders remplacés via .replace() (évite les conflits avec les {} PromQL)
CONTAINER = 'container!="",container!="POD"'
SEL = 'job="kubernetes-pods",pod=~"__POD__",namespace=~"__NS__"'

QUERIES_TEMPLATE = {
    # --- Métriques applicatives (demo-app) ---
    "demo_requests_rate": 'sum(rate(demo_requests_total{' + SEL + '}[__WIN__])) or vector(0)',
    "demo_errors_rate":   'sum(rate(demo_requests_total{' + SEL + ',status=~"5.."}[__WIN__])) or vector(0)',
    # Latence : rend visible le scénario "latency" (invisible dans les autres métriques)
    "demo_p95_latency":   'histogram_quantile(0.95, sum(rate(demo_request_duration_seconds_bucket{' + SEL + '}[__WIN__])) by (le))',
    # Part des requêtes > 1 s (nécessite un bucket le="1.0" ; colonne vide sinon)
    "demo_slow_ratio":    '1 - (sum(rate(demo_request_duration_seconds_bucket{' + SEL + ',le="1.0"}[__WIN__])) '
                          '/ sum(rate(demo_request_duration_seconds_count{' + SEL + '}[__WIN__])))',
    # Jauges : max() et non sum(), pour ne pas doubler pendant un rollout (2 pods)
    "demo_memory_bytes":  'max(demo_memory_usage_bytes{' + SEL + '})',
    # Drapeau posé par le chaos lui-même : NE PAS l'utiliser comme feature du modèle
    "demo_cpu_spike":     'max(demo_cpu_spike_active{' + SEL + '})',
    # --- Métriques conteneur (cAdvisor) ---
    "container_cpu_rate":  'sum(rate(container_cpu_usage_seconds_total{pod=~"__POD__",namespace=~"__NS__",__C__}[__WIN__]))',
    "container_mem_bytes": 'sum(container_memory_working_set_bytes{pod=~"__POD__",namespace=~"__NS__",__C__})',
    "container_net_rx":    'sum(rate(container_network_receive_bytes_total{pod=~"__POD__",namespace=~"__NS__"}[__WIN__]))',
    "container_net_tx":    'sum(rate(container_network_transmit_bytes_total{pod=~"__POD__",namespace=~"__NS__"}[__WIN__]))',
}


def build_query(template, pod_pattern, namespace, window):
    return (template.replace("__POD__", pod_pattern)
                    .replace("__NS__", namespace)
                    .replace("__WIN__", window)
                    .replace("__C__", CONTAINER))


def http_json(url, timeout=60, retries=3):
    """GET JSON avec quelques essais (port-forward parfois capricieux)."""
    last = None
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")[:200]
            raise RuntimeError(f"HTTP {e.code}: {body}")  # erreur de requête : inutile de réessayer
        except Exception as e:  # réseau / timeout
            last = e
            time.sleep(2 * attempt)
    raise RuntimeError(f"Prometheus injoignable : {last}")


def check_prometheus(prom_url):
    try:
        with urllib.request.urlopen(f"{prom_url}/-/healthy", timeout=5):
            return
    except Exception as e:
        sys.exit(f"❌ Prometheus injoignable sur {prom_url} ({e}).\n"
                 "   Lancez : kubectl port-forward -n monitoring svc/prometheus 9090:9090 &")


def query_range(prom_url, query, start, end, step):
    """Retourne {timestamp: valeur}. Découpe les longues plages en tranches."""
    out = {}
    chunk = step * (MAX_POINTS - 1)
    t = start
    while t <= end:
        t2 = min(t + chunk, end)
        params = urllib.parse.urlencode(
            {"query": query, "start": t, "end": t2, "step": step})
        data = http_json(f"{prom_url}/api/v1/query_range?{params}")
        if data["status"] != "success":
            raise RuntimeError(f"Prometheus error: {data}")
        result = data["data"]["result"]
        if len(result) > 1:
            print(f"(⚠ {len(result)} séries, la première est utilisée)", end=" ")
        if result:
            for ts, val in result[0]["values"]:
                v = float(val)
                if not (math.isnan(v) or math.isinf(v)):
                    out[float(ts)] = v
        t = t2 + step
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--label", default="normal", choices=["normal", "anomaly", "raw"],
                   help="'raw' = pas d'étiquette (étiquetage fait ensuite via events.csv)")
    p.add_argument("--duration", type=int, default=300, help="secondes avant --end (défaut: 300)")
    p.add_argument("--start", type=float, help="début, epoch en secondes")
    p.add_argument("--end", type=float, help="fin, epoch en secondes (défaut: maintenant)")
    p.add_argument("--step", type=int, default=15, help="pas en secondes (défaut: 15)")
    p.add_argument("--rate-window", default="2m",
                   help="fenêtre rate() (>= 2x l'intervalle de scrape ; 1m si scrape 15s)")
    p.add_argument("--prom-url", default=PROM_URL)
    p.add_argument("--pod-pattern", default=".*", help="regex pods (défaut: tous)")
    p.add_argument("--namespace", default=".*", help="regex namespaces (défaut: tous)")
    p.add_argument("--out", required=True)
    args = p.parse_args()

    if args.step <= 0:
        p.error("--step doit être > 0")

    end = args.end if args.end is not None else time.time()
    start = args.start if args.start is not None else end - args.duration
    if end <= start:
        p.error("--end doit être postérieur à --start")

    # aligne sur le pas pour des timestamps propres et réguliers
    start = math.floor(start / args.step) * args.step
    end = math.floor(end / args.step) * args.step

    check_prometheus(args.prom_url)

    queries = {n: build_query(t, args.pod_pattern, args.namespace, args.rate_window)
               for n, t in QUERIES_TEMPLATE.items()}

    print(f"Export {args.label} : {int(end - start)}s "
          f"({datetime.fromtimestamp(start, tz=timezone.utc):%Y-%m-%d %H:%M:%S} → "
          f"{datetime.fromtimestamp(end, tz=timezone.utc):%H:%M:%S} UTC)")
    print(f"Pod pattern: {args.pod_pattern}  |  Namespace: {args.namespace}  |  "
          f"step={args.step}s  |  rate window={args.rate_window}")

    series_by_name, empty = {}, []
    for name, q in queries.items():
        print(f"  - {name} ...", end=" ", flush=True)
        try:
            s = query_range(args.prom_url, q, start, end, args.step)
            series_by_name[name] = s
            print(f"{len(s)} points")
            if not s:
                empty.append(name)
        except Exception as e:
            print(f"ERREUR: {e}")
            series_by_name[name] = {}
            empty.append(name)

    all_ts = sorted({ts for d in series_by_name.values() for ts in d})
    print(f"{len(all_ts)} timestamps uniques")
    if not all_ts:
        sys.exit("❌ Aucune donnée : vérifiez --pod-pattern, --namespace et la plage de temps.")

    header = ["timestamp", "iso_time"] + list(queries)
    if args.label != "raw":
        header.append("label")

    with open(args.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        for ts in all_ts:
            row = [int(ts), datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()]
            row += [series_by_name[n].get(ts, "") for n in queries]
            if args.label != "raw":
                row.append(args.label)
            w.writerow(row)

    print(f"✅ CSV écrit: {args.out} ({len(all_ts)} lignes)")
    if empty:
        print(f"⚠ Colonnes vides : {', '.join(empty)}")


if __name__ == "__main__":
    main()