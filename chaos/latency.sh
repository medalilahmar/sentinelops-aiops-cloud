DURATION=${1:-300}
echo " Latency chaos for ${DURATION}s"

kubectl port-forward svc/demo-app 8080:5000 > /dev/null 2>&1 &
PF_PID=$!
sleep 3

END=$((SECONDS + DURATION))
i=0
while [ $SECONDS -lt $END ]; do
    i=$((i+1))
    curl -s http://localhost:8080/chaos/latency > /dev/null
    echo "  [$i] +5s latency"
    sleep 15
done

kill $PF_PID 2>/dev/null
echo " Latency chaos done ($i calls)"