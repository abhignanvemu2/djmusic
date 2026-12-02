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
2. Combine BPM, key and energy filters. Expand any track to audition it and find matches across the entire library. Matching starts with equal energy. Enable additional conditions together. Camelot matching accepts the same code, either wheel neighbor with the same letter, and the other letter at the same number.
3. Browse **Genre folders** or **Set position**. Expand a track to change either assignment or create a custom genre. Each edit is saved immediately.
4. **Export ZIP** includes the entire imported library using the selected layout and the current assignments. Folder names are made filesystem-safe (for example, Minimal / Deep Tech becomes Minimal - Deep Tech). Duplicate filenames within a folder receive numbered suffixes.

## Analysis and storage

FFmpeg decodes mono excerpts from the intro, body and ending. Spectral onset autocorrelation estimates tempo. Pitch-class energy and major/minor key profiles estimate the key and Camelot code. Loudness, high-frequency content, transient activity and rhythmic regularity contribute to energy. Changes in intensity across the track influence opening, peak-time and closing suggestions.

Embedded genre tags, source folder and filename hints take precedence over broad tempo/rhythm genre estimates. Ambiguous tracks go to Other. Subgenres, emotional closers and half/double-time tempos need listening judgment. Tracks without a clear beat or tonal center may show unknown values. Audio preview format support depends on the browser.

The server copies original files into `library/` and saves classifications and edits in SQLite there. Set `DJMUSIC_DATA` before starting to choose another drive. Allow room for copied audio and temporary ZIP creation on the system temp drive. Importing a file again adds a separate track. Stop the server with Ctrl+C.

## Tests

Run `python -m unittest discover -s tests` in the project environment.
