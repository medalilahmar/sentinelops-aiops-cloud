DURATION=${1:-300}
echo " Running ALL chaos scenarios for ${DURATION}s"

bash chaos/error.sh  $DURATION &
PID1=$!
bash chaos/memory.sh $DURATION &
PID2=$!
bash chaos/cpu.sh    $DURATION &
PID3=$!

wait $PID1 $PID2 $PID3
echo " All chaos done"