"""Run with python server.py, then open the printed local address."""
import contextlib
import hashlib
import json
import math
import mimetypes
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import uuid
import zipfile
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from analysis import GENRES, POSITIONS, analyze

WEB = Path(__file__).resolve().parent / "web"
DATA = Path(os.environ.get("DJMUSIC_DATA", Path(__file__).resolve().parent / "library"))
analysis_slots = threading.Semaphore(1)


@contextlib.contextmanager
def database():
    with contextlib.closing(sqlite3.connect(DATA/"library.sqlite3", timeout=30)) as db, db:
        yield db


def clean(value):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", value).strip(" .")[:160].rstrip(" .")
    if re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)", name, re.I):
        name = "_" + name
    return name or "Untitled"


def make_zip(target, tracks, layout):
    if layout not in ("genre", "position", "nested"):
        raise ValueError("Choose an export layout.")
    seen = set()
    with zipfile.ZipFile(target, "w", allowZip64=True) as archive:
        for track in tracks:
            parts = {"genre": [track["genre"]], "position": [track["position"]],
                     "nested": [track["position"], track["genre"]]}[layout]
            folder = "/".join(clean(p) for p in parts)
            filename = clean(track["filename"])
            base, ext = os.path.splitext(filename)
            path = f"{folder}/{filename}"
            count = 1
            while path.casefold() in seen:
                count += 1
                path = f"{folder}/{base} ({count}){ext}"
            seen.add(path.casefold())
            archive.write(DATA/track["id"], path)


class Handler(BaseHTTPRequestHandler):
    def reply(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def writable(self):
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        port = self.server.server_port
        if host not in (f"localhost:{port}", f"127.0.0.1:{port}") or (origin and origin != "http://"+host):
            self.reply({"error": "Local access required."}, 403)
            return False
        return True

    def do_PUT(self):
        if not self.writable():
            return
        url = urlsplit(self.path)
        if url.path != "/api/import":
            return self.send_error(404)
        args = parse_qs(url.query)
        filename = args.get("name", ["track"])[0].replace("\\", "/").split("/")[-1]
        track_id = uuid.uuid4().hex
        path = DATA/track_id
        try:
            remaining = int(self.headers.get("Content-Length", "0"))
            if remaining < 1:
                raise ValueError("The file is empty.")
            digest = hashlib.sha256()
            with path.open("xb") as out:
                while remaining:
                    chunk = self.rfile.read(min(1024*1024, remaining))
                    if not chunk:
                        raise ValueError("Incomplete upload.")
                    digest.update(chunk)
                    out.write(chunk)
                    remaining -= len(chunk)
            fingerprint = digest.hexdigest()
            with analysis_slots, database() as db:
                existing = db.execute("SELECT id FROM tracks WHERE digest=?", (fingerprint,)).fetchone()
                if existing:
                    path.unlink()
                    return self.reply({"duplicate": True, "id": existing[0]})
                track = analyze(path, filename, args.get("folder", [""])[0])
                track.update(id=track_id, filename=filename)
                inserted = db.execute("INSERT INTO tracks(id,metadata,digest) VALUES (?,?,?) "
                                      "ON CONFLICT(digest) DO NOTHING",
                                      (track_id, json.dumps(track), fingerprint))
                if not inserted.rowcount:
                    path.unlink()
                    return self.reply({"duplicate": True})
        except (OSError, ValueError, subprocess.SubprocessError, sqlite3.Error) as error:
            path.unlink(missing_ok=True)
            message = "Unsupported or damaged audio file." if isinstance(error, subprocess.SubprocessError) else str(error)
            return self.reply({"error": message}, 422)
        self.reply(track, 201)

    def do_POST(self):
        if not self.writable():
            return
        try:
            if self.path == "/api/rekordbox":
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 64*1024*1024:
                    raise ValueError("Choose a rekordbox XML file up to 64 MB.")
                return self.reply(sync_rekordbox(self.rfile.read(size)))
            if re.fullmatch(r"/api/tempo/[0-9a-f]{32}", self.path):
                track_id = self.path.rsplit("/", 1)[-1]
                with analysis_slots, database() as db:
                    row = db.execute("SELECT metadata FROM tracks WHERE id=?", (track_id,)).fetchone()
                    if not row:
                        return self.send_error(404)
                    old = json.loads(row[0])
                    result = analyze(DATA/track_id, old["filename"], "")
                    db.execute("BEGIN IMMEDIATE")
                    current = json.loads(db.execute("SELECT metadata FROM tracks WHERE id=?", (track_id,)).fetchone()[0])
                    if current.get("bpmSource") != "rekordbox XML":
                        current.update(bpm=result["bpm"], bpmSource=result["bpmSource"])
                        db.execute("UPDATE tracks SET metadata=? WHERE id=?", (json.dumps(current), track_id))
                return self.reply(current)
            self.send_error(404)
        except (ValueError, ET.ParseError, subprocess.SubprocessError, OSError) as exc:
            self.reply({"error": str(exc)}, 422)

    def do_PATCH(self):
        if not self.writable():
            return
        track_id = self.path.removeprefix("/api/tracks/")
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size < 2048:
                raise ValueError("Invalid edit.")
            edit = json.loads(self.rfile.read(size))
            if not isinstance(edit, dict) or len(edit) != 1:
                raise ValueError("Choose a genre or set position.")
            field, value = next(iter(edit.items()))
            if field not in ("genre", "position") or not isinstance(value, str) or not 0 < len(value.strip()) <= 80:
                raise ValueError("Enter a folder name of 1–80 characters.")
            value = value.strip()
            if field == "position" and value not in POSITIONS:
                raise ValueError("Unknown set position.")
            with database() as db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT metadata FROM tracks WHERE id=?", (track_id,)).fetchone()
                if not row:
                    return self.reply({"error": "Track missing."}, 404)
                track = json.loads(row[0])
                if field == "genre":
                    if value not in GENRES and (clean(value) != value or clean(value).casefold() in
                            {clean(g).casefold() for g in GENRES}):
                        raise ValueError("Choose a distinct, filename-safe genre name.")
                    prior = db.execute("SELECT name FROM genres WHERE name=? COLLATE NOCASE", (value,)).fetchone()
                    value = prior[0] if prior else value
                    db.execute("INSERT OR IGNORE INTO genres VALUES (?)", (value,))
                    track["source"] = "Your selection"
                track[field] = value
                db.execute("UPDATE tracks SET metadata=? WHERE id=?", (json.dumps(track), track_id))
            self.reply(track)
        except (ValueError, UnicodeError) as err:
            self.reply({"error": str(err)}, 400)

    def do_GET(self):
        if not self.writable():
            return
        url = urlsplit(self.path)
        if url.path in ("/api/library", "/api/export"):
            with database() as db:
                tracks = [json.loads(r[0]) for r in db.execute("SELECT metadata FROM tracks WHERE duplicate_of IS NULL ORDER BY rowid")]
                genres = list(dict.fromkeys(GENRES + [r[0] for r in db.execute("SELECT name FROM genres ORDER BY name")]))
            if url.path == "/api/library":
                return self.reply(dict(tracks=tracks, genres=genres, positions=POSITIONS))
            layout = parse_qs(url.query).get("layout", [""])[0]
            if not tracks or layout not in ("genre", "position", "nested"):
                return self.reply({"error": "Import music and choose a layout."}, 400)
            with tempfile.TemporaryFile() as out:
                make_zip(out, tracks, layout)
                size = out.tell()
                out.seek(0)
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition", f'attachment; filename="DJMusic-{layout}.zip"')
                self.send_header("Content-Length", str(size))
                self.end_headers()
                shutil.copyfileobj(out, self.wfile)
            return
        if re.fullmatch(r"/audio/[0-9a-f]{32}", url.path):
            track_id = url.path.split("/")[-1]
            with database() as db:
                row = db.execute("SELECT metadata FROM tracks WHERE id=?", (track_id,)).fetchone()
            if row:
                return self.file(DATA/track_id, json.loads(row[0])["filename"])
        filename = unquote(url.path.lstrip("/")) or "index.html"
        path = (WEB/filename).resolve()
        if path.is_relative_to(WEB) and path.is_file():
            return self.file(path, filename)
        self.send_error(404)

    def file(self, path, name):
        size = path.stat().st_size
        start, end = 0, size-1
        partial = self.headers.get("Range")
        if partial:
            match = re.fullmatch(r"bytes=(\d+)-(\d*)", partial)
            if not match:
                return self.send_error(416)
            start = int(match[1])
            end = min(end, int(match[2])) if match[2] else end
            if start > end:
                return self.send_error(416)
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", mimetypes.guess_type(name)[0] or "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end-start+1))
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with path.open("rb") as f:
            f.seek(start)
            remaining = end-start+1
            while remaining:
                chunk = f.read(min(remaining, 256*1024))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)


def sync_rekordbox(content):
    root = ET.fromstring(content)
    collection = root.find("COLLECTION")
    if root.tag != "DJ_PLAYLISTS" or collection is None:
        raise ValueError("Choose an exported rekordbox collection XML.")
    references = {}
    for node in collection.findall("TRACK"):
        try:
            bpm = float(node.get("AverageBpm", ""))
            size = int(node.get("Size", ""))
            filename = unquote(urlsplit(node.get("Location", "")).path).replace(chr(92), "/").split("/")[-1]
        except ValueError:
            continue
        if filename and size > 0 and math.isfinite(bpm) and 0 < bpm <= 999:
            references.setdefault((filename.casefold(), size), set()).add(bpm)
    updated = 0
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        groups = {}
        for track_id, metadata in db.execute("SELECT id,metadata FROM tracks WHERE duplicate_of IS NULL"):
            path = DATA/track_id
            if path.is_file():
                track = json.loads(metadata)
                identity = (track["filename"].casefold(), path.stat().st_size)
                groups.setdefault(identity, []).append(track)
        for identity, tracks in groups.items():
            values = references.get(identity, set())
            if len(tracks) == len(values) == 1:
                track = tracks[0]
                track.update(bpm=values.pop(), bpmSource="rekordbox XML")
                db.execute("UPDATE tracks SET metadata=? WHERE id=?", (json.dumps(track), track["id"]))
                updated += 1
    return {"matched": updated}


def initialize():
    DATA.mkdir(parents=True, exist_ok=True)
    with database() as db:
        db.execute("CREATE TABLE IF NOT EXISTS tracks(id TEXT PRIMARY KEY, metadata TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS genres(name TEXT PRIMARY KEY COLLATE NOCASE)")

        db.execute("BEGIN IMMEDIATE")
        columns = {r[1] for r in db.execute("PRAGMA table_info(tracks)")}
        if "digest" not in columns:
            db.execute("ALTER TABLE tracks ADD COLUMN digest TEXT")
            db.execute("ALTER TABLE tracks ADD COLUMN duplicate_of TEXT")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS track_digest ON tracks(digest)")
        # Retain earlier copies and their edits on disk, but count/export only the oldest.
        for (track_id,) in db.execute("SELECT id FROM tracks WHERE digest IS NULL AND duplicate_of IS NULL ORDER BY rowid").fetchall():
            path = DATA/track_id
            if not path.is_file():
                continue
            with path.open("rb") as audio:
                fingerprint = hashlib.file_digest(audio, "sha256").hexdigest()
            first = db.execute("SELECT id FROM tracks WHERE digest=?", (fingerprint,)).fetchone()
            if first:
                db.execute("UPDATE tracks SET duplicate_of=? WHERE id=?", (first[0], track_id))
            else:
                db.execute("UPDATE tracks SET digest=? WHERE id=?", (fingerprint, track_id))


if __name__ == "__main__":
    if not all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")):
        raise SystemExit("Install FFmpeg and add its bin directory to PATH. See README.md.")
    initialize()
    port = int(os.environ.get("PORT", 8765))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Open http://127.0.0.1:{server.server_port} in your browser.", flush=True)
    server.serve_forever()
