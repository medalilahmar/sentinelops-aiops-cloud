DURATION=${1:-300}
source "$(dirname "$0")/_common.sh"
echo " Error chaos for ${DURATION}s"
END=$((SECONDS + DURATION)); i=0
while [ $SECONDS -lt $END ]; do
  for _ in 1 2 3; do
    i=$((i+1))
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 "$BASE/chaos/error")
  done
  echo "  [$i] errors sent (last HTTP $code)"
  sleep 1
done
echo " Error chaos done ($i calls)"