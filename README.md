<div align="center">

# rocksmith-auto-cdlc

**Makes Rocksmith 2014 songs from an audio file and a Guitar Pro tab.**

### [Open it in your browser](https://rocksmith-auto-cdlc.kamus.workers.dev)

![Developed with an AI assistant](https://img.shields.io/badge/developed%20with-AI%20assistant-8A2BE2)
![Windows and Linux](https://img.shields.io/badge/Windows%20%C2%B7%20Linux-0078D6)
[![License: MIT](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

<img src="docs/img/demo.gif" alt="Choosing a tab and an audio file, checking the tracks, generating the song and seeing it in My songs" width="900">

*It picks the tracks for Lead, Rhythm and Bass. You can change them:*

<img src="docs/img/tracks.png" alt="The tracks of a Master of Puppets tab, with the ones chosen for Lead, Rhythm and Bass" width="900">

</div>

## What it does

- Syncs the tab with the recording.
- Makes Lead, Rhythm and Bass, with dynamic difficulty.
- Picks the tones from the CDLC you already have.
- Adds the album, year and cover.

You need Rocksmith 2014 Remastered with CDLC enabled, the song's audio, and a Guitar Pro tab of that same version.

## In the browser

Nothing to install. Use a recent Chrome, Edge or Firefox.

1. Open **[rocksmith-auto-cdlc.kamus.workers.dev](https://rocksmith-auto-cdlc.kamus.workers.dev)**
2. Choose the tab and the audio, and press **Generate**. It takes a few minutes.
3. Download the song and move it to the game's `dlc` folder.

Your files never leave your computer.

## On your computer

It is faster and copies the song to the game for you. Install Python 3.12, the .NET 10 SDK and ffmpeg first.

**Windows**

```
winget install Python.Python.3.12
winget install Microsoft.DotNet.SDK.10
winget install Gyan.FFmpeg
```

Then, in a new terminal:

```
git clone https://github.com/kamus1/rocksmith-auto-cdlc
cd rocksmith-auto-cdlc
.\setup
.\cdlc web
```

**Linux** (also needs a C compiler and `make`)

```
git clone --recurse-submodules https://github.com/kamus1/rocksmith-auto-cdlc
cd rocksmith-auto-cdlc
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
dotnet build src/RsBuild -c Release
.venv/bin/python -m cdlc web
```

Then open http://127.0.0.1:8000.

## Good to know

- The tab must match the recording: same sections and repeats.
- After each song, a report lists the bars that may be off.
- There are no vocals.
- If the game is open, go back to the title screen to load the new song.
- Use audio you own. Not affiliated with Ubisoft.

## More

- [Details](docs/DETAILS.md): command line, Combo arrangement, tones, special tabs and limitations
- [How the sync works](docs/ALIGNMENT.md)
- [Research and similar projects](docs/RESEARCH.md)

## Credits

[Rocksmith2014.NET](https://github.com/iminashi/Rocksmith2014.NET), [alphaTab](https://github.com/CoderLine/alphaTab), [librosa](https://github.com/librosa/librosa), [Pyodide](https://github.com/pyodide/pyodide) and [wem-encoder](https://github.com/kamus1/wem-encoder). The default cover image comes from Rocksmith2014.NET's tests.

[MIT license](LICENSE)
