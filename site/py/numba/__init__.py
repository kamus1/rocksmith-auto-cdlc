"""Stand-in for numba, which does not exist in the browser: what librosa needs to import, without compiling.

The functions cdlc uses that depend on numba's array semantics have a numpy version in NUMPY. The rest of
librosa's vectorized functions raise an error if they are called."""

import numpy as np

uint32 = np.uint32


def _inner(x, values, dtype, out):
    """values for x[..., 1:-1], and zeros at both ends, as numba's stencils do."""
    y = np.zeros(x.shape, dtype) if out is None else out
    y[...] = 0
    if x.shape[-1] > 2:
        y[..., 1:-1] = values(x[..., 1:-1], x[..., :-2], x[..., 2:])
    return y


def _parabola(x, before, after):
    a, b = after + before - 2 * x, (after - before) / 2
    shifted = np.abs(b) >= np.abs(a)
    return np.where(shifted, 0, -b / np.where(shifted, 1, a))


def _cabs2(x, out=None):
    y = x.real ** 2 + x.imag ** 2
    if out is None:
        return y
    out[...] = y
    return out


def _phasor_angles(x, out=None):
    x = np.asarray(x)
    y = np.empty(x.shape, np.result_type(x.dtype, np.complex64)) if out is None else out
    y.real, y.imag = np.cos(x), np.sin(x)
    return y if y.ndim else y[()]


NUMPY = {
    "_localmax": lambda x, out=None: _inner(x, lambda v, a, b: (v > a) & (v >= b), bool, out),
    "_localmin": lambda x, out=None: _inner(x, lambda v, a, b: (v < a) & (v <= b), bool, out),
    "_pi_wrapper": lambda x, out=None: _inner(x, _parabola, x.dtype, out),
    "_cabs2": _cabs2,
    "_phasor_angles": _phasor_angles,
}


def _vectorized(function):
    def missing(*args, **kwargs):
        raise NotImplementedError(f"librosa's {function.__name__} needs numba, which does not exist in the browser")
    return NUMPY.get(function.__name__, missing)


def _decorator(wrap):
    """A decorator used with or without arguments."""
    def decorate(*args, **kwargs):
        return wrap(args[0]) if len(args) == 1 and callable(args[0]) and not kwargs else wrap
    return decorate


jit = njit = stencil = _decorator(lambda function: function)
vectorize = guvectorize = _decorator(_vectorized)
