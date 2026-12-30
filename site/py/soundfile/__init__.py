"""Stand-in for soundfile: reads the 16-bit WAVs that the page makes (audio.mjs), the only ones there are here.

The real one carries libsndfile, LAME and mpg123 inside, only to do this."""

import wave
from os import SEEK_CUR, SEEK_END, SEEK_SET

import numpy as np


class SoundFile:
    def __init__(self, file):
        self._wav = wave.open(str(file), "rb")
        self.samplerate, self.channels, self.frames = self._wav.getframerate(), self._wav.getnchannels(), self._wav.getnframes()
        if self._wav.getsampwidth() != 2:
            raise ValueError(f"{file} is not a 16-bit WAV")

    def __enter__(self):
        return self

    def __exit__(self, *error):
        self._wav.close()

    def seek(self, frames, whence=SEEK_SET):
        self._wav.setpos(frames + {SEEK_SET: 0, SEEK_CUR: self._wav.tell(), SEEK_END: self.frames}[whence])
        return self._wav.tell()

    def read(self, frames=-1, dtype="float64", always_2d=False):
        left = self.frames - self._wav.tell()
        data = np.frombuffer(self._wav.readframes(left if frames < 0 else min(frames, left)), "<i2")
        data = data.astype(dtype) / np.dtype(dtype).type(32768)
        return data if self.channels == 1 and not always_2d else data.reshape(-1, self.channels)


def info(file):
    with SoundFile(file) as opened:
        return opened
