import argparse
import csv
import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

PROM_URL = "http://localhost:9090"
MAX_POINTS = 11000  # limite Prometheus par série

# Placeholders remplacés via .replace() (évite les conflits avec les {} PromQL)
CONTAINER = 'container!="",container!="POD"'
QUERIES_TEMPLATE = {
    # --- Métriques applicatives (optionnelles : spécifiques à demo-app) ---
    "demo_requests_rate":  'sum(rate(demo_requests_total{job="kubernetes-pods",pod=~"__POD__",namespace=~"__NS__"}[__WIN__])) or vector(0)',
    "demo_errors_rate":    'sum(rate(demo_requests_total{job="kubernetes-pods",pod=~"__POD__",namespace=~"__NS__",status=~"5.."}[__WIN__])) or vector(0)',
    "demo_memory_bytes":   'sum(demo_memory_usage_bytes{job="kubernetes-pods",pod=~"__POD__",namespace=~"__NS__"})',
    "demo_cpu_spike":      'sum(demo_cpu_spike_active{job="kubernetes-pods",pod=~"__POD__",namespace=~"__NS__"})',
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


def query_range(prom_url, query, start, end, step):
    params = urllib.parse.urlencode(
        {"query": query, "start": start, "end": end, "step": step})
    url = f"{prom_url}/api/v1/query_range?{params}"
    try:
        with urllib.request.urlopen(url, timeout=30) as resp:
            data = json.load(resp)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode(errors='replace')[:200]}")
    if data["status"] != "success":
        raise RuntimeError(f"Prometheus error: {data}")
    result = data["data"]["result"]
    if not result:
        return []
    return [(float(ts), float(val)) for ts, val in result[0]["values"]
            if not math.isnan(float(val))]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--label", default="normal", choices=["normal", "anomaly"])
    p.add_argument("--duration", type=int, default=300)
    p.add_argument("--step", type=int, default=15)
    p.add_argument("--rate-window", default="2m", help="Fenêtre rate() (>= 2x scrape interval)")
    p.add_argument("--prom-url", default=PROM_URL)
    p.add_argument("--pod-pattern", default=".*", help="Regex pods (défaut: tous)")
    p.add_argument("--namespace", default=".*", help="Regex namespaces (défaut: tous)")
    p.add_argument("--out", required=True)
    args = p.parse_args()

    if args.duration / args.step > MAX_POINTS:
        p.error(f"duration/step dépasse {MAX_POINTS} points ; augmentez --step")

    queries = {n: build_query(t, args.pod_pattern, args.namespace, args.rate_window)
               for n, t in QUERIES_TEMPLATE.items()}

    end = time.time()
    start = end - args.duration
    print(f"Export {args.label} de {args.duration}s")
    print(f"Pod pattern: {args.pod_pattern}  |  Namespace: {args.namespace}")

    series_by_name = {}
    for name, q in queries.items():
        print(f"  - {name} ...", end=" ", flush=True)
        try:
            s = query_range(args.prom_url, q, start, end, args.step)
            series_by_name[name] = dict(s)
            print(f"{len(s)} points")
        except Exception as e:
            print(f"ERREUR: {e}")
            series_by_name[name] = {}

    all_ts = sorted({ts for d in series_by_name.values() for ts in d})
    print(f"{len(all_ts)} timestamps uniques")

    with open(args.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["timestamp", "iso_time"] + list(queries) + ["label"])
        for ts in all_ts:
            row = [int(ts), datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()]
            row += [series_by_name[n].get(ts, "") for n in queries]
            row.append(args.label)
            w.writerow(row)
    print(f"✅ CSV écrit: {args.out}")


if __name__ == "__main__":
    main()