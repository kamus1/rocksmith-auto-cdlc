<div align="center">

# rocksmith-auto-cdlc

**Turns a song's audio and a Guitar Pro tab into a Rocksmith 2014 CDLC (`.psarc`), synced automatically.**

![Developed with an AI assistant](https://img.shields.io/badge/developed%20with-AI%20assistant-8A2BE2)
![Windows and Linux](https://img.shields.io/badge/Windows%20%C2%B7%20Linux-0078D6)
[![License: MIT](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

<img src="docs/img/demo.gif" alt="Choosing a tab and an audio file, checking the tracks, generating the song and seeing it in My songs" width="900">

*From two files to a song in the game in about a minute and a half. The wait is sped up here.*

</div>

## What it does

- **Syncs the tab to the recording**, bar by bar, following its tempo changes.
- **Makes Lead, Rhythm and Bass**, with dynamic difficulty. It picks the tracks and you can change them.
- **Can add a Combo**: the lead guitar, with another one while the lead rests.
- **Picks the tones** from the CDLC you already have installed, and follows the sound changes in the tab.
- **Fills in the album, year and cover** if they are missing.
- **Copies the song to the game**, with a report of the bars worth checking.
- **Works in two ways**: installed on your computer, or [in the browser](#in-the-browser).
- **Does not need Wwise.** The `.wem` audio is made by [wem-encoder](https://github.com/kamus1/wem-encoder), which other projects can use too.

## What you need

| | |
|---|---|
| **The song** | Its audio (mp3, wav, flac, ogg, m4a) and a Guitar Pro tab (`.gp`, `.gpx`, `.gp3`–`.gp5`) of that same version |
| **The game** | Rocksmith 2014 Remastered with CDLC enabled |
| **Python 3.12** | `winget install Python.Python.3.12` |
| **.NET 10 SDK** | `winget install Microsoft.DotNet.SDK.10` |
| **ffmpeg** | `winget install Gyan.FFmpeg` |

The `winget` commands are for Windows. On Linux, install them with your package manager.

## Install

**Windows**

```
git clone https://github.com/kamus1/rocksmith-auto-cdlc
cd rocksmith-auto-cdlc
.\setup
```

`setup` lists anything still missing. Run `.\cdlc check` to check again. The first song downloads the audio encoder (`encode.exe`) from the wem-encoder release and checks its sha256.

**Linux**

It also needs a C compiler and `make`, to build the audio encoder the first time.

```
git clone --recurse-submodules https://github.com/kamus1/rocksmith-auto-cdlc
cd rocksmith-auto-cdlc
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
dotnet build src/RsBuild -c Release
.venv/bin/python -m cdlc check
```

On Linux, type `.venv/bin/python -m cdlc` where this page says `.\cdlc`.

Settings, in the web app, shows whether everything is ready:

<div align="center">
<img src="docs/img/env.png" alt="The Environment list in Settings, with every tool found" width="700">
</div>

## Use

```
.\cdlc web
```

It opens at http://127.0.0.1:8000 and runs only on your computer.

**1. Choose the tab and the audio.** The tracks for Lead, Rhythm and Bass are picked for you. Change them if you want.

<div align="center">
<img src="docs/img/tracks.png" alt="The tracks of a Master of Puppets tab, with the ones chosen for Lead, Rhythm and Bass" width="850">
</div>

**2. Press Generate.** The sync takes most of the time. On my PC, a 4-minute song took a minute and a half and an 8-minute one took under four minutes.

**3. Read the report.** It says which tracks and tones were used and which bars may be off.

<div align="center">
<img src="docs/img/report.png" alt="The report of Master of Puppets, with its tone changes and the bars that may be off" width="700">
</div>

**4. Play it.** Go back to the game's title screen to load the new song.

The **My songs** tab keeps everything you have generated, so you can open its report or copy it to the game again.

<div align="center">
<img src="docs/img/my-songs.webp" alt="Four generated songs in the My songs tab" width="600">
</div>

### Command line

```
.\cdlc build --audio song.mp3 --tab song.gp
.\cdlc build --audio song.mp3 --tab song.gp --combo     # with a Combo arrangement (below)
.\cdlc inspect --tab song.gp     # list the tab's tracks
.\cdlc tones                     # build a tone library from your installed CDLC
```

### Combo arrangement

For playing alone without stopping when the lead guitar does. Turn on **Add a Combo arrangement** in the web app, or use `--combo`. The song then has one more arrangement, next to Lead, Rhythm and Bass. The game does not call it Combo: look for the alternate lead in the song's other arrangements.

| In the song | What the Combo has you play |
|---|---|
| The lead guitar plays | The lead, even if the rhythm guitar plays too |
| The lead rests for 1.5 s or more | The other guitar, until just before the lead comes back |
| The lead rests for less, or the other guitar has only a few notes there | Nothing: it is not worth changing parts |

- The two parts never overlap, and each one keeps its own tone.
- There is time to move the hand: the farther apart the two parts are on the neck, the more.
- If the two guitars are tuned differently, the notes move on the neck to sound the same. The report says so.
- The second guitar is the one with most to play in those rests, or the Rhythm one if it is close. You can pick another in the web app, or with `--combo N`.
- If the riff matters more to you than the lead lines, choose the rhythm track as Lead and the lead one as Rhythm.

The idea comes from [kein194's fork](https://github.com/kein194/rsac-lamecombine).

### Special tabs

**Guitar Pro 8 tabs with an audio track and sync points:**
- With `--audio` left out, the tab's own audio is used.
- With `--audio`, the sync points are used when that audio is the same recording as the tab's. Otherwise the tab is aligned as usual.
- `--timing sync-points` or `--timing align` forces one or the other.

**Tabs written for another tuning than the recording** (E standard for a song recorded a semitone down, a missing capo):
- The build finds the difference, syncs the tab anyway and moves the tuning of the arrangements to match, with the same frets. The report says by how much.
- It also finds a single track written in another key than the rest of the tab (a bass half a step down under a guitar in standard tuning) and moves only that arrangement.
- `--keep-tuning` keeps the tab's tuning.

The game folder defaults to Steam's `Rocksmith2014/dlc`. Change it in the web app's Settings.

## In the browser

**[Open it: rocksmith-auto-cdlc.kamus.workers.dev](https://rocksmith-auto-cdlc.kamus.workers.dev)**

It is a second way to use the tool: the same one as a web page, with nothing to install. The browser does all the work, so your files never leave your computer: only the artist and title go to iTunes, if you let it look up the album and cover. It makes the same song as the local version.

| | |
|---|---|
| **Browser** | A recent Chrome, Edge or Firefox. Safari has not been tried |
| **Computer** | 1 to 2.5 GB of free memory while a song is made. A 4-minute song took a little over two minutes on my PC |
| **First visit** | It downloads about 45 MB |

**What changes from the local version:**
- **Copying to the game:** Chrome and Edge can do it once you choose the `dlc` folder in Settings. Firefox does not let a page write in a folder, and Chrome and Edge refuse `Program Files`, where Steam usually is on Windows. In those cases, download the song and move it to the `dlc` folder yourself.
- **Your songs** are kept in the browser. Download the ones you want to keep: clearing the site's data deletes them.
- **Tones:** choose the `dlc` folder when it asks. The browser may call it "upload", but nothing is sent.
- **No command line**, so no `--timing`, `--keep-tuning` or tone file of your own.

**To build the page** you need Linux with the .NET 10 SDK, [Emscripten](https://emscripten.org), Python 3, curl, git and patch:

```
git submodule update --init
sh site/build.sh
python3 -m http.server 8123 --bind 127.0.0.1 -d build/site
```

It opens at http://localhost:8123. `build/site` is only files, so any static hosting can serve it. [A workflow](.github/workflows/site.yml) publishes `main` on Cloudflare.

## Tones

Run `.\cdlc tones` once, or use Settings → Tone library in the web app. It copies the guitar tones from the CDLC you have installed.

Each song then gets tones from the same song if you have it, otherwise from the same artist, otherwise the closest sound. Sound changes marked in the tab ("Clean", "Dist."…) become tone changes in the game.

Without this library a default tone is used. To pick one yourself: `--tone distortion` (or `clean`, `crunch`, `highgain`, `acoustic`…) or `--tone file.json`.

## Limitations

- The tab must match the recording (same sections and repeats).
- Alignment can fail where the tab has almost no notes. The report lists the stretches the audio does not pin down ("Doubtful bars"); it does not catch every misaligned bar.
- Guitar and bass (no vocals). No tuning changes within a track.
- A 5- or 6-string bass is played on 4 strings: notes on the extra strings move to the nearest kept one when the fret allows it.

## How it works

```mermaid
flowchart LR
    T[Guitar Pro tab] --> S[Sync<br/>bar by bar]
    A[Song audio] --> S
    S --> R[Lead, Rhythm, Bass]
    C[Your installed CDLC] -. tones .-> R
    R --> P[.psarc]
    A --> W[wem-encoder] --> P
    P --> G[Rocksmith 2014]
```

The sync compares the notes and drums of the tab with the recording. Details and measurements: [docs/ALIGNMENT.md](docs/ALIGNMENT.md).

## Notes

- Use audio you own.
- Not affiliated with Ubisoft.
- Background research: [docs/RESEARCH.md](docs/RESEARCH.md). Similar projects and how they differ: [docs/RESEARCH.md § 4](docs/RESEARCH.md#4-related-projects).

## Credits

- [Rocksmith2014.NET](https://github.com/iminashi/Rocksmith2014.NET) (MIT): packaging and dynamic difficulty. The default cover image comes from its tests.
- [alphaTab](https://github.com/CoderLine/alphaTab): Guitar Pro reading.
- [librosa](https://github.com/librosa/librosa): audio analysis.
- [Pyodide](https://github.com/pyodide/pyodide): Python in the browser. The page links to the licenses of everything it includes.

## License

[MIT](LICENSE)
