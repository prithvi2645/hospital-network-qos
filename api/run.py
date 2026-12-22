"""Vercel serverless function: GET /api/run?disc=PQ&sc=high&fail=0&redundant=1&seed=3"""
import json, os, sys
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import live  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        try:
            body, code = json.dumps(live.run_from_query(q)), 200
        except (ValueError, KeyError) as e:
            body, code = json.dumps({"error": str(e)}), 400
        except Exception as e:
            body, code = json.dumps({"error": "simulation failed: %s" % e}), 500
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)
