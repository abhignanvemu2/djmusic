import concurrent.futures
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

import numpy as np

import analysis
import server


class TempoTests(unittest.TestCase):
    def test_fractional_slow_and_fast_pulses(self):
        t = np.arange(analysis.RATE*20)/analysis.RATE
        for bpm in (72, 95, 124.6, 127.5, 140, 174, 205):
            with self.subTest(bpm=bpm):
                phase = t % (60/bpm)
                hat = t % (30/bpm)
                audio = np.exp(-phase*35)*np.cos(2*np.pi*72*phase)
                audio += .15*np.exp(-hat*150)*np.cos(2*np.pi*3200*hat)
                estimate, _ = analysis.measured_tempo(audio)
                self.assertAlmostEqual(estimate, bpm, delta=.1)
        self.assertEqual(analysis.measured_tempo(np.zeros_like(t)), (None,0))

    def test_tags(self):
        self.assertEqual(analysis.tagged_tempo({"tbpm": "128,37"}), 128.37)
        self.assertIsNone(analysis.tagged_tempo({"bpm": "0"}))


class ImportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        override = patch.object(server,"DATA",self.data)
        override.start()
        self.addCleanup(override.stop)

    def test_migrate_existing_library_twice(self):
        with sqlite3.connect(self.data/"library.sqlite3") as db:
            db.execute("CREATE TABLE tracks(id TEXT PRIMARY KEY, metadata TEXT NOT NULL)")
            for key, contents in (("old", b"same"), ("copy", b"same"), ("other", b"other")):
                (self.data/key).write_bytes(contents)
                db.execute("INSERT INTO tracks VALUES (?,?)", (key,json.dumps({"title":key})))
        server.initialize()
        server.initialize()
        with server.database() as db:
            rows = db.execute("SELECT id,duplicate_of FROM tracks ORDER BY rowid").fetchall()
        self.assertEqual(rows, [("old",None),("copy","old"),("other",None)])
        self.assertTrue((self.data/"copy").exists())

    def test_concurrent_upload_and_rekordbox_sync(self):
        server.initialize()
        with server.ThreadingHTTPServer(("127.0.0.1",0),server.Handler) as http:
            thread = threading.Thread(target=http.serve_forever)
            thread.start()
            def call(path, method="GET", body=None):
                url = f"http://127.0.0.1:{http.server_port}"+path
                with urlopen(Request(url, data=body, method=method)) as response:
                    return json.load(response)
            try:
                with patch.object(server,"analyze",side_effect=lambda *_: {"bpm":126,"genre":"House"}) as analyze:
                    def upload(name):
                        return call("/api/import?name="+name,"PUT",b"original")
                    with concurrent.futures.ThreadPoolExecutor() as executor:
                        results = list(executor.map(upload, ["song.mp3","renamed.mp3"]))
                    self.assertEqual(analyze.call_count,1)
                    self.assertEqual(sum(bool(r.get("duplicate")) for r in results),1)
                    track, = call("/api/library")["tracks"]
                    def xml(bpm):
                        return f'<TRACK Size="8" Location="file://localhost/C:/{track["filename"]}" AverageBpm="{bpm}"/>'
                    def sync(rows):
                        return call("/api/rekordbox","POST",("<DJ_PLAYLISTS><COLLECTION>"+rows+
                                    "</COLLECTION></DJ_PLAYLISTS>").encode())["matched"]
                    self.assertEqual(sync(xml(125.75)+xml(140)),0)
                    self.assertEqual(sync(xml(125.75)),1)
                    self.assertEqual(call("/api/library")["tracks"][0]["bpm"],125.75)
                    marks = '<POSITION_MARK Name="Drop" Type="0" Start="12.5" Num="0"/><TEMPO Inizio="0" Bpm="125.75" Metro="4/4" Battito="1"/>'
                    self.assertEqual(sync(xml(125.75).replace("/>",">"+marks+"</TRACK>")),1)
                    synced = call("/api/library")["tracks"][0]
                    self.assertEqual(synced["cuePoints"][0]["Start"],"12.5")
                    self.assertEqual(synced["beatGrid"][0]["Bpm"],"125.75")
                    call("/api/import?name="+track["filename"], "PUT", b"different")
                    self.assertEqual(len(call("/api/library")["tracks"]),2)
            finally:
                http.shutdown()
                thread.join()
