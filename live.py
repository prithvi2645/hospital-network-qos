"""Shared by the local server (local_server.py) and the Vercel functions (api/*.py)."""
import hospital_sim as hs

DISCS = ("FIFO", "PQ", "WFQ", "PQ+WRED")
SCENARIOS = ("normal", "high", "limited")
BANDWIDTHS = (10, 25, 50, 100)                # Mbps, shared server-farm link
FAIL_WHAT = ("link", "core", "srv")
DETECT = ("bfd", "ospf-fast")


def run_from_query(q):
    """Validate query parameters and run ONE queue policy. Live runs are shorter than the saved set
    so they finish inside a serverless time limit.
    Optional: bw (Mbps), video (background video load, % of the shared link, 0-160),
    failwhat (link | core | srv), detect (bfd | ospf-fast)."""
    disc, sc = q.get("disc", "PQ"), q.get("sc", "high")
    if disc not in DISCS or sc not in SCENARIOS:
        raise ValueError("unknown policy or condition")
    seed = max(1, min(int(q.get("seed", 1)), 9999))
    kw = dict(qkind=disc, scenario=sc, seed=seed, redundant=q.get("redundant", "1") == "1")
    if q.get("bw"):
        bw = int(q["bw"])
        if bw not in BANDWIDTHS:
            raise ValueError("bandwidth must be one of %s Mbps" % (BANDWIDTHS,))
        kw["B"] = bw * 1e6
    if q.get("video"):
        video = float(q["video"])
        if not 0 <= video <= 160:
            raise ValueError("video load must be 0 to 160 percent")
        kw["udp_frac"] = video / 100
    if q.get("fail") == "1":
        what, det = q.get("failwhat", "link"), q.get("detect", "bfd")
        if what not in FAIL_WHAT or det not in DETECT:
            raise ValueError("unknown failure type or detection timers")
        kw.update(fail=(6.0, 15.0), T=24.0, fail_what=what, detect=det)
    else:
        kw.update(T=8.0)
    r = hs.run(**kw)
    return {k: (None if isinstance(v, float) and v != v else v) for k, v in r.items()}
