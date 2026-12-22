"""Packs results/*.csv into public/cached.json (the saved results the console shows before a live run)."""
import csv, json, os
H = os.path.dirname(os.path.abspath(__file__))

def load(name):
    p = os.path.join(H, "results", name)
    if not os.path.exists(p):
        return []
    out = []
    for r in csv.DictReader(open(p)):
        row = {}
        for k, v in r.items():
            try:
                row[k] = float(v)
                if row[k] != row[k]:
                    row[k] = None
            except (TypeError, ValueError):
                row[k] = v
        out.append(row)
    return out

data = dict(scenario=load("scenario.csv"), sweep=load("sweep.csv"), failure=load("failure.csv"),
            socket=load("socket_demo.csv"), ns2=load("ns2.csv"))
json.dump(data, open(os.path.join(H, "public", "cached.json"), "w"), allow_nan=False)
print("public/cached.json written")
