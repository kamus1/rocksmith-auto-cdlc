"""cdlc/ in the browser (Pyodide). pipeline.py and align.py run as they are: this module only replaces what they
ask of other programs (ffmpeg, RsBuild, the .wem encoder) and of the network with functions of the page (worker.mjs).

Those functions are asynchronous; run_sync waits for them without blocking the page (it needs JSPI).
"""

import hashlib
import io
import json
import shutil
import sys
import traceback
import urllib.request
import wave
from pathlib import Path

import numpy as np
from js import Object
from pyodide.ffi import JsException, run_sync, to_js

import librosa.feature
import lowmem
from cdlc import audio, pipeline
from cdlc.pipeline import PipelineError

sys.path.insert(0, str(pipeline.WEM_DIR))
import wem  # noqa: E402

host = None                 # the functions of worker.mjs
COVER_SIZES = (64, 128, 256)
DLC = pipeline.ROOT / "dlc"     # the names (or the files) of the game's folder


def cached(function):
    """Remembers the results for each audio and options: align.py asks for the same chroma several times."""
    results = {}

    def wrapper(*, y, **options):
        y = np.ascontiguousarray(y)
        key = (hashlib.md5(y).digest(), y.dtype.str, y.shape, *sorted(options.items()))
        if key not in results:
            results[key] = function(y=y, **options)
        return results[key].copy()
    return wrapper


def to_wav(src: Path, dst: Path, pad_seconds: float = 0.0) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        run_sync(host.decode(str(src), str(dst), pad_seconds))
    except JsException as e:
        raise PipelineError("The browser could not read the audio (damaged file or unsupported format?)", str(e)) from e
    return dst


def run_rsbuild(*args: str) -> str:
    result = run_sync(host.rsbuild(to_js(list(args))))
    if result.code != 0:
        raise PipelineError(f"RsBuild {args[0]} failed (exit code {result.code})", result.out + result.err)
    return result.out


def to_wem(wav: Path) -> None:
    ogg = wav.with_suffix(".ogg")
    run_sync(host.encode(str(wav), str(ogg)))
    wav.with_suffix(".wem").write_bytes(wem.ogg_to_wem(ogg.read_bytes()))
    ogg.unlink()


def make_textures(cover: Path) -> None:
    """The .dds files that RsBuild looks for next to the cover."""
    run_sync(host.coverPixels(str(cover), to_js(list(COVER_SIZES))))
    for size in COVER_SIZES:
        pixels = cover.with_name(f"{cover.stem}{size}.rgba")
        run_rsbuild("cover-dds", str(pixels), str(size), str(pixels.with_suffix(".dds")))
        pixels.unlink()


def rsbuild(*args: str, env: dict | None = None) -> str:
    if args[0] == "pack":
        project = Path(args[1])
        make_textures(project.parent / json.loads(project.read_text(encoding="utf-8-sig"))["AlbumArtFile"])
    if args[0] != "build":
        return run_rsbuild(*args)
    # The browser starts no processes: the .wem files and the cover's textures are made before the package
    opts = dict(zip(args[1::2], args[2::2]))
    tones = pipeline.ROOT / "assets" / "tones"
    opts.setdefault("--tone", str(pipeline.DEFAULT_TONE))
    opts.setdefault("--tone-bass", str(tones / "bass_default.json"))
    opts.setdefault("--cover", str(pipeline.ROOT / "assets" / "cover_default.png"))
    wav = Path(opts["--wav"])
    with wave.open(str(wav)) as w:
        length_ms = w.getnframes() * 1000 // w.getframerate()
    opts.setdefault("--preview-ms", str(min(60000, length_ms // 3)))        # RsBuild's default
    preview = wav.with_name(wav.stem + "_preview.wav")
    run_rsbuild("preview", str(wav), str(preview), opts["--preview-ms"])
    to_wem(wav)
    to_wem(preview)
    make_textures(Path(opts["--cover"]))
    opts["--wem-cmd"] = "ready"
    return run_rsbuild("build", *(x for option in opts.items() for x in option))


def urlopen(url: str, timeout: float = 30):
    try:
        return io.BytesIO(run_sync(host.download(url, timeout)).to_bytes())
    except JsException as e:
        raise OSError(str(e)) from e


def install(functions) -> None:
    global host
    host = functions
    lowmem.install()
    librosa.feature.chroma_cqt = cached(librosa.feature.chroma_cqt)
    audio.to_wav = to_wav
    pipeline.rsbuild = rsbuild
    pipeline.builtin_encoder = lambda: "in the browser"
    pipeline.ensure_wem_encoder = lambda on_log=print: None
    urllib.request.urlopen = urlopen
    pipeline.save_config(dlc_dir=str(DLC))


# ---------------------------------------------------------------- what the page asks for (worker.mjs)

def inspect(tab: str) -> dict:
    """The tab's tracks and the automatic choice, as /api/inspect in cdlc/web/app.py."""
    try:
        info = pipeline.inspect_tab(Path(tab))
        lead, rhythm, description = pipeline.choose_tracks(info)
        bass, bass_name = pipeline.choose_bass(info, {lead} | ({rhythm} if rhythm is not None else set()))
    except PipelineError as e:
        raise PipelineError(f"Could not read the tab (is it a Guitar Pro file?): {e}", e.detail) from e
    if bass is not None:
        description += f", Bass = {bass_name}"
    return {"info": info, "auto": {"lead": lead, "rhythm": rhythm, "bass": bass, "description": description}}


def song_files(folder: Path, psarc: Path) -> list[str]:
    """What the page keeps of a song: the package, its report and what packing it again needs."""
    keep = [folder / "cover.jpg", folder / "song.wem", folder / "song_preview.wem", psarc,
            *(f for f in (folder / "pkg").iterdir() if f.suffix != ".psarc")]
    return [str(f.relative_to(folder)) for f in keep if f.is_file()]


def build(tab: str, audio_file: str | None, cover: str | None, options: dict, emit) -> dict:
    opts = pipeline.BuildOptions(audio=Path(audio_file) if audio_file else None, tab=Path(tab), cover=cover,
                                 deploy=False, **options)
    # Step 5 is the page's: keeping the song and copying it to the game
    r = pipeline.build_song(opts, on_step=lambda n, title: n < pipeline.STEPS and emit("step", title, n),
                            on_log=lambda line: emit("log", line))
    return {"name": r.out_dir.name, "folder": str(r.out_dir), "psarc": str(r.psarc.relative_to(r.out_dir)),
            "files": song_files(r.out_dir, r.psarc), "tracks": r.tracks, "tone": r.tone, "warnings": r.warnings,
            "meta": {k: v for k, v in r.meta.items() if k != "cover"}}


def refresh_cover(folder: str) -> dict:
    r = pipeline.refresh_cover(Path(folder))
    return {"album": r["album"], "year": r["year"], "psarc": str(r["psarc"].relative_to(folder)),
            "files": song_files(Path(folder), r["psarc"])}


def tones() -> dict:
    """The tone library of the packages in dlc/, as a .zip, and how many there are of each category."""
    log = pipeline.build_tones()
    index = json.loads((pipeline.TONES_DIR / "index.json").read_text(encoding="utf-8"))
    archive = shutil.make_archive(str(pipeline.ROOT / "tones"), "zip", pipeline.TONES_DIR)
    return {"zip": Path(archive).name, "log": log, "total": len(index),
            "categories": {c: sum(e["Descriptors"] in wanted for e in index) for c, wanted in pipeline.TONE_CATEGORIES.items()}}


def run(name: str, args: list) -> dict:
    """Calls one of the functions above. The errors come back as {error, detail}."""
    try:
        return to_js(globals()[name](*args), dict_converter=Object.fromEntries)
    except PipelineError as e:
        failed = {"error": str(e), "detail": e.detail}
    except Exception as e:  # noqa: BLE001 — every failure must reach the page
        failed = {"error": f"Unexpected error: {e!r}", "detail": traceback.format_exc()}
    return to_js(failed, dict_converter=Object.fromEntries)
