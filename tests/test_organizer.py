import io
import json
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np

import analysis
import server


class SuggestionTests(unittest.TestCase):
    def test_body_outweighs_mix_out_fade(self):
        for curve, attack, groove, expected in [
            ([.4,.85,.88,.85,.25], .85,.7,"Peak Time"),
            ([.35,.62,.69,.65,.32], .50,.4,"Opening"),
            ([.35,.68,.69,.52,.4], .55,.4,"Closing"),
        ]:
            _, position, _, _ = analysis.set_suggestion(np.array(curve), [attack]*5, [groove]*5)
            self.assertEqual(position,expected)

    def test_high_energy_closer_and_middle_breakdown(self):
        def classify(curve):
            return analysis.set_suggestion(np.array(curve), [.85]*5, [.75]*5)
        self.assertEqual(classify([.5,.92,.93,.55,.40])[:2], ("High","Closing"))
        self.assertEqual(classify([.5,.92,.93,.55,.91])[1], "Peak Time")

    def test_folder_role_requires_whole_folder_name(self):
        self.assertEqual(analysis.folder_position("Club/Closing/Hard Techno"), "Closing")
        self.assertEqual(analysis.folder_position("Crates/Warm-Up"), "Opening")
        self.assertIsNone(analysis.folder_position("Club/Peak-Time Techno"))

    def test_genre_evidence(self):
        for tag,folder,name,bpm,kicks,energy,genre in [
            ("Techno", "Schranz", "a.wav",145,.7,"High","Hard Techno"),
            ("Deep House", "Hard Techno", "a.wav",145,.7,"High","Deep House"),
            ("Other", "", "Techno_Hard.wav",145,.7,"High","Hard Techno"),
            ("", "", "a.wav",156,.75,"High","Hard Techno"),
            ("", "", "a.wav",158,.65,"Medium","Techno"),
            ("", "", "a.wav",174,.2,"High","Drum & Bass"),
            ("", "", "a.wav",156,.1,"Low","Other"),
        ]:
            self.assertEqual(analysis.suggest_genre(tag,folder,name,bpm,.4,kicks,energy)[0],genre)


class FinishSetTests(unittest.TestCase):
    def test_recheck_saved_audio_preserves_manual_choices_and_rekordbox_bpm(self):
        from test_library import fixture
        with tempfile.TemporaryDirectory() as folder, patch.object(server,"DATA",Path(folder)):
            server.initialize()
            tid = "a"*32
            fixture(server.DATA/tid)
            track = dict(id=tid,filename="record.wav",bpm=127.9,bpmSource="rekordbox XML",
                         genre="Club Mix",source="Your selection",position="Closing",positionReason="Your selection")
            with server.database() as db:
                db.execute("INSERT INTO tracks(id,metadata) VALUES(?,?)",(tid,json.dumps(track)))
            updated = server.reclassify(tid)
            self.assertEqual((updated["genre"],updated["position"],updated["bpm"]),("Club Mix","Closing",127.9))
            self.assertIsInstance(updated["openingRank"],float)

    def test_bulk_move_preserves_independent_assignments_and_rolls_back(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(server,"DATA",Path(folder)):
            server.initialize()
            ids = ["a"*32,"b"*32]
            with server.database() as db:
                for tid in ids:
                    track = dict(id=tid,genre="Techno",position="Closing",bpm=130)
                    db.execute("INSERT INTO tracks(id,metadata) VALUES(?,?)",(tid,json.dumps(track)))
            moved = server.move_tracks(ids,"genre","Club Mix")
            self.assertTrue(all(t["position"] == "Closing" and t["source"] == "Your selection" for t in moved))
            moved = server.move_tracks(ids,"position","Opening")
            self.assertTrue(all(t["genre"] == "Club Mix" and t["positionReason"] == "Your selection" for t in moved))
            with self.assertRaises(LookupError):
                server.move_tracks([ids[0],"c"*32],"genre","Missing batch")
            with server.database() as db:
                persisted = [json.loads(r[0]) for r in db.execute("SELECT metadata FROM tracks")]
                self.assertEqual(persisted,moved)
                self.assertIsNone(db.execute("SELECT name FROM genres WHERE name='Missing batch'").fetchone())

    def test_export_snapshot_clear_and_reset(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(server,"DATA",Path(folder)):
            server.initialize()
            def add(key,duplicate=None):
                tid = key*32
                t = dict(id=tid,title=key,filename=key+".mp3",genre="House",position="Opening")
                (server.DATA/tid).write_bytes(key.encode())
                with server.database() as db:
                    db.execute("INSERT INTO tracks(id,metadata,duplicate_of) VALUES(?,?,?)",(tid,json.dumps(t),duplicate))
                return tid
            first = add("a")
            copy = add("b",first)
            with server.ThreadingHTTPServer(("127.0.0.1",0),server.Handler) as http:
                thread = threading.Thread(target=http.serve_forever)
                thread.start()
                def post(path, ids=None):
                    req = Request(f"http://127.0.0.1:{http.server_port}"+path,
                                  method="POST",data=json.dumps(ids).encode())
                    with urlopen(req) as response:
                        return response.read()
                try:
                    with self.assertRaises(HTTPError):
                        post("/api/export?layout=nested",[first,"f"*32])
                    archive = post("/api/export?layout=nested",[first])
                    with zipfile.ZipFile(io.BytesIO(archive)) as z:
                        self.assertEqual(z.read("Opening/House/a.mp3"),b"a")
                    self.assertTrue((server.DATA/first).exists())
                    second = add("c")
                    for _ in range(2):
                        post("/api/clear-exported",[first])
                    self.assertTrue((server.DATA/second).exists())
                    for tid in (first,copy):
                        self.assertFalse((server.DATA/tid).exists())
                    post("/api/reset")
                    self.assertFalse((server.DATA/second).exists())
                    with server.database() as db:
                        self.assertEqual(db.execute("SELECT count(*) FROM tracks").fetchone()[0],0)
                finally:
                    http.shutdown()
                    thread.join()
