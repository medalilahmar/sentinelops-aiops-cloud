#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "$0")/.."
NORMAL=${1:-600}; CHAOS=${2:-60}; RECOVER=${3:-300}
EV=mlops/data/raw/events.csv
mkdir -p mlops/data/raw
[ -f "$EV" ] || echo "run_id,scenario,phase,start,end" > "$EV"

# train = runs 1-4, val = 5-6, test = 7-8
SCEN=(error memory cpu all latency memory error cpu)

for i in $(seq 1 ${#SCEN[@]}); do
  sc=${SCEN[$((i-1))]}
  echo "=== Run $i/${#SCEN[@]} : $sc ==="
  kubectl rollout restart deployment/demo-app
  kubectl rollout status deployment/demo-app --timeout=180s
  sleep 60   # laisse l'ancien pod disparaître

  pkill -f "kubectl port-forward svc/demo-app" 2>/dev/null || true   # ciblé : uniquement le nôtre
  sleep 2
  kubectl port-forward svc/demo-app 18080:5000 >/tmp/pf.log 2>&1 & PF=$!
  for _ in $(seq 15); do
    curl -sf --max-time 2 http://localhost:18080/ >/dev/null && break
    sleep 1
  done
  curl -sf --max-time 2 http://localhost:18080/ >/dev/null \
    || { echo "❌ demo-app injoignable (voir /tmp/pf.log)"; cat /tmp/pf.log; exit 1; }
  export BASE_URL=http://localhost:18080

  bash chaos/load.sh $((NORMAL+CHAOS+RECOVER)) & LOAD=$!

  s=$(date +%s); sleep "$NORMAL"; n=$(date +%s)
  echo "$i,$sc,normal,$s,$n" >> "$EV"

  if [ "$sc" = "all" ]; then bash chaos/run_all.sh "$CHAOS" >/dev/null 2>&1
  else bash chaos/$sc.sh "$CHAOS" >/dev/null 2>&1; fi
  c=$(date +%s)
  echo "$i,$sc,anomaly,$n,$c" >> "$EV"

  sleep "$RECOVER"; r=$(date +%s)
  echo "$i,$sc,recovery,$c,$r" >> "$EV"
  wait "$LOAD" 2>/dev/null; kill "$PF" 2>/dev/null
done
echo "Terminé : $EV"