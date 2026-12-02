DURATION=${1:-300}
source "$(dirname "$0")/_common.sh"
export BASE_URL="$BASE"
echo " Running error+memory+cpu for ${DURATION}s"
bash chaos/error.sh  "$DURATION" & P1=$!
bash chaos/memory.sh "$DURATION" & P2=$!
bash chaos/cpu.sh    "$DURATION" & P3=$!
wait $P1 $P2 $P3
echo " All chaos done"