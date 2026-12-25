"""Runs every experiment for Problem 4 and writes results/*.csv + results/*.json."""
import csv, json, os, statistics, sys
from concurrent.futures import ProcessPoolExecutor
import hospital_sim as hs

DISCS = ["FIFO", "PQ", "WFQ", "PQ+WRED"]
SEEDS = [1, 2, 3]
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")


def job(a):
    kind, kw = a
    return kind, kw, hs.run(**kw)


def mean_rows(rows, keys):
    out = {}
    for k in keys:
        vals = [r[k] for r in rows if isinstance(r.get(k), (int, float)) and r[k] == r[k]]
        out[k] = statistics.mean(vals) if vals else float("nan")
    return out


def main():
    os.makedirs(OUT, exist_ok=True)
    jobs = []
    for sc in ("normal", "high", "limited"):
        for d in DISCS:
            for s in SEEDS:
                jobs.append(("scenario", dict(qkind=d, scenario=sc, seed=s)))
    sweep = [0.1, 0.3, 0.5, 0.7, 0.9, 1.1, 1.3, 1.6]
    for f in sweep:
        for d in DISCS:
            for s in (1, 2):
                jobs.append(("sweep", dict(qkind=d, scenario="sweep", seed=s, udp_frac=f)))
    topo = {"single-core": dict(redundant=False, detect="bfd"),
            "dual-core, BFD detection (50 ms x 3)": dict(redundant=True, detect="bfd"),
            "dual-core, OSPF timers (1 s / 4 s)": dict(redundant=True, detect="ospf-fast"),
            "dual-core, core switch C1 fails (BFD)": dict(redundant=True, detect="bfd", fail_what="core"),
            "one server-farm switch, it fails": dict(redundant=True, dual_srv=False, detect="bfd", fail_what="srv"),
            "two server-farm switches, SRV1 fails (BFD)": dict(redundant=True, detect="bfd", fail_what="srv")}
    for tname, tk in topo.items():
        for d in ("FIFO", "PQ"):
            for s in (1, 2):
                kw = dict(qkind=d, scenario="sweep", seed=s, udp_frac=0.5, fail=(8.0, 20.0), **tk)
                jobs.append(("failure:" + tname, kw))

    res = []
    with ProcessPoolExecutor(max_workers=7) as ex:
        for i, r in enumerate(ex.map(job, jobs, chunksize=1)):
            res.append(r)
            print(f"\r{i+1}/{len(jobs)}", end="", flush=True)
    print()

    keys = ["crit_delivery", "crit_delay_ms", "crit_p99_ms", "crit_deadline", "loss_all", "loss_crit",
            "loss_med", "loss_bulk", "avail", "hb_delivery", "crit_resp_ms", "crit_resp_ok_ms",
            "crit_resp_p95_ms", "crit_tx_success",
            "med_resp_ms", "bulk_resp_ms", "throughput_mbps", "bulk_tput_mbps", "util_pct",
            "file_time_s", "recovery_s"]
    agg = {"scenario": [], "sweep": [], "failure": []}
    groups = {}
    for kind, kw, r in res:
        gk = (kind, kw["qkind"], kw["scenario"], kw.get("udp_frac"),)
        if kind.startswith("failure"):
            gk += (kind,)
        groups.setdefault(gk, (kind, kw, []))[2].append(r)
    for gk, (kind, kw, rows) in groups.items():
        m = mean_rows(rows, keys)
        m.update(disc=kw["qkind"], scenario=kw["scenario"], udp_frac=kw.get("udp_frac"))
        if kind.startswith("failure"):
            m.update(topology=kind.split(":", 1)[1])
            agg["failure"].append(m)
        elif kind == "sweep":
            agg["sweep"].append(m)
        else:
            agg["scenario"].append(m)
    json.dump(agg, open(os.path.join(OUT, "results.json"), "w"), indent=1)
    for name, rows in agg.items():
        with open(os.path.join(OUT, f"{name}.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows([{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()} for r in rows])
    print("done")


if __name__ == "__main__":
    main()
