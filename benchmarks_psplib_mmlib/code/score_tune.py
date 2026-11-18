"""Score dev-split tuning files: mean % deviation from reference per set, overall mean."""
import json, sys, glob, collections, os
import numpy as np
REF = json.load(open(sys.argv[1]))
for p in sorted(glob.glob(sys.argv[2]), key=lambda x: int(x.split("_v")[-1].split(".")[0])):
    D = collections.defaultdict(lambda: collections.defaultdict(list))
    var = None
    for l in open(p):
        r = json.loads(l)
        var = r.get("var", var)
        k = r["set"] + "|" + r["name"]
        if k not in REF:
            continue
        for B in ("1000", "5000"):
            if B in r:
                v = r[B]
                D[B][r["set"]].append(100 * (v - REF[k]) / REF[k] if v is not None else 100.0)
    row = []
    for B in ("1000", "5000"):
        per = {s: np.mean(x) for s, x in D[B].items()}
        row.append(f"{B}: all={np.mean(list(per.values())):.3f} " + " ".join(f"{s[:6]}={per[s]:.2f}" for s in sorted(per)))
    print(os.path.basename(p), var, "\n   " + "\n   ".join(row))
