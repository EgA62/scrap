from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread


def run_dashboard_server(*, state_path: Path, host: str = "127.0.0.1", port: int = 8765) -> None:
    """Sirve JSON de estado y una página HTML simple (meta refresh)."""
    state_path = state_path.resolve()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            if self.path in ("/", "/index.html"):
                raw = state_path.read_text(encoding="utf-8") if state_path.is_file() else "{}"
                body = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta http-equiv="refresh" content="2">
<title>scrapeo dashboard</title></head><body>
<h1>scrapeo</h1>
<p>Estado: <code>{state_path}</code></p>
<pre>{raw[:8000]}</pre>
</body></html>""".encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/state.json":
                raw = state_path.read_text(encoding="utf-8") if state_path.is_file() else "{}"
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(raw.encode("utf-8"))
            else:
                self.send_error(404)

    srv = HTTPServer((host, port), Handler)
    print(f"Dashboard http://{host}:{port}/  (estado: {state_path})")
    srv.serve_forever()


def start_dashboard_background(state_path: Path, port: int = 8765) -> Thread:
    t = Thread(target=lambda: run_dashboard_server(state_path=state_path, port=port), daemon=True)
    t.start()
    return t
