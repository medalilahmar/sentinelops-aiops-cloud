DURATION=${1:-300}
echo " Error chaos for ${DURATION}s"

kubectl port-forward svc/demo-app 8080:5000 > /dev/null 2>&1 &
PF_PID=$!
sleep 3

END=$((SECONDS + DURATION))
i=0
while [ $SECONDS -lt $END ]; do
    i=$((i+1))
    curl -s http://localhost:8080/chaos/error > /dev/null
    echo "  [$i] error 500"
    sleep 10
done

kill $PF_PID 2>/dev/null
echo " Error chaos done ($i calls)"