"""
Local server for the Hospital Network Console (same endpoints as the Vercel deployment).
Run:  python local_server.py     ->  http://localhost:8000
"""
import json, os, threading, webbrowser
from concurrent.futures import ProcessPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
import live

H = os.path.dirname(os.path.abspath(__file__))
MIME = {".html": "text/html; charset=utf-8", ".json": "application/json", ".css": "text/css",
        ".js": "text/javascript", ".png": "image/png", ".svg": "image/svg+xml"}
POOL = None
SOCK_LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, body, ctype="application/json", code=200):
        if not isinstance(body, bytes):
            body = (body if isinstance(body, str) else json.dumps(body, allow_nan=False)).encode()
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
            if u.path == "/api/run":
                return self.reply(POOL.submit(live.run_from_query, q).result())
            if u.path == "/api/sockettest":
                import socket_demo
                with SOCK_LOCK:
                    return self.reply(socket_demo.trial("fifo", 4.0) + socket_demo.trial("priority", 4.0))
            name = "index.html" if u.path == "/" else os.path.basename(u.path)
            p = os.path.join(H, "public", name)
            if os.path.isfile(p):
                return self.reply(open(p, "rb").read(), MIME.get(os.path.splitext(p)[1], "application/octet-stream"))
            return self.reply("not found", "text/plain", 404)
        except (ValueError, KeyError) as e:
            return self.reply({"error": str(e)}, code=400)
        except Exception as e:
            return self.reply({"error": str(e)}, code=500)


if __name__ == "__main__":
    POOL = ProcessPoolExecutor(max_workers=4)
    srv = ThreadingHTTPServer(("127.0.0.1", 8000), Handler)
    print("Hospital Network Console: http://localhost:8000  (Ctrl+C to stop)")
    threading.Timer(1.0, lambda: webbrowser.open("http://localhost:8000")).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
