"""Shared by the local server (app.py) and the Vercel functions (api/*.py)."""
import hospital_sim as hs

DISCS = ("FIFO", "PQ", "WFQ", "PQ+WRED")
SCENARIOS = ("normal", "high", "limited")


def run_from_query(q):
    """Validate query parameters and run ONE queue policy. Live runs are shorter than the saved set
    so they finish inside a serverless time limit."""
    disc, sc = q.get("disc", "PQ"), q.get("sc", "high")
    if disc not in DISCS or sc not in SCENARIOS:
        raise ValueError("unknown policy or condition")
    seed = max(1, min(int(q.get("seed", 1)), 9999))
    kw = dict(qkind=disc, scenario=sc, seed=seed, redundant=q.get("redundant", "1") == "1")
    if q.get("fail") == "1":
        kw.update(fail=(6.0, 15.0), T=24.0)
    else:
        kw.update(T=8.0)
    r = hs.run(**kw)
    return {k: (None if isinstance(v, float) and v != v else v) for k, v in r.items()}
