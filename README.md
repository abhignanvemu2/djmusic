# DJMusic

A local DJ library for analyzing tracks, finding harmonic matches and packing music for a gig. Runs in a browser on your computer. No account, API key or Docker required.

## Start on Windows

Install Python 3.11 or newer and FFmpeg. Both `ffmpeg` and `ffprobe` must be available on PATH. For example, run `winget install --id Gyan.FFmpeg -e`, then reopen PowerShell.

From the repository folder:

```powershell
py -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python server.py
```

Open **http://127.0.0.1:8765**. On macOS or Linux, install FFmpeg and use `python3 -m venv .venv` and `.venv/bin/python` for the remaining commands.

## Prepare a set

1. Choose **Import music** and select individual files or a folder (including subfolders). Keep the tab open until import finishes. Failed files are listed individually.
2. Combine BPM, key and energy filters. Expand any track to audition it and find matches across the entire library. Matching starts with equal energy. Enable additional conditions together. Results show the closest BPM first and include a preview control. Camelot matching accepts the same code, either wheel neighbor with the same letter, and the other letter at the same number.
3. Browse **Genre folders** or **Set position**. Expand a track to change either assignment or create a custom genre. Each edit is saved immediately.
4. **Export ZIP** includes the entire imported library using the selected layout and the current assignments. Folder names are made filesystem-safe (for example, Minimal / Deep Tech becomes Minimal - Deep Tech). Duplicate filenames within a folder receive numbered suffixes.

## Energy ratings and large folders

New imports show a 1–10 estimate of intensity. Drum-hit density, spectral changes, brightness, pulse, kick regularity and loudness contribute to the score. The main sections carry more weight than an isolated drop or fade. **Same Energy** matches the exact score. For older imports, choose **Score existing tracks** once to analyze their saved audio and preserve their assignments.

Search by title, artist or original filename. Filters apply before pagination. Library pages contain 25 tracks and match pages contain 10. Keep the tab open during large imports. The queue submits at most two files at once and reports completed tracks, duplicates and failures. Completed tracks are saved individually, so selecting the folder again skips files already analyzed.

## Review a collection and finish a gig

Choose **Recheck genres & set positions** to update tracks imported by an earlier version. Keep the tab open while the recheck runs. Current manual assignments and previously edited genres are preserved. Older versions did not record which set positions were edited manually, so review those placements after rechecking.

The Set Position tab opens on **All positions**. Pick a folder to inspect its assignments and reasons. Suggestions compare the intro, body and late sections. A sustained groove or a strong lift that holds can suggest Peak Time. A release that begins before the outro and continues into the ending can suggest Closing, even on a high-energy track. Exact source folder names such as `Warm-Up`, `Peak Time`, and `Closing` carry your own programming intent into the library. Recheck existing imports to recalculate audio suggestions.

The warm-up and peak distinction draws on Aurora Halal’s description of leaving room to build and Club Ready Music’s discussion of how energy varies by slot and genre. The numerical rules are DJMusic heuristics. [Resident Advisor interview](https://ra.co/features/4132) · [Club Ready Music guide](https://clubreadymusic.com/answers/what-bpm-for-warm-up-peak-and-closing)

**Find an opening track** opens the Opening folder and selects a suggested starting track, ranked by its intro and body intensity. If no track qualifies, the folder stays empty. Each rechecked track has a short explanation in its details. Hard Techno suggestions can come from metadata, aliases such as Schranz, or fast and sustained four-on-the-floor percussion with high intensity. These classifications are listening suggestions.

**Save ZIP and clear tracks** exports the current library. Browsers with a save picker clear the exported tracks after the ZIP has been written. Other browsers ask you to confirm the download finished. **Reset library** clears the imported songs and their saved assignments without exporting. Both actions remove DJMusic's own copies, including hidden duplicate imports. Your source files stay in their original folders.

## Match the BPM in rekordbox

After importing your music, choose **Import music → Import rekordbox BPM (.xml)** and select your exported rekordbox collection. DJMusic applies the XML average BPM to existing tracks that have a unique filename and file-size match. Ambiguous or unmatched tracks keep their current value. Repeat after adding music or editing your grid in rekordbox. The XML supplies the displayed track tempo, including decimals. Variable-tempo beat grids are outside the scope of this import.

Without an XML file, expand an older track and click **Recheck BPM** to apply the current analyzer. The track details identify whether the BPM came from audio analysis, an embedded tag or rekordbox.

## Analysis and storage

FFmpeg decodes mono excerpts from the intro, body and ending. The analyzer reads a valid embedded tempo tag first. For untagged audio it measures multiband drum onsets across several sections, compares repeated beat periods and refines the winning tempo to one decimal place. Pitch-class energy and major/minor key profiles estimate the key and Camelot code. Loudness, high-frequency content, transient activity and rhythmic regularity contribute to energy. Changes in intensity across the track influence opening, peak-time and closing suggestions.

Embedded genre tags, source folder and filename hints take precedence over broad tempo/rhythm genre estimates. Ambiguous tracks go to Other. Subgenres, emotional closers and half/double-time tempos need listening judgment. Tracks without a clear beat or tonal center may show unknown values. Audio preview format support depends on the browser.

The server copies original files into `library/` and saves classifications and edits in SQLite there. Set `DJMUSIC_DATA` before starting to choose another drive. Allow room for copied audio and temporary ZIP creation on the system temp drive. Identical file contents are counted once, including renamed copies and overlapping imports. The first startup after upgrading indexes existing files. Earlier duplicate records and files stay on disk, while the oldest copy represents the song in counts, matches and ZIPs. Different encodings and edits can have different contents. Stop the server with Ctrl+C.

## Tests

Run `python -m unittest discover -s tests` in the project environment.

## Folder board, playlist generation and cues

Genre folders and Set position now show simultaneous folder blocks, including empty destinations. Select an individual track or all filtered tracks in a folder, then drag a selected track onto another block to move the selection. The Move selected dialog is an alternative on touch devices. The global selection includes all filtered pages.

Generate playlist offers six illustrative energy templates (full journey, warm-up, peak, waves, closing and after-hours). The local generator minimizes energy distance and prefers smooth BPM changes and compatible Camelot keys; these are soft preferences and transitions needing review are marked. The curves are programming heuristics, informed by [Mixgraph's set planning guide](https://www.mixgraph.io/learn/dj-set-planning-guide) and [Mixed In Key](https://mixedinkey.com/workflows/plan-a-dj-set-with-harmonic-mixing/), not measurements of named live sets. The [ISMIR real-world DJ mixes study](https://mir-aidj.github.io/djmix-analysis/) is a possible future dataset for empirical validation, not currently ingested. Playlist export preserves order and does not clear the library.

Import your collection XML after importing audio to preserve matching hot cues, memory cues, loops and beat-grid metadata. Export offers Yes (include imported cue marks) or No (omit them from the generated XML; it does not erase cues already present in rekordbox or original audio tags). Every ZIP includes an ordered M3U8 and a portable XML template. Extract it, run Prepare Rekordbox.cmd on Windows (or python3 prepare_rekordbox.py), then select the generated rekordbox.xml in rekordbox Preferences and import the playlist. The helper resolves actual extracted audio paths; a raw ZIP cannot restore cues into rekordbox on its own. Missing or ambiguous cues cannot be recovered from audio alone. Use rekordbox Export mode for CDJ USB preparation.

The planner also accepts an ordered CSV with an `energy` column containing 1–10 values for a measured reference set. Imported curves are session-local. Built-in curves remain clearly labeled templates.
