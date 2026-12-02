#!/usr/bin/env bash
# Usage: bash chaos/load.sh <durée_s> [url]
DUR=${1:-600}; URL=${2:-${BASE_URL:-http://localhost:18080}}
end=$((SECONDS+DUR))
while [ $SECONDS -lt $end ]; do
  rps=$(awk -v t="$SECONDS" -v r="$RANDOM" 'BEGIN{v=int(6+5*sin(t/50)+(r%3)); if(v<1)v=1; print v}')
  for _ in $(seq "$rps"); do curl -s -o /dev/null --max-time 3 "$URL/" & done
  wait
  sleep 1
done
