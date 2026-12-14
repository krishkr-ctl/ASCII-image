import argparse
import json
import secrets
import sqlite3
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
import re


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / ".grayscale-shares.sqlite3"
SHARE_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{8}\Z")
ALLOWED_CHARACTERS = set("@%#*+=-:. \n")
MAX_BODY_BYTES = 2_100_000
MAX_TEXT_LENGTH = 1_000_000


def initialize_database():
    with sqlite3.connect(DATABASE) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS shares ("
            "id TEXT PRIMARY KEY, name TEXT NOT NULL, text TEXT NOT NULL)"
        )


class GrayscaleHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def send_json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path.startswith("/api/shares/"):
            share_id = path.removeprefix("/api/shares/")
            if not SHARE_ID_PATTERN.fullmatch(share_id):
                self.send_json(404, {"error": "Shared artwork was not found."})
                return
            with sqlite3.connect(DATABASE) as connection:
                row = connection.execute(
                    "SELECT name, text FROM shares WHERE id = ?", (share_id,)
                ).fetchone()
            if row is None:
                self.send_json(404, {"error": "Shared artwork was not found."})
                return
            self.send_json(200, {"name": row[0], "text": row[1]})
            return

        if path.startswith("/s/"):
            share_id = path.removeprefix("/s/")
            if not SHARE_ID_PATTERN.fullmatch(share_id):
                self.send_error(404)
                return
            self.path = "/index.html"
        super().do_GET()

    def do_POST(self):
        if urlparse(self.path).path != "/api/shares":
            self.send_error(404)
            return
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_json(400, {"error": "Invalid request size."})
            return
        if content_length < 1 or content_length > MAX_BODY_BYTES:
            self.send_json(413, {"error": "This ASCII image is too large to share."})
            return
        try:
            artwork = json.loads(self.rfile.read(content_length))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.send_json(400, {"error": "Invalid share data."})
            return

        name = artwork.get("name") if isinstance(artwork, dict) else None
        text = artwork.get("text") if isinstance(artwork, dict) else None
        if not isinstance(name, str) or not isinstance(text, str):
            self.send_json(400, {"error": "A filename and ASCII image are required."})
            return
        if not text or len(text) > MAX_TEXT_LENGTH or len(name) > 255:
            self.send_json(413, {"error": "This ASCII image is too large to share."})
            return
        if any(character not in ALLOWED_CHARACTERS for character in text):
            self.send_json(400, {"error": "The share contains unsupported characters."})
            return

        with sqlite3.connect(DATABASE) as connection:
            while True:
                share_id = secrets.token_urlsafe(6)
                if connection.execute(
                    "SELECT 1 FROM shares WHERE id = ?", (share_id,)
                ).fetchone() is None:
                    break
            connection.execute(
                "INSERT INTO shares (id, name, text) VALUES (?, ?, ?)",
                (share_id, name, text),
            )
        self.send_json(201, {"id": share_id})


def main():
    parser = argparse.ArgumentParser(description="Serve Grayscale and short ASCII share links.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=4173)
    args = parser.parse_args()
    initialize_database()
    server = ThreadingHTTPServer((args.host, args.port), GrayscaleHandler)
    print(f"Grayscale is running at http://{args.host}:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()