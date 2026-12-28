# TB-Stream

A small app that lists your TorBox library and plays it in [mpv](https://mpv.io).
It comes as an Android APK, and as a desktop version that runs in your browser.

## What it looks like

A poster grid with Home, Movies and Series. Downloads of the same show are merged into one card
with season tabs and episode thumbnails.

Posters and descriptions come from Cinemeta, the free metadata service Stremio uses. No key is
needed, but **it receives the title names** from your library. A card is only given artwork when
the title matches exactly; otherwise it shows the name on a plain colour.

## Android

Needs Android 7 or newer and the **mpv-android** app (`is.xyz.mpv`, on Google Play or F-Droid).

1. Install mpv-android.
2. Copy `TB-Stream.apk` to your device and open it. Allow "install unknown apps" when asked.
3. Open TB-Stream and paste your TorBox API key.

Leaving mpv part way saves your place. Letting a video finish marks it watched and starts the
next one if it is in the same download. To stop, leave mpv with the Back button.

The key is kept in the app's private storage and is not backed up. Download links are handed to
mpv-android.

mpv-android reports a broken stream the same way as reaching the end. So on a video's first play,
it is marked watched only after five minutes, and a stream that breaks after that may be marked
watched by mistake.

### Build the APK yourself

```sh
sudo apt install default-jdk zip android-sdk-platform-23 aapt apksigner zipalign dalvik-exchange
KEYSTORE=/path/to/tbstream.keystore KEYSTORE_PASS=... VERSION_CODE=3 android/build.sh
```

Use the same keystore every time, or Android will refuse to update the app. Keep it out of git.
Logic tests: `node --test android/test.js test_catalog.js`

## Desktop setup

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
- Movies and series as poster cards, with search and season tabs
- Plays in mpv; the next episode follows on when it is in the same download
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
