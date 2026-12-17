"""A small web server for the game page. Run: uv run python web.py

It gives out index.html and state.json, and nothing else, and only to this computer.
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

FOLDER = Path(__file__).parent
PORT = 8000

# Every path that works. The path from the browser is never used as a file name.
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/state.json": ("state.json", "application/json; charset=utf-8"),
}


class Page(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        name, kind = FILES.get(self.path, (None, None))
        if name is None or not (FOLDER / name).exists():
            self.send_error(404)  # state.json is missing until the agent starts
            return
        body = (FOLDER / name).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")  # always the newest state
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        """Print nothing. The page asks two times a second."""


def make_server(port: int = PORT) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), Page)


if __name__ == "__main__":
    server = make_server()
    print(f"Open http://127.0.0.1:{server.server_port} in your browser. Stop with Ctrl+C.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
