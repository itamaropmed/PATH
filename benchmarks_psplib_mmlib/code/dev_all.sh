#!/bin/bash
# Development split: every method (final configs) + PATH single-mode annealing-tail variants; then choose and relaunch
cd ~/PATH_Benchmarks/code
L=../logs
python3 - <<'EOF'
import json
f = json.load(open("cfg/final.json"))
for tag, ps in {"ps0": {}, "ps3": {"sa_frac": 0.3}, "ps5": {"sa_frac": 0.5}, "ps7": {"sa_frac": 0.7}}.items():
    json.dump(dict(f, path_sm=ps), open(f"cfg/{tag}.json", "w"))
EOF
export NPROC=14
SM=j30,j60,j90,j120
MM=mmlib50,mmlib100,mmlibplus
( ../.venv/bin/python dev_grid.py all cfg/final.json hartmann,sa,cpsat,gnn $SM 3 > $L/dev_all_sm.log 2>&1
  ../.venv/bin/python dev_grid.py all cfg/final.json human $SM,$MM 1 >> $L/dev_all_sm.log 2>&1
  ../.venv/bin/python dev_grid.py all cfg/final.json sa,cpsat,gnn $MM 3 >> $L/dev_all_sm.log 2>&1 ) &
( for t in ps5 ps3 ps7 ps0; do ../.venv/bin/python dev_grid.py $t cfg/$t.json path $SM 3 > $L/dev_$t.log 2>&1; done ) &
wait
../.venv/bin/python dev_table.py > $L/dev_table.txt 2>&1
# choose PATH single-mode annealing share per budget, write cfg/final2.json
../.venv/bin/python - <<'EOF' >> ../logs/dev_table.txt
import json, subprocess
import dev_table as D
f = json.load(open("cfg/final.json"))
best = {}
for B in ("1000", "5000", "50000"):
    sc = {t: D.group_mean(t, "path", "sm", int(B)) for t in ("ps0", "ps3", "ps5", "ps7")}
    best[B] = min(sc, key=sc.get)
    print("PATH single-mode at", B, {k: round(v, 3) for k, v in sc.items()}, "->", best[B])
f["path_sm"] = {B: json.load(open(f"cfg/{t}.json"))["path_sm"] for B, t in best.items()}
f["path_sm"]["time"] = f["path_sm"]["50000"]
json.dump(f, open("cfg/final2.json", "w"), indent=1)
print("final2:", json.dumps(f["path_sm"]))
EOF
# PATH single-mode runs made with the old configuration are discarded (all other methods unchanged)
for s in j30 j60 j90 j120; do rm -f ../runs/$s/path_s*.jsonl ../runs/$s/path_s*.done ../runs/$s/path_time_s*; done
while pgrep -x -f "../.venv/bin/python queue_runner.py" > /dev/null; do sleep 20; done
rm -f ../STOP
PB_CFG=$PWD/cfg/final2.json PER_JOB=12 RESERVE=2 MAX_JOBS=6 ../.venv/bin/python queue_runner.py >> $L/queue.out 2>&1
