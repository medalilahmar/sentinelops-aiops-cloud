DURATION=${1:-300}
source "$(dirname "$0")/_common.sh"
echo " Memory leak chaos for ${DURATION}s"
END=$((SECONDS + DURATION)); i=0
while [ $SECONDS -lt $END ]; do
  i=$((i+1)); curl -s "$BASE/chaos/memory" >/dev/null
  echo "  [$i] +50MB leaked"; sleep 10
done
echo " Memory chaos done ($i calls, leaked $((i*50)) MB)"