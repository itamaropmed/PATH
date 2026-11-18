#!/bin/bash
cd ~/PATH_Benchmarks/code
L=../logs
while [ -d /proc/$1 ]; do sleep 20; done            # MMLIB dev baselines (for the comparison table)
../.venv/bin/python dev_table.py > $L/dev_table.txt 2>&1
echo "chosen PATH single-mode: $(python3 -c 'import json;print(json.load(open("cfg/final2.json"))["path_sm"])')" >> $L/dev_table.txt
for s in j30 j60 j90 j120; do rm -f ../runs/$s/path_s*.jsonl ../runs/$s/path_s*.done ../runs/$s/path_time_s*; done
while pgrep -x -f "../.venv/bin/python queue_runner.py" > /dev/null; do sleep 20; done
rm -f ../STOP
echo "relaunch $(date)" >> $L/queue.log
PB_CFG=$PWD/cfg/final2.json PER_JOB=12 RESERVE=2 MAX_JOBS=6 ../.venv/bin/python queue_runner.py >> $L/queue.out 2>&1
