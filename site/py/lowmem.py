"""Parts of librosa in blocks, for the 4 GB (and the 2 GB per array) of a 32-bit browser runtime. librosa keeps the
whole spectrogram of the song, several times over: 2.8 GB for the chroma of 9 minutes. The results are the same bits.
"""

import librosa
import librosa.core.constantq as constantq
import librosa.decompose
import librosa.effects
import librosa.util.utils
import numpy as np

BLOCK = 32 * 2 ** 20        # bytes of spectrogram at a time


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


def spectrogram(y, n_fft, hop_length, mode="constant", **options):
    """librosa.stft of mono audio, a block of frames at a time: yields (first frame, how many in all, block)."""
    y = np.pad(y, n_fft // 2, mode=mode)
    frames = 1 + (len(y) - n_fft) // hop_length
    step = max(1, BLOCK // (8 * (n_fft // 2 + 1)))
    for start in range(0, frames, step):
        stop = min(start + step, frames)
        yield start, frames, librosa.stft(y[start * hop_length:(stop - 1) * hop_length + n_fft], n_fft=n_fft,
                                          hop_length=hop_length, center=False, **options)


def cqt_response(y, n_fft, hop_length, fft_basis, mode, window="ones", phase=True, dtype=None):
    """The spectrogram times the filters of an octave."""
    out = None
    for start, frames, D in spectrogram(y, n_fft, hop_length, mode, window=window, dtype=dtype):
        D = fft_basis.dot(D if phase else np.abs(D))
        if out is None:
            out = np.empty((D.shape[0], frames), dtype=D.dtype)
        out[:, start:start + D.shape[1]] = D
    return out


def estimate_tuning(*, y, sr=22050, n_fft=2048, resolution=0.01, bins_per_octave=12):
    """librosa.estimate_tuning, keeping only the peaks of each block."""
    pitches, mags = [], []
    for _, _, D in spectrogram(y, n_fft, n_fft // 4):
        pitch, mag = librosa.piptrack(S=np.abs(D), sr=sr, n_fft=n_fft)
        peaks = pitch > 0
        pitches.append(pitch[peaks])
        mags.append(mag[peaks])
    pitch, mag = np.concatenate(pitches), np.concatenate(mags)
    if len(pitch):
        pitch = pitch[mag >= np.median(mag)]
    return librosa.pitch_tuning(pitch, resolution=resolution, bins_per_octave=bins_per_octave)


def harmonic(y, *, kernel_size=31):
    """librosa.effects.harmonic with its other defaults, for mono audio. The median filter in time only looks at
    kernel_size // 2 frames on each side."""
    D = librosa.stft(y)
    frames, side = D.shape[1], kernel_size // 2
    step = max(1, BLOCK // (8 * D.shape[0]))
    before = D[:, :0]                               # the frames before the block, already overwritten in D
    for start in range(0, frames, step):
        stop = min(start + step, frames)
        block = np.concatenate([before, D[:, start:stop + side]], axis=1)
        first = before.shape[1]
        before = D[:, max(0, stop - side):stop].copy()
        D[:, start:stop] = librosa.decompose.hpss(block, kernel_size=kernel_size)[0][:, first:first + stop - start]
    return librosa.istft(D, dtype=y.dtype, length=len(y))


def install() -> None:
    librosa.util.frame = librosa.util.utils.frame = frame
    setattr(constantq, "__cqt_response", cqt_response)
    constantq.estimate_tuning = estimate_tuning
    librosa.effects.harmonic = harmonic
