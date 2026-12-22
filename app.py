"""
Hospital Network Operations Console (Problem 4).
Run:  python app.py     ->  http://localhost:8000
"""
import csv, json, os, threading, webbrowser
from concurrent.futures import ProcessPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
import hospital_sim as hs

H = os.path.dirname(os.path.abspath(__file__))
DISCS = ["FIFO", "PQ", "WFQ", "PQ+WRED"]
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript",
        ".png": "image/png", ".svg": "image/svg+xml"}
POOL = None
SOCK_LOCK = threading.Lock()


def _job(kw):
    return hs.run(**kw)


def load_csv(name):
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


def run_all(scenario, fail, redundant, seed):
    jobs = []
    for d in DISCS:
        kw = dict(qkind=d, scenario=scenario, seed=seed, redundant=redundant)
        if fail:
            kw["fail"] = (8.0, 20.0)
        jobs.append(kw)
    return list(POOL.map(_job, jobs))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, body, ctype="application/json", code=200):
        if not isinstance(body, bytes):
            body = (body if isinstance(body, str) else json.dumps(body, allow_nan=False, default=str)).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == "/":
                return self.reply(open(os.path.join(H, "static", "index.html"), "rb").read(), MIME[".html"])
            if u.path.startswith(("/static/", "/f/")):
                base = "static" if u.path.startswith("/static/") else "figures"
                p = os.path.join(H, base, os.path.basename(u.path))
                if os.path.exists(p):
                    return self.reply(open(p, "rb").read(), MIME.get(os.path.splitext(p)[1], "application/octet-stream"))
                return self.reply("not found", "text/plain", 404)
            if u.path == "/api/cached":
                return self.reply(dict(scenario=load_csv("scenario.csv"), sweep=load_csv("sweep.csv"),
                                       failure=load_csv("failure.csv"), socket=load_csv("socket_demo.csv")))
            if u.path == "/api/run":
                rows = run_all(q.get("sc", "high"), q.get("fail") == "1", q.get("redundant", "1") == "1",
                               int(q.get("seed", 1)))
                rows = [{k: (None if isinstance(v, float) and v != v else v) for k, v in r.items()} for r in rows]
                return self.reply(rows)
            if u.path == "/api/socket":
                import socket_demo
                with SOCK_LOCK:
                    rows = socket_demo.trial("fifo") + socket_demo.trial("priority")
                return self.reply(rows)
            return self.reply("not found", "text/plain", 404)
        except Exception as e:  # report, never crash the console
            return self.reply({"error": str(e)}, code=500)


if __name__ == "__main__":
    POOL = ProcessPoolExecutor(max_workers=4)
    srv = ThreadingHTTPServer(("127.0.0.1", 8000), Handler)
    print("Hospital Network Operations Console: http://localhost:8000  (Ctrl+C to stop)")
    threading.Timer(1.0, lambda: webbrowser.open("http://localhost:8000")).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
