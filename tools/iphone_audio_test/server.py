"""Serves the audio test to an iPhone in the same network and writes down what it reports.

python3 server.py [port]   (the released web build lies unpacked in ./play)
"""

import http.server
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = http.server.SimpleHTTPRequestHandler.extensions_map | {".ogg": "audio/ogg", ".js": "text/javascript"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(HERE), **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/play/", "/play/index.html"):  # the game as released, with hook.js before everything else
            page = (HERE / "play" / "index.html").read_text(encoding="utf-8")
            page = page.replace('<html lang="en-us">', '<html lang="en-us"><script src="/hook.js"></script>', 1)
            data = page.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        super().do_GET()

    def do_POST(self):
        body = self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 20000)).decode("utf-8", "replace")
        with open(HERE / "log.txt", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {json.dumps(body, ensure_ascii=False)}\n")
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args):
        pass


port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
print(f"http://0.0.0.0:{port}/", flush=True)
http.server.ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
