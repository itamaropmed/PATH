#!/bin/bash
# wait for the dev grid and both GNN trainings, pick the final configuration, launch the full queue
cd ~/PATH_Benchmarks/code
L=../logs
until grep -q PREP_GRID_DONE $L/prep.log 2>/dev/null; do sleep 30; done
export NPROC=14
for t in p_i2_ls50_g9 p_i2_ls100_g9 p_i3_ls50_g9 p_ls100_g9; do ../.venv/bin/python dev_grid.py $t cfg/$t.json path mmlib50,mmlib100,mmlibplus 3 > $L/dev_$t.log 2>&1; done
unset NPROC
until [ -f gnn_policy_mm.npz ] && grep -q "saved" $L/train_gnn_mm.log 2>/dev/null; do sleep 30; done
../.venv/bin/python pick_final.py > $L/pick_final.out 2>&1
rm -f ../STOP
PB_CFG=$PWD/cfg/final.json PER_JOB=12 RESERVE=2 MAX_JOBS=6 ../.venv/bin/python queue_runner.py >> $L/queue.out 2>&1
