DURATION=${1:-300}
source "$(dirname "$0")/_common.sh"
echo " CPU spike chaos for ${DURATION}s"
END=$((SECONDS + DURATION)); i=0
while [ $SECONDS -lt $END ]; do
  i=$((i+1)); curl -s "$BASE/chaos/cpu" >/dev/null
  echo "  [$i] CPU spike 30s"; sleep 30
done
echo " CPU chaos done ($i calls)"