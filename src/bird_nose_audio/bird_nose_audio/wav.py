"""
Write and read multichannel 16-bit PCM WAV files.

Uses Python's wave module, so no extra dependency. A file is written under a
temporary name and renamed into place only when complete: a failure part-way
leaves no WAV at all, never a short one.
"""
import os
import wave

import numpy as np


def write_wav(path, frames, sample_rate):
    """
    Write frames (shape (n, channels), int16) to path as a 16-bit PCM WAV file.

    Creates the folder if needed. Raises OSError if the file cannot be written.
    """
    frames = np.asarray(frames)
    if frames.dtype != np.int16 or frames.ndim != 2:
        raise ValueError('frames must be a 2-D int16 array (frames, channels)')
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    partial = f'{path}.part'
    try:
        with wave.open(partial, 'wb') as f:
            f.setnchannels(frames.shape[1])
            f.setsampwidth(2)
            f.setframerate(int(sample_rate))
            f.writeframes(np.ascontiguousarray(frames).astype('<i2').tobytes())
        os.replace(partial, path)
    except BaseException:
        if os.path.exists(partial):
            os.remove(partial)
        raise


def read_wav(path):
    """Return (sample_rate, frames) from a 16-bit PCM WAV file; frames has shape (n, channels)."""
    with wave.open(path, 'rb') as f:
        if f.getsampwidth() != 2:
            raise ValueError(f'{path}: not 16-bit PCM')
        rate, channels = f.getframerate(), f.getnchannels()
        data = np.frombuffer(f.readframes(f.getnframes()), dtype='<i2')
    return rate, data.reshape(-1, channels).astype(np.int16)
