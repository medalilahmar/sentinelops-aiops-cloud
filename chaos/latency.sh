DURATION=${1:-300}
source "$(dirname "$0")/_common.sh"
echo " Latency chaos for ${DURATION}s"
END=$((SECONDS + DURATION)); i=0
while [ $SECONDS -lt $END ]; do
  i=$((i+1))
  for _ in 1 2 3 4 5 6 7 8; do curl -s -o /dev/null --max-time 15 "$BASE/chaos/latency" & done
  wait
  echo "  [$i] burst 8x +5s"; sleep 5
done
echo " Latency chaos done ($i bursts)"