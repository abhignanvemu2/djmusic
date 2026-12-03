import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
from scipy.io import wavfile

import analysis
import server


def fixture(path):
    rate = 22050
    t = np.arange(rate*15)/rate
    phase = t % (60/128)
    kick = .65*np.exp(-phase*65)*np.cos(2*np.pi*72*phase)
    chord = sum(.09*np.sin(2*np.pi*f*t) for f in (220,261.626,329.628))
    wavfile.write(path, rate, ((kick+chord)*32767).astype("int16"))


class LibraryTests(unittest.TestCase):
    def test_audio_estimates_and_genre_hint(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"fixture.wav"
            fixture(path)
            track = analysis.analyze(path, "record.wav", "crate/Deep House")
            self.assertEqual(track["bpm"], 128)
            self.assertEqual((track["key"], track["camelot"]), ("A minor", "8A"))
            self.assertEqual(track["genre"], "Deep House")

    def test_energy_depends_on_rhythm_and_resists_gain_changes(self):
        t = np.arange(analysis.RATE*12)/analysis.RATE
        tone = .12*np.sin(2*np.pi*220*t)
        kick = .7*np.exp(-(t%(60/128))*48)*np.cos(2*np.pi*65*(t%(60/128)))
        hats = .4*np.exp(-(t%(60/128/4))*65)*np.sin(2*np.pi*3200*t)
        def score(audio):
            return analysis.energy_score([analysis.features(audio.astype(np.float32))[-1]])
        self.assertEqual(score(np.zeros_like(t)),1)
        full = score(tone+kick+hats)
        self.assertGreater(full,score(tone)+2)
        self.assertLessEqual(full,10)
        self.assertLessEqual(abs(full-score((tone+kick+hats)*.5)),1)

    def test_export_layouts_and_collisions(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, "DATA", Path(tmp)):
            tracks = []
            for index in ("1","2"):
                (Path(tmp)/index).write_bytes(index.encode())
                tracks.append(dict(id=index, filename="song.wav", genre="Minimal / Deep Tech", position="Closing"))
            for layout, prefix in [("genre","Minimal - Deep Tech"),("position","Closing"),
                                   ("nested","Closing/Minimal - Deep Tech")]:
                out = io.BytesIO()
                server.make_zip(out, tracks, layout)
                with zipfile.ZipFile(out) as archive:
                    self.assertEqual(archive.read(prefix+"/song.wav"), b"1")
                    self.assertEqual(archive.read(prefix+"/song (2).wav"), b"2")
