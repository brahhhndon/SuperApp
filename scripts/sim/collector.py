"""Receives the simulator probe's reports (web/sim/probe.html) and writes each
to <out>/<label>.json. Stops on its own after a time limit, so it can never
outlive the run that started it.

Usage: python3 scripts/sim/collector.py <out-dir> [seconds] [port]
"""
import http.server
import json
import pathlib
import sys
import threading
import time

OUT = pathlib.Path(sys.argv[1])
LIMIT = int(sys.argv[2]) if len(sys.argv) > 2 else 1800
PORT = int(sys.argv[3]) if len(sys.argv) > 3 else 4999
OUT.mkdir(parents=True, exist_ok=True)


class Handler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
        try:
            data = json.loads(body)
            name = ''.join(c for c in str(data.get('label', 'report')) if c.isalnum() or c in '-_') or 'report'
            (OUT / f'{name}.json').write_text(json.dumps(data, indent=2))
        except ValueError:
            pass
        self.send_response(204)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()

    def log_message(self, format, *args):
        pass


server = http.server.ThreadingHTTPServer(('127.0.0.1', PORT), Handler)
threading.Thread(target=lambda: (time.sleep(LIMIT), server.shutdown()), daemon=True).start()
server.serve_forever()
