import tempfile
import unittest
from pathlib import Path

import numpy as np
from scipy.io import wavfile

from server import waveform


class WaveformTests(unittest.TestCase):
    def test_overview_follows_amplitude_across_full_song(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"audio.wav"
            t = np.arange(16000)/8000
            samples = np.where(t < 1, 0, np.sin(2*np.pi*440*t)*.6)
            wavfile.write(path, 8000, (samples*32767).astype("int16"))
            peaks = waveform(path, 2)
            self.assertGreater(len(peaks), 300)
            self.assertEqual(max(peaks[:150]), 0)
            self.assertGreater(min(peaks[-150:]), .7)
