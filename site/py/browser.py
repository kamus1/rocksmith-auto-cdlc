"""cdlc/ in the browser (Pyodide). pipeline.py and align.py run as they are: this module only replaces what they
ask of other programs (ffmpeg, RsBuild, the .wem encoder) and of the network with functions of the page (worker.mjs).

Those functions are asynchronous; run_sync waits for them without blocking the page (it needs JSPI).
"""

import hashlib
import io
import sys
import urllib.request
import wave
from pathlib import Path

import numpy as np
from pyodide.ffi import JsException, run_sync, to_js

import librosa
import librosa.feature
import librosa.util.utils
from cdlc import audio, pipeline
from cdlc.pipeline import PipelineError

sys.path.insert(0, str(pipeline.WEM_DIR))
import wem  # noqa: E402

host = None                 # the functions of worker.mjs
COVER_SIZES = (64, 128, 256)


def frame(x, *, frame_length, hop_length, axis=-1, writeable=False, subok=False):
    """librosa.util.frame without its intermediate view of every frame: numpy rejects views over 2 GB in 32 bits."""
    x = np.array(x, copy=False, subok=subok)
    if x.shape[axis] < frame_length:
        raise librosa.ParameterError(f"Input is too short (n={x.shape[axis]:d}) for frame_length={frame_length:d}")
    if hop_length < 1:
        raise librosa.ParameterError(f"Invalid hop_length: {hop_length:d}")
    shape, strides = list(x.shape), list(x.strides)
    shape[axis] = 1 + (x.shape[axis] - frame_length) // hop_length
    strides[axis] *= hop_length
    view = np.lib.stride_tricks.as_strided(x, shape=(*shape, frame_length), strides=(*strides, x.strides[axis]),
                                           subok=subok, writeable=writeable)
    return np.moveaxis(view, -1, axis - 1 if axis < 0 else axis + 1)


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


def rsbuild(*args: str, env: dict | None = None) -> str:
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
    cover = Path(opts["--cover"])
    run_sync(host.coverPixels(str(cover), to_js(list(COVER_SIZES))))
    for size in COVER_SIZES:
        pixels = cover.with_name(f"{cover.stem}{size}.rgba")
        run_rsbuild("cover-dds", str(pixels), str(size), str(pixels.with_suffix(".dds")))
        pixels.unlink()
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
    librosa.util.frame = librosa.util.utils.frame = frame
    librosa.feature.chroma_cqt = cached(librosa.feature.chroma_cqt)
    audio.to_wav = to_wav
    pipeline.rsbuild = rsbuild
    pipeline.builtin_encoder = lambda: "in the browser"
    pipeline.ensure_wem_encoder = lambda on_log=print: None
    urllib.request.urlopen = urlopen


def build(tab: str, audio_file: str | None, options: dict, emit) -> dict:
    """Makes the song. emit(type, ...) receives the progress. Returns the package's path and what to show about it."""
    opts = pipeline.BuildOptions(audio=Path(audio_file) if audio_file else None, tab=Path(tab), deploy=False, **options)
    try:
        r = pipeline.build_song(opts, on_step=lambda n, title: emit("step", title, n), on_log=lambda line: emit("log", line))
    except PipelineError as e:
        return {"error": str(e), "detail": e.detail}
    return {"psarc": str(r.psarc), "report": str(r.report), "tracks": r.tracks, "tone": r.tone, "warnings": r.warnings,
            "meta": {k: v for k, v in r.meta.items() if k != "cover"}}
