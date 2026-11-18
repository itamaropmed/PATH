#!/bin/bash
# energy2 preparation: J30 optima, GNN training (sm then mm), PATH-MM variant grid vs best Hartmann on the MMLIB dev split
cd ~/PATH_Benchmarks/code && mkdir -p cfg
L=../logs
# Hartmann: best configuration per budget from the energy1 development grid (round 1)
cat > cfg/h_best.json <<'EOF'
{"hartmann_sm": {"1000": {"pop": 40, "init": "lftlst", "dedup": true},
                 "5000": {"pop": 90, "init": "lftlst", "dedup": true},
                 "50000": {"pop": 500, "init": "lftlst", "dedup": false}},
 "hartmann_mm": {"1000": {"pop": 40, "islands": 1, "restart": null},
                 "5000": {"pop": 50, "islands": 2, "restart": null},
                 "50000": {"pop": 50, "islands": 2, "restart": null}}}
EOF
python3 - <<'EOF'
import json
h = json.load(open("cfg/h_best.json"))
for tag, pm in {"p_base": {}, "p_ls50": {"ga_ls": True, "ga_pop": 50},
                "p_ls50_g8": {"ga_ls": True, "ga_pop": 50, "gen_frac_B": 0.8},
                "p_ls100_g8": {"ga_ls": True, "ga_pop": 100, "gen_frac_B": 0.8}}.items():
    json.dump(dict(h, path_mm=pm), open(f"cfg/{tag}.json", "w"))
EOF
(NPROC=4 TL=120 nice -n 5 ../.venv/bin/python ref_j30.py > $L/ref_j30.log 2>&1 &)
(TORCH_THREADS=6 nice -n 5 ../.venv/bin/python train_gnn.py sm 30 > $L/train_gnn_sm.log 2>&1 && TORCH_THREADS=6 nice -n 5 ../.venv/bin/python train_gnn.py mm 20 > $L/train_gnn_mm.log 2>&1 &)
export NPROC=14
../.venv/bin/python dev_grid.py h_best cfg/h_best.json hartmann mmlib50,mmlib100,mmlibplus 3 > $L/dev_h_best.log 2>&1
for t in p_ls50_g8 p_ls50 p_base p_ls100_g8; do
  ../.venv/bin/python dev_grid.py $t cfg/$t.json path mmlib50,mmlib100,mmlibplus 3 > $L/dev_$t.log 2>&1
done
echo PREP_GRID_DONE >> $L/prep.log
