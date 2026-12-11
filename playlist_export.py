"""Portable playlists and rekordbox metadata for an extracted ZIP."""
import json
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

RELINK = '''from pathlib import Path
import xml.etree.ElementTree as ET
root = Path(__file__).resolve().parent
tree = ET.parse(root / "rekordbox-template.xml")
for track in tree.getroot().find("COLLECTION").findall("TRACK"):
    path = (root / track.get("Location")).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise SystemExit("Missing exported audio: " + str(path))
    track.set("Location", path.as_uri().replace("file:///", "file://localhost/", 1))
tree.write(root / "rekordbox.xml", encoding="utf-8", xml_declaration=True)
print("Created", root / "rekordbox.xml")
'''

def write_metadata(archive, exported, include_cues, layout):
    root = ET.Element("DJ_PLAYLISTS", Version="1.0.0")
    ET.SubElement(root, "PRODUCT", Name="DJMusic", Version="1.0", Company="DJMusic")
    collection = ET.SubElement(root, "COLLECTION", Entries=str(len(exported)))
    groups = defaultdict(list)
    lines = ["#EXTM3U"]
    missing = []
    for index, (track, path) in enumerate(exported, 1):
        attrs = {"TrackID": str(index), "Name": str(track.get("title") or track["filename"]),
                 "Artist": str(track.get("artist") or ""), "Genre": str(track.get("genre") or ""),
                 "Location": path, "Size": str(archive.getinfo(path).file_size)}
        if track.get("bpm"):
            attrs["AverageBpm"] = str(track["bpm"])
        if track.get("duration") is not None:
            attrs["TotalTime"] = str(max(0, round(track["duration"])))
        if track.get("key"):
            attrs["Tonality"] = str(track["key"])
        if track.get("energyScore"):
            attrs["Comments"] = "Energy " + str(track["energyScore"]) + "/10"
        node = ET.SubElement(collection, "TRACK", attrs)
        for marker in track.get("beatGrid", []):
            ET.SubElement(node, "TEMPO", marker)
        if include_cues:
            for marker in track.get("cuePoints", []):
                ET.SubElement(node, "POSITION_MARK", marker)
            if not track.get("cuePoints"):
                missing.append(path)
        groups[path.rsplit("/", 1)[0]].append(str(index))
        lines.append(path)
    playlists = ET.SubElement(root, "PLAYLISTS")
    folder = ET.SubElement(playlists, "NODE", Type="0", Name="ROOT", Count=str(len(groups)))
    for name, keys in groups.items():
        playlist = ET.SubElement(folder, "NODE", Type="1", Name=name, KeyType="0", Entries=str(len(keys)))
        for key in keys:
            ET.SubElement(playlist, "TRACK", Key=key)
    archive.writestr("playlist.m3u8", "\n".join(lines) + "\n")
    archive.writestr("rekordbox-template.xml", ET.tostring(root, encoding="utf-8", xml_declaration=True))
    archive.writestr("prepare_rekordbox.py", RELINK)
    archive.writestr("Prepare Rekordbox.cmd", '@echo off\r\ncd /d "%~dp0"\r\npy prepare_rekordbox.py\r\npause\r\n')
    archive.writestr("EXPORT-INSTRUCTIONS.txt", "Extract the entire ZIP first. Run Prepare Rekordbox.cmd (Windows) or python3 prepare_rekordbox.py in the extracted folder. In rekordbox Preferences select rekordbox.xml as the imported XML library, then import its playlist. Use rekordbox Export mode to prepare a CDJ USB.\nCue mode: " + ("Preserve imported cues" if include_cues else "Omit cue markers from XML; existing rekordbox library cues and original audio tags are not changed.") + "\n" + ("Tracks without imported cues:\n" + "\n".join(missing) if missing else ""))
