# TB-Stream

A small local app that lists your TorBox library and plays it in [mpv](https://mpv.io).
It runs only on your computer. No packages to install beyond Python and mpv.

## Setup

1. Install **Python 3.9 or newer** and **mpv**.

   | System | Command |
   |---|---|
   | Windows | `winget install Python.Python.3.13`, then install mpv from <https://mpv.io/installation/> |
   | macOS | `brew install python mpv` |
   | Linux | `sudo apt install python3 mpv` (or your package manager) |

2. Start it:
   - Windows: double-click `start.bat`
   - macOS: double-click `start.command`
   - Linux: `./start.sh`

3. Your browser opens at <http://127.0.0.1:8765>. Paste your TorBox API key
   (torbox.app, Settings). It is checked, then saved on your computer.

Keep the terminal window open while you watch. Press Ctrl+C to stop.

## What it does

- Lists torrents, Usenet and web downloads that are ready to play
- Search, filter by source, sort by date, name or size
- Plays in mpv; a season pack becomes a playlist, so the next episode follows on
- Remembers your position, shows "Continue watching", marks files watched at 90%
- Loads matching subtitle files that came with the download

It does not add or delete anything in your TorBox account.

## mpv not found?

Put `mpv.exe` next to `tbstream.py`, or set the path in `config.json`
(in the `.tbstream` folder in your home directory):

```json
{
  "api_key": "your key",
  "mpv_path": "C:\\Tools\\mpv\\mpv.exe",
  "mpv_args": ["--fullscreen", "--alang=en", "--slang=en"]
}
```

`mpv_args` is optional. Your normal `mpv.conf` still applies.

## Where things are stored

Everything is in `~/.tbstream` (`%USERPROFILE%\.tbstream` on Windows): your key in
`config.json` (plain text), and watch progress in `progress/`. Delete the folder to reset.
Progress stays on this computer and is not synced with TorBox.

## Privacy and safety

- The server listens on `127.0.0.1` only, so other devices cannot reach it.
- Your API key is sent only to TorBox. It is never sent to the browser or put on mpv's command line.
- Download links are requested when a file opens, so they do not go stale in a playlist.

## Troubleshooting

- **A video stops or will not seek after hours paused:** TorBox links expire. Close mpv and
  press Resume.
- **Nothing is listed:** only finished downloads with video files appear. Press Refresh.
- **Port in use:** `python tbstream.py --port 8766`

## Tests

`python -m unittest -v` uses a fake TorBox. The playback test also needs mpv and ffmpeg.
