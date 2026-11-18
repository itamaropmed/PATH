#!/bin/bash
# wait for the dev grid and both GNN trainings, pick the final configuration, launch the full queue
cd ~/PATH_Benchmarks/code
L=../logs
until grep -q PREP_GRID_DONE $L/prep.log 2>/dev/null; do sleep 30; done
until [ -f gnn_policy_mm.npz ] && grep -q "saved" $L/train_gnn_mm.log 2>/dev/null; do sleep 30; done
../.venv/bin/python pick_final.py > $L/pick_final.out 2>&1
rm -f ../STOP
PB_CFG=$PWD/cfg/final.json PER_JOB=12 RESERVE=2 MAX_JOBS=6 ../.venv/bin/python queue_runner.py >> $L/queue.out 2>&1
