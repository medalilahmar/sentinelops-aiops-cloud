# À sourcer. Réutilise BASE_URL si défini, sinon ouvre son propre port-forward.
if [ -n "${BASE_URL:-}" ]; then
  BASE="$BASE_URL"; PF_PID=""
else
  kubectl port-forward svc/demo-app 18080:5000 >/tmp/pf_chaos.log 2>&1 &
  PF_PID=$!
  for _ in $(seq 15); do
    curl -sf --max-time 2 http://localhost:18080/ >/dev/null && break
    sleep 1
  done
  curl -sf --max-time 2 http://localhost:18080/ >/dev/null \
    || { echo "❌ demo-app injoignable (voir /tmp/pf_chaos.log)"; cat /tmp/pf_chaos.log; exit 1; }
  BASE=http://localhost:18080
fi
cleanup() { [ -n "$PF_PID" ] && kill "$PF_PID" 2>/dev/null; }
trap cleanup EXIT
