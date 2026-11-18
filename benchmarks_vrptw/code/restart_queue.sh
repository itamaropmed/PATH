#!/bin/bash
# restart_queue.sh <tag> <jobs.json> <max>: stop the queue manager <tag> and its running jobs (they resume per instance),
# then relaunch it with a new max. Matches processes by exact argv via /proc, never by pkill patterns.
TAG=$1; JOBS=$2; MAX=$3
cd ~/PATH_Benchmarks/vrptw/code
for p in /proc/[0-9]*; do
  pid=${p#/proc/}
  cmd=$(tr '\0' ' ' < $p/cmdline 2>/dev/null)
  case "$cmd" in
    *"vrp_queue.py $JOBS "*" $TAG "*|*"vrp_queue.py $JOBS "*" $TAG")
      echo "manager $pid"
      for c in $(ps -o pid= --ppid $pid); do pkill -TERM -P $c 2>/dev/null; kill $c; done
      kill $pid;;
  esac
done
sleep 2
setsid nohup ../venv/bin/python vrp_queue.py $JOBS $MAX 4 $TAG > ../logs/q$TAG.out 2>&1 < /dev/null &
echo relaunched $TAG max=$MAX
