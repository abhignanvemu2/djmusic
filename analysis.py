"""Local audio feature extraction for DJ library preparation."""
import json
import re
import subprocess

import numpy as np
from scipy import fft, signal
from scipy.ndimage import maximum_filter1d

GENRES = ["Afro House", "Afro Tech", "Organic House", "Deep House", "Melodic House",
          "Melodic Techno", "Progressive House", "Tech House", "House", "Techno",
          "Hard Techno", "Industrial Techno", "Peak-Time Techno", "Hypnotic Techno",
          "Minimal Techno", "Trance", "Drum & Bass", "Amapiano", "Funky House",
          "Disco House", "Bass House", "Minimal / Deep Tech", "Hardgroove Techno",
          "Psytrance", "UK Garage", "Breakbeat", "Acid Techno", "Dub Techno",
          "Raw Techno", "Detroit Techno", "Acid House", "Soulful House", "Classic House",
          "Tribal House", "Jackin House", "Electro House", "Minimal House", "Hard House",
          "Nu Disco", "Indie Dance", "Electronica", "Downtempo", "Ambient", "Dubstep",
          "Jungle", "Hard Trance", "Uplifting Trance", "Progressive Trance",
          "Hardstyle", "Hard Dance", "Electro", "Garage House", "Other"]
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


WINDOWS = {size: np.hanning(size).astype(np.float32) for size in (512, FRAME)}


def magnitude(samples, size):
    frames = np.lib.stride_tricks.sliding_window_view(samples, size)[::HOP]
    return np.abs(fft.rfft(frames*WINDOWS[size], axis=1))


def measured_tempo(samples, short_spectrum=None):
    # Reuse the small-frame transform for tempo and energy analysis.
    if short_spectrum is None:
        short_spectrum = magnitude(samples, 512)
    mag = np.log1p(short_spectrum)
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


def section_energy(samples, mag, brightness, groove, kick_grid):
    # Normalize the attack detector to a section's level. A louder master alone
    # should not turn a sparse arrangement into a peak-energy track.
    rms = np.sqrt(np.mean(samples**2))
    if rms < 1e-5:
        return 0.0
    flux = np.maximum(np.diff(np.log1p(mag/max(rms, .01)), axis=0), 0).mean(axis=1)
    prominences = max(.025, np.median(flux)*1.5)
    hits, _ = signal.find_peaks(flux, distance=6, prominence=prominences)
    density = min(1, len(hits)*RATE/len(samples)/8)
    activity = min(1, float(np.mean(flux))/.11)
    level = np.clip((20*np.log10(rms)+46)/40, 0, 1)
    return float(.34*density + .22*activity + .14*min(1,brightness*3)
                 + .12*np.clip(groove,0,1) + .08*kick_grid + .10*level)


def energy_score(sections):
    # Weight the typical body more than an isolated drop or quiet mix-out.
    body = sections[1:-1] if len(sections) >= 3 else sections
    intensity = .7*np.median(body) + .3*np.quantile(body, .8)
    return int(np.clip(1 + np.floor(10*intensity), 1, 10))


def features(samples):
    frames = np.lib.stride_tricks.sliding_window_view(samples, FRAME)[::HOP]
    spectrum = magnitude(samples, FRAME)
    freq = np.fft.rfftfreq(FRAME, 1/RATE)
    # Positive spectral flux captures attacks across the percussion spectrum.
    logmag = np.log1p(spectrum)
    onsets = np.maximum(np.diff(logmag, axis=0), 0).mean(axis=1)
    short_spectrum = magnitude(samples, 512)
    bpm, groove = measured_tempo(samples, short_spectrum)
    rms = np.sqrt(np.mean(frames[::10]**2, axis=1))
    loud = np.clip((20*np.log10(rms + 1e-8) + 42)/36, 0, 1)
    brightness = spectrum[:, freq > 1800].sum() / max(1e-8, spectrum.sum())
    attack = min(1, np.quantile(onsets, .90)*65)
    drive = .55*loud + .24*attack + .12*min(1, brightness*4) + .09*np.clip(groove, 0, 1)
    mean = spectrum.mean(axis=0)
    peaks = (mean == maximum_filter1d(mean, 5)) & (freq > 48) & (freq < 3000)
    notes = np.rint(69 + 12*np.log2(freq[peaks]/440)).astype(int) % 12
    chroma = np.bincount(notes, weights=mean[peaks], minlength=12)
    # Count beats carrying a low-frequency attack at a consistent phase.
    kick_grid = 0.0
    if bpm:
        bass = np.maximum(np.diff(logmag[:, (freq >= 35) & (freq < 155)], axis=0), 0).mean(axis=1)
        period = 60*RATE/(HOP*bpm)
        peaks, _ = signal.find_peaks(bass, distance=max(1,int(period*.35)),
                                     prominence=max(.012, np.quantile(bass,.90)*.35))
        if len(peaks) >= 3:
            phases = np.exp(2j*np.pi*peaks/period)
            kick_grid = abs(phases.mean()) * min(1, len(peaks)*period/len(bass))
    return bpm, groove, drive, chroma, attack, kick_grid, section_energy(samples, short_spectrum, brightness, groove, kick_grid)


def normalized(name):
    return re.sub(r"[^a-z0-9]+", " ", name.lower().replace("&", " and ")).strip()


def set_suggestion(curve, attacks, grooves):
    curve = np.asarray(curve, dtype=float)
    attacks = np.asarray(attacks, dtype=float)
    grooves = np.clip(grooves, 0, 1)
    sections = .70*curve + .18*attacks + .12*grooves
    body = sections[1:-1] if len(sections) >= 3 else sections
    impact = float(np.median(body))
    energy = "High" if impact >= .72 else "Medium" if impact >= .46 else "Low"

    # For a DJ mix-out, only the last sample falls. A wind-down starts earlier.
    if len(sections) >= 5:
        early_peak = float(max(sections[1:3]))
        late, end = sections[-2:]
        release = early_peak - late
        resolving = (release >= .068 and end <= late+.02 and early_peak-end >= .12
                     and (late < .63 or release >= .15))
    else:
        resolving = False

    body_grooves = grooves[1:-1] if len(grooves) >= 3 else grooves
    body_attacks = attacks[1:-1] if len(attacks) >= 3 else attacks
    rhythmic_drive = np.median(body_grooves) >= .18 or np.median(body_attacks) >= .78
    if resolving:
        position = "Closing"
        reason = "The body reaches a crest, then eases across both late sections."
    elif rhythmic_drive and len(body) >= 2 and impact >= .70 and np.count_nonzero(body >= .68) >= 2:
        position = "Peak Time"
        reason = "Several body sections hold a driving pulse, even if the intro or outro is quieter."
    elif rhythmic_drive and len(body) >= 3 and max(body) >= .76 and max(body)-min(body) >= .14 and body[-1] >= .67:
        position = "Peak Time"
        reason = "A pronounced lift lands in a strong body section and the late groove stays driving."
    else:
        position = "Opening"
        reason = ("A restrained intro and moderate body leave room to build." if sections[0] <= .65
                  else "Tentative opener: there is limited evidence of a peak or a sustained release. Audition the intro.")
    if len(sections) < 3:
        reason = "Limited audio for judging the arrangement. Audition before placing this track."
    # A long quiet mix-in on a driving record should not outrank a gentle whole track.
    rank = .35*sections[0] + .45*impact + .20*max(body)
    return energy, position, reason, round(float(rank), 4)


def folder_position(folder):
    roles = {"opening": "Opening", "warm up": "Opening", "warmup": "Opening",
             "peak time": "Peak Time", "peaktime": "Peak Time",
             "closing": "Closing", "closers": "Closing"}
    for part in reversed(folder.replace(chr(92), "/").split("/")):
        role = roles.get(normalized(part))
        if role:
            return role
    return None


ALIASES = {"hardtechno": "Hard Techno", "schranz": "Hard Techno", "techno hard": "Hard Techno",
           "peak time driving": "Peak-Time Techno", "raw deep hypnotic": "Hypnotic Techno",
           "hardgroove": "Hardgroove Techno", "hard groove": "Hardgroove Techno", "dnb": "Drum & Bass",
           "drum n bass": "Drum & Bass", "ukg": "UK Garage", "psy trance": "Psytrance",
           "deep tech": "Minimal / Deep Tech",
           "afrotech": "Afro Tech", "afrohouse": "Afro House", "nudisco": "Nu Disco"}


def suggest_genre(tag, folder, filename, bpm, groove, kick_grid, energy):
    terms = {normalized(g): g for g in GENRES if g != "Other"}
    terms.update(ALIASES)
    candidates = []
    for hint, source in [(tag, "Embedded genre"), (folder, "Source folder"), (filename, "Filename")]:
        hay = " "+normalized(hint)+" "
        for term, genre in terms.items():
            if " "+term+" " in hay:
                candidates.append((genre, source, len(term)))
    if candidates:
        first_source = candidates[0][1]
        best = max((c for c in candidates if c[1] == first_source), key=lambda c:c[2])
        if best[0] in ("House", "Techno", "Trance"):
            related = [c for c in candidates if c[0].endswith(" "+best[0])]
            if related:
                best = max(related, key=lambda c:c[2])
        return best[:2]
    if bpm and groove >= .15:
        if kick_grid >= .50 and 140 <= bpm <= 185 and energy == "High":
            return "Hard Techno", "Fast, intense four-on-the-floor estimate"
        if kick_grid >= .45 and 129 <= bpm <= 170:
            return "Techno", "Steady kick pattern and tempo estimate"
        if 165 <= bpm <= 185 and kick_grid < .45:
            return "Drum & Bass", "Broken rhythm and tempo estimate"
        if kick_grid >= .40 and 115 <= bpm < 129:
            return "House", "Steady kick pattern and tempo estimate"
    return "Other", "Review suggested"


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
    energy, position, reason, opening_rank = set_suggestion(curve, [w[4] for w in windows],
                                                           [w[1] for w in windows])
    curated = folder_position(folder)
    if curated:
        position, reason = curated, "Set position from your imported folder."
    genre, source = suggest_genre(tags.get("genre",""), folder, filename, bpm,
                                  np.median([w[1] for w in windows]),
                                  np.median([w[5] for w in windows]), energy)
    return dict(title=tags.get("title") or filename.rsplit(".", 1)[0], artist=tags.get("artist",""),
                duration=round(duration), bpm=bpm, bpmSource=bpm_source, key=name, camelot=code, energy=energy,
                energyScore=energy_score([w[6] for w in windows]),
                genre=genre, source=source, position=position, positionReason=reason, openingRank=opening_rank)
