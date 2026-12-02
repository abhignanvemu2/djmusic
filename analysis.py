"""Local audio feature extraction for DJ library preparation."""
import json
import re
import subprocess

import numpy as np
from scipy import signal
from scipy.ndimage import maximum_filter1d

GENRES = ["Afro House", "Afro Tech", "Organic House", "Deep House", "Melodic House",
          "Melodic Techno", "Progressive House", "Tech House", "House", "Techno",
          "Hard Techno", "Industrial Techno", "Peak-Time Techno", "Hypnotic Techno",
          "Minimal Techno", "Trance", "Drum & Bass", "Amapiano", "Funky House",
          "Disco House", "Bass House", "Minimal / Deep Tech", "Hardgroove Techno",
          "Psytrance", "UK Garage", "Breakbeat", "Other"]
POSITIONS = ["Opening", "Peak Time", "Closing"]
NOTES = ["C", "D♭", "D", "E♭", "E", "F", "G♭", "G", "A♭", "A", "B♭", "B"]
MAJOR = [8, 3, 10, 5, 12, 7, 2, 9, 4, 11, 6, 1]
MINOR = [5, 12, 7, 2, 9, 4, 11, 6, 1, 8, 3, 10]
RATE, HOP, FRAME = 11025, 110, 4096


def tempo(onsets):
    rhythm = onsets - np.mean(onsets)
    if len(rhythm) < 240 or np.linalg.norm(rhythm) < 1e-6:
        return None, 0
    ac = signal.correlate(rhythm, rhythm, method="fft")[len(rhythm)-1:]
    lags = np.arange(round(60*RATE/HOP/195), round(60*RATE/HOP/65)+1)
    score = ac[lags] + 0.45*ac[2*lags]
    lag = lags[np.argmax(score)]
    strength = ac[lag] / max(1e-8, ac[0])
    if strength < 0.10:
        return None, float(strength)
    a, b, c = ac[lag-1:lag+2]
    offset = np.clip(0.5*(a-c)/(a-2*b+c), -0.5, 0.5) if a-2*b+c else 0
    return round(60*RATE/HOP/(lag+offset)), float(strength)


def key(chroma):
    if np.std(chroma) < 1e-8:
        return "Unknown", ""
    candidates = []
    for mode, weights, wheel, letter in [
        ("major", [6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88], MAJOR, "B"),
        ("minor", [6.33,2.68,3.52,5.38,2.6,3.53,2.54,4.75,3.98,2.69,3.34,3.17], MINOR, "A")]:
        for root in range(12):
            score = np.corrcoef(chroma, np.roll(weights, root))[0, 1]
            candidates.append((score, f"{NOTES[root]} {mode}", f"{wheel[root]}{letter}"))
    score, name, code = max(candidates)
    return (name, code) if score > 0.4 else ("Unknown", "")


def features(samples):
    frames = np.lib.stride_tricks.sliding_window_view(samples, FRAME)[::HOP]
    spectrum = np.abs(np.fft.rfft(frames * np.hanning(FRAME), axis=1))
    freq = np.fft.rfftfreq(FRAME, 1/RATE)
    # Positive spectral flux captures attacks across the percussion spectrum.
    logmag = np.log1p(spectrum)
    onsets = np.maximum(np.diff(logmag, axis=0), 0).mean(axis=1)
    bpm, groove = tempo(onsets)
    rms = np.sqrt(np.mean(frames[::10]**2, axis=1))
    loud = np.clip((20*np.log10(rms + 1e-8) + 42)/36, 0, 1)
    brightness = spectrum[:, freq > 1800].sum() / max(1e-8, spectrum.sum())
    attack = min(1, np.quantile(onsets, .90)*65)
    drive = .55*loud + .24*attack + .12*min(1, brightness*4) + .09*np.clip(groove, 0, 1)
    mean = spectrum.mean(axis=0)
    peaks = (mean == maximum_filter1d(mean, 5)) & (freq > 48) & (freq < 3000)
    notes = np.rint(69 + 12*np.log2(freq[peaks]/440)).astype(int) % 12
    chroma = np.bincount(notes, weights=mean[peaks], minlength=12)
    return bpm, groove, drive, chroma, attack


def normalized(name):
    return re.sub(r"[^a-z0-9]+", " ", name.lower().replace("&", " and ")).strip()


def analyze(path, filename, folder):
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_format", "-show_streams",
                            "-of", "json", str(path)], capture_output=True, check=True)
    info = json.loads(probe.stdout)
    stream = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    if not stream:
        raise ValueError("This file has no audio stream.")
    duration = float(info["format"].get("duration") or stream.get("duration") or 0)
    if duration < 2:
        raise ValueError("At least two seconds of audio are required.")
    tags = {k.lower(): str(v) for block in (info["format"], stream)
            for k, v in block.get("tags", {}).items()}
    # Sample the intro, body and outro independently to avoid artificial beat boundaries.
    length = min(10, duration/3) if duration >= 9 else duration
    starts = np.linspace(0, duration-length, 5) if duration >= 9 else [0]
    windows = []
    for start in starts:
        pcm = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(start), "-i", str(path),
                              "-t", str(length), "-map", "0:a:0", "-ac", "1", "-ar", str(RATE),
                              "-f", "f32le", "-"], capture_output=True, check=True)
        samples = np.frombuffer(pcm.stdout, dtype="<f4")
        if len(samples) >= FRAME+HOP:
            windows.append(features(samples))
    if not windows:
        raise ValueError("Could not decode enough audio.")
    beats = [(b,g) for b,g,*_ in windows if b]
    bpm = max(beats, key=lambda pair: sum(g for b,g in beats if abs(b-pair[0]) <= 2))[0] if beats else None
    name, code = key(np.sum([w[3] for w in windows], axis=0))
    curve = np.array([np.mean(w[2]) for w in windows])
    drive = np.quantile(curve, .65)
    energy = "High" if drive >= .73 else "Medium" if drive >= .49 else "Low"
    resolve = max(curve) - curve[-1]
    position = "Closing" if resolve > .14 and curve.argmax() > 0 else (
        "Peak Time" if energy == "High" or (drive > .63 and max(curve)-curve[0] > .12)
        else "Opening")
    genre, source = "Other", "Review suggested"
    for hint, label in [(tags.get("genre", ""), "Embedded genre"), (folder, "Source folder"),
                        (filename, "Filename")]:
        hay = " " + normalized(hint) + " "
        match = next((g for g in sorted(GENRES, key=len, reverse=True)
                      if " "+normalized(g)+" " in hay), None)
        if match:
            genre, source = match, label
            break
    else:
        if bpm and np.median([w[1] for w in windows]) > .22:
            if 115 <= bpm <= 129:
                genre = "House"
            elif 130 <= bpm <= 150:
                genre = "Techno"
            elif 165 <= bpm <= 185:
                genre = "Drum & Bass"
            if genre != "Other":
                source = "Tempo and rhythm estimate"
    return dict(title=tags.get("title") or filename.rsplit(".", 1)[0], artist=tags.get("artist",""),
                duration=round(duration), bpm=bpm, key=name, camelot=code, energy=energy,
                genre=genre, source=source, position=position)
