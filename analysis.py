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
    # A sub-frame period search across repeated beats reduces integer-lag bias.
    # Weight the first beat more heavily to distinguish the pulse from its multiples.
    periods = np.arange(60*RATE/HOP/210, 60*RATE/HOP/55, .02)
    ac /= ac[0]
    indices = np.arange(len(ac))
    scores = np.zeros_like(periods)
    weights = np.zeros_like(periods)
    for beat in range(1, 17):
        lag = periods * beat
        valid = lag < len(ac)*.65
        weight = valid / np.sqrt(beat)
        scores += weight * np.interp(lag, indices, ac)
        weights += weight
    scores /= np.maximum(weights, 1)
    # Favor the faster pulse only when a half-period is nearly as strongly supported.
    best = np.argmax(scores)
    half = np.argmin(np.abs(periods - periods[best]/2))
    if abs(periods[half]*2-periods[best]) < .3 and scores[half] >= .91*scores[best]:
        best = half
    strength = float(scores[best])
    if strength < .14:
        return None, 0
    period = periods[best]
    # Refine against distant autocorrelation peaks where one frame of error matters less.
    weighted_sum = total_weight = 0.0
    for beat in range(1, 33):
        target = beat*period
        if target >= len(ac)*.65:
            break
        center = round(target)
        radius = max(2, round(period*.07))
        peak = center-radius + int(np.argmax(ac[center-radius:center+radius+1]))
        if abs(peak-target) >= radius or ac[peak] < .1:
            continue
        left, middle, right = ac[peak-1:peak+2]
        curvature = left-2*middle+right
        offset = .5*(left-right)/curvature if curvature < 0 else 0
        weight = middle*beat**2
        weighted_sum += weight*(peak+offset)/beat
        total_weight += weight
    if total_weight:
        period = weighted_sum/total_weight
    return 60*RATE/HOP/period, strength


def measured_tempo(samples):
    # Short frames preserve drum timing; band normalization limits bright hi-hat dominance.
    frames = np.lib.stride_tricks.sliding_window_view(samples, 512)[::HOP]
    mag = np.log1p(np.abs(np.fft.rfft(frames*np.hanning(512), axis=1)))
    flux = np.maximum(np.diff(mag, axis=0), 0)
    onset = np.zeros(len(flux))
    for band, weight in [(slice(1, 9), .55), (slice(9, 70), .30), (slice(70, None), .15)]:
        envelope = flux[:, band].mean(axis=1)
        onset += weight * envelope / max(np.quantile(envelope, .98), .01)
    return tempo(onset)


def tagged_tempo(tags):
    for field in ("bpm", "tbpm", "tempo", "tmpo"):
        value = tags.get(field, "").strip().replace(",", ".")
        if re.fullmatch(r"\d+(?:\.\d+)?", value) and 0 < float(value) <= 999:
            return round(float(value), 2)
    return None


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
    bpm, groove = measured_tempo(samples)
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
    length = min(24, duration/2) if duration >= 9 else duration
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
    bpm = tagged_tempo(tags)
    bpm_source = "File tag" if bpm else "Audio estimate"
    if bpm is None and beats:
        center = max(beats, key=lambda pair: sum(g for b,g in beats if abs(b-pair[0]) < .8))[0]
        group = [(b,g) for b,g in beats if abs(b-center) < .8]
        bpm = round(sum(b*g for b,g in group) / sum(g for _,g in group), 1)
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
                duration=round(duration), bpm=bpm, bpmSource=bpm_source, key=name, camelot=code, energy=energy,
                genre=genre, source=source, position=position)
