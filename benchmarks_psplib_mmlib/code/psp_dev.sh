#!/bin/bash
# PSPLIB development grid on energy1: CP-SAT improvements and PATH scalability (dev split only)
cd ~/PATH_Benchmarks/code && mkdir -p cfg
python3 - <<'EOF'
import json
f = json.load(open("cfg/final2.json"))
P = {"use_overload_checker_in_cumulative": True, "use_timetable_edge_finding_in_cumulative": True,
     "use_hard_precedences_in_cumulative": True, "exploit_all_precedences": True}
def w(tag, **kw):
    g = json.loads(json.dumps(f)); g.update(kw); json.dump(g, open(f"cfg/{tag}.json", "w"), indent=1)
w("c0")
w("cA", cpsat_params=P)
w("cB", cpsat_params=P, cpsat_ws="ga:0.1")
w("cC", cpsat_params=P, cpsat_ws="ga:0.3")
for tag, k in (("pp1", 1.0), ("pp2", 2.0)):
    ps = {B: dict(v, ga_pop_per_act=k) for B, v in f["path_sm"].items()}
    w(tag, path_sm=ps)
w("pp0")
EOF
L=../logs
export NPROC=14
S=j30,j60,j90,j120
for t in c0 cA cB cC; do
  (setsid nohup ../.venv/bin/python dev_grid.py psp_$t cfg/$t.json cpsat $S 3 1000,5000,50000,t1,t10 > $L/psp_$t.log 2>&1 < /dev/null &)
done
for t in pp0 pp1 pp2; do
  (setsid nohup ../.venv/bin/python dev_grid.py psp_$t cfg/$t.json path $S 3 1000,5000,50000,t1,t10 > $L/psp_$t.log 2>&1 < /dev/null &)
done
(setsid nohup ../.venv/bin/python dev_grid.py psp_base cfg/pp0.json hartmann,sa,gnn,human $S 3 1000,5000,50000,t1,t10 > $L/psp_base.log 2>&1 < /dev/null &)
echo launched
