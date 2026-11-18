"""Patch 10: CP-SAT warm start uses Hartmann's GA with the configuration of the same budget (was always the
5k configuration), and the warm-start share may differ per budget (cpsat_ws = {"1000": "ga:0.9", ..., "time": ...})."""
s = open("run_bench.py").read()
old = '''                if str(CFG.get("cpsat_ws", "rules")).startswith("ga:"):
                    fr = float(CFG["cpsat_ws"][3:])
                    hc = dict(CFG["hartmann_sm"]["5000"])'''
new = '''                ws = CFG.get("cpsat_ws", "rules")
                if isinstance(ws, dict):
                    ws = ws.get("time" if T else str(B), "rules")
                if str(ws).startswith("ga:"):
                    fr = float(ws[3:])
                    hc = dict(CFG["hartmann_sm"]["50000" if T else str(B)])'''
if "ws = CFG.get(\"cpsat_ws\"" not in s:
    assert s.count(old) == 1
    open("run_bench.py", "w").write(s.replace(old, new)); print("patched")
