"""Run with python server.py, then open the printed local address."""
import contextlib
from functools import lru_cache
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
import_slots = threading.BoundedSemaphore(min(2, os.cpu_count() or 1))
# Serialize identical content across concurrent uploads before starting the decoder.
digest_locks = [threading.Lock() for _ in range(64)]


@contextlib.contextmanager
def database():
    with contextlib.closing(sqlite3.connect(DATA/"library.sqlite3", timeout=30)) as db, db:
        yield db


@lru_cache(maxsize=128)
def waveform(path, duration):
    # Reduce decoded audio to one RMS envelope for the whole timeline in FFmpeg.
    frame = max(1, round(8000 * duration / 360))
    filters = (f"aresample=8000,aformat=channel_layouts=mono,asetnsamples=n={frame}:p=0,"
               "astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=RMS_level,"
               "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-")
    result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path),
                             "-map", "0:a:0", "-af", filters, "-f", "null", "-"],
                            capture_output=True, check=True)
    values = re.findall(rb"lavfi\.astats\.Overall\.RMS_level=([^\s]+)", result.stdout)
    return [round(min(1, max(0, (float(db)+55)/55)), 3) for db in values]


def clean(value):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", value).strip(" .")[:160].rstrip(" .")
    if re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)", name, re.I):
        name = "_" + name
    return name or "Untitled"


def make_zip(target, tracks, layout, include_cues=False):
    if layout not in ("genre", "position", "nested", "playlist"):
        raise ValueError("Choose an export layout.")
    seen = set()
    exported = []
    with zipfile.ZipFile(target, "w", allowZip64=True) as archive:
        for index, track in enumerate(tracks, 1):
            parts = {"genre": [track["genre"]], "position": [track["position"]],
                     "nested": [track["position"], track["genre"]], "playlist": ["Generated Playlist"]}[layout]
            folder = "/".join(clean(p) for p in parts)
            filename = clean(track["filename"])
            if layout == "playlist":
                filename = f"{index:03d} - {filename}"
            base, ext = os.path.splitext(filename)
            path = f"{folder}/{filename}"
            count = 1
            while path.casefold() in seen:
                count += 1
                path = f"{folder}/{base} ({count}){ext}"
            seen.add(path.casefold())
            archive.write(DATA/track["id"], path)
            exported.append((track, path))
        if exported:
            from playlist_export import write_metadata
            write_metadata(archive, exported, include_cues, layout)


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
            with digest_locks[int(fingerprint[:2],16) % len(digest_locks)], import_slots, database() as db:
                existing = db.execute("SELECT id FROM tracks WHERE digest=?", (fingerprint,)).fetchone()
                if existing:
                    path.unlink()
                    return self.reply({"duplicate": True, "id": existing[0]})
                track = analyze(path, filename, args.get("folder", [""])[0])
                track.update(id=track_id, filename=filename, importFolder=args.get("folder", [""])[0])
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

    def track_ids(self, ordered=False):
        size = int(self.headers.get("Content-Length", 0))
        if not 0 < size <= 16*1024*1024:
            raise ValueError("Invalid track selection.")
        ids = json.loads(self.rfile.read(size))
        if not isinstance(ids, list) or not ids or not all(isinstance(i,str) and re.fullmatch(r"[0-9a-f]{32}",i) for i in ids):
            raise ValueError("Invalid track selection.")
        return list(dict.fromkeys(ids)) if ordered else set(ids)

    def send_zip(self, out, layout):
        size = out.tell()
        out.seek(0)
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Disposition", f'attachment; filename="DJMusic-{layout}.zip"')
        self.send_header("Content-Length", str(size))
        self.end_headers()
        shutil.copyfileobj(out, self.wfile)

    def do_POST(self):
        if not self.writable():
            return
        try:
            url = urlsplit(self.path)
            if url.path == "/api/move":
                args = parse_qs(url.query)
                tracks = move_tracks(self.track_ids(), args.get("field", [""])[0], args.get("folder", [""])[0])
                return self.reply(tracks)
            if url.path == "/api/export":
                ids = self.track_ids(ordered=True)
                args = parse_qs(url.query)
                layout = args.get("layout", [""])[0]
                include_cues = args.get("cues", ["no"])[0] == "yes"
                with tempfile.TemporaryFile() as out:
                    with analysis_slots, database() as db:
                        wanted = set(ids)
                        by_id = {tid:json.loads(meta) for tid,meta in db.execute(
                            "SELECT id, metadata FROM tracks WHERE duplicate_of IS NULL") if tid in wanted}
                        tracks = [by_id[tid] for tid in ids if tid in by_id]
                        if len(tracks) != len(ids):
                            return self.reply({"error":"Library changed. Refresh and export again."}, 409)
                        make_zip(out, tracks, layout, include_cues)
                    self.send_zip(out, layout)
                return
            if self.path in ("/api/clear-exported", "/api/reset"):
                ids = self.track_ids() if self.path == "/api/clear-exported" else None
                with analysis_slots:
                    remove_tracks(ids)
                return self.reply({"cleared": True})
            if re.fullmatch(r"/api/(?:classify|energy)/[0-9a-f]{32}", self.path):
                with analysis_slots:
                    return self.reply(reclassify(self.path.rsplit("/",1)[-1], energy_only=self.path.startswith("/api/energy/")))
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
        except LookupError as err:
            self.reply({"error": str(err)}, 409)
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
            self.reply(move_tracks([track_id], field, value)[0])
        except LookupError as err:
            self.reply({"error": str(err)}, 404)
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
                self.send_zip(out, layout)
            return
        if re.fullmatch(r"/api/waveform/[0-9a-f]{32}", url.path):
            track_id = url.path.split("/")[-1]
            with database() as db:
                row = db.execute("SELECT metadata FROM tracks WHERE id=?", (track_id,)).fetchone()
            if not row:
                return self.reply({"error": "Track missing."}, 404)
            try:
                peaks = waveform(DATA/track_id, json.loads(row[0])["duration"])
            except (OSError, subprocess.SubprocessError, ValueError, KeyError):
                return self.reply({"error": "Waveform unavailable."}, 422)
            return self.reply(peaks)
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


def move_tracks(ids, field, value):
    if field not in ("genre", "position") or not isinstance(value, str) or not 0 < len(value.strip()) <= 80:
        raise ValueError("Choose a genre or set position of 1–80 characters.")
    value = value.strip()
    if field == "position" and value not in POSITIONS:
        raise ValueError("Unknown set position.")
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        if field == "genre":
            if value not in GENRES and (clean(value) != value or clean(value).casefold() in
                    {clean(g).casefold() for g in GENRES}):
                raise ValueError("Choose a distinct, filename-safe genre name.")
            db.execute("INSERT OR IGNORE INTO genres VALUES (?)", (value,))
            value = db.execute("SELECT name FROM genres WHERE name=? COLLATE NOCASE", (value,)).fetchone()[0]
        updated = []
        for track_id in ids:
            row = db.execute("SELECT metadata FROM tracks WHERE id=? AND duplicate_of IS NULL", (track_id,)).fetchone()
            if not row:
                raise LookupError("A selected track is missing. Refresh the library and try again.")
            track = json.loads(row[0])
            track[field] = value
            track["source" if field == "genre" else "positionReason"] = "Your selection"
            updated.append(track)
        db.executemany("UPDATE tracks SET metadata=? WHERE id=?", ((json.dumps(t),t["id"]) for t in updated))
    return updated


def reclassify(track_id, energy_only=False):
    with database() as db:
        row = db.execute("SELECT metadata FROM tracks WHERE id=?", (track_id,)).fetchone()
        if not row:
            raise ValueError("Track no longer exists.")
        old = json.loads(row[0])
        folder = old.get("importFolder", old["genre"] if old["source"] == "Source folder" else "")
        result = analyze(DATA/track_id, old["filename"], folder)
        db.execute("BEGIN IMMEDIATE")
        current = json.loads(db.execute("SELECT metadata FROM tracks WHERE id=?", (track_id,)).fetchone()[0])
        current.update(energy=result["energy"], energyScore=result["energyScore"])
        if energy_only:
            db.execute("UPDATE tracks SET metadata=? WHERE id=?", (json.dumps(current), track_id))
            return current
        current["openingRank"] = result["openingRank"]
        if current.get("positionReason") != "Your selection":
            current.update(position=result["position"], positionReason=result["positionReason"])
        if current["source"] != "Your selection":
            current.update(genre=result["genre"], source=result["source"])
        db.execute("UPDATE tracks SET metadata=? WHERE id=?", (json.dumps(current),track_id))
    return current


def drain_removed():
    # Queue deletions in the same transaction as removing the library records.
    # Windows may temporarily lock a file being auditioned in another tab.
    with database() as db:
        for (track_id,) in db.execute("SELECT id FROM removed_files").fetchall():
            try:
                (DATA/track_id).unlink(missing_ok=True)
            except PermissionError:
                continue
            db.execute("DELETE FROM removed_files WHERE id=?", (track_id,))


def remove_tracks(ids):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute("SELECT id,duplicate_of FROM tracks").fetchall()
        removed = [(tid,) for tid,parent in rows if ids is None or tid in ids or parent in ids]
        db.executemany("INSERT OR IGNORE INTO removed_files VALUES (?)", removed)
        db.executemany("DELETE FROM tracks WHERE id=?", removed)
    drain_removed()


def sync_rekordbox(content):
    root = ET.fromstring(content)
    collection = root.find("COLLECTION")
    if root.tag != "DJ_PLAYLISTS" or collection is None:
        raise ValueError("Choose an exported rekordbox collection XML.")
    references = {}
    for node in collection.findall("TRACK"):
        try:
            size = int(node.get("Size", ""))
            filename = unquote(urlsplit(node.get("Location", "")).path).replace(chr(92), "/").split("/")[-1]
        except ValueError:
            continue
        if filename and size > 0:
            try:
                bpm = float(node.get("AverageBpm", ""))
                if not math.isfinite(bpm) or not 0 < bpm <= 999:
                    bpm = None
            except ValueError:
                bpm = None
            marks = [dict(mark.attrib) for mark in node.findall("POSITION_MARK")]
            grid = [dict(mark.attrib) for mark in node.findall("TEMPO")]
            item = {"bpm": bpm, "cuePoints": marks, "beatGrid": grid}
            bucket = references.setdefault((filename.casefold(), size), [])
            if item not in bucket:
                bucket.append(item)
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
            values = references.get(identity, [])
            if len(tracks) == len(values) == 1:
                track = tracks[0]
                info = values[0]
                if info["bpm"] is not None:
                    track.update(bpm=info["bpm"], bpmSource="rekordbox XML")
                track.update(cuePoints=info["cuePoints"], beatGrid=info["beatGrid"], rekordboxMatched=True)
                db.execute("UPDATE tracks SET metadata=? WHERE id=?", (json.dumps(track), track["id"]))
                updated += 1
    return {"matched": updated}


def initialize():
    DATA.mkdir(parents=True, exist_ok=True)
    with database() as db:
        db.execute("CREATE TABLE IF NOT EXISTS tracks(id TEXT PRIMARY KEY, metadata TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS removed_files(id TEXT PRIMARY KEY)")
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

    drain_removed()


if __name__ == "__main__":
    if not all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")):
        raise SystemExit("Install FFmpeg and add its bin directory to PATH. See README.md.")
    initialize()
    port = int(os.environ.get("PORT", 8765))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Open http://127.0.0.1:{server.server_port} in your browser.", flush=True)
    server.serve_forever()
