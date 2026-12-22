"""Vercel serverless function: GET /api/sockettest. Real TCP clients and server on the function's loopback."""
import json, os, sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import socket_demo  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            body, code = json.dumps(socket_demo.trial("fifo", 4.0) + socket_demo.trial("priority", 4.0)), 200
        except Exception as e:
            body, code = json.dumps({"error": "socket test failed: %s" % e}), 500
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)
