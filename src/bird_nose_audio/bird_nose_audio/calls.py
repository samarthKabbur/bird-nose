"""
Bird calls for the simulated array: synthetic shapes and recorded clips.

Every call is returned as a mono waveform at the array's sample rate,
scaled so its RMS over the call is 1. The scenario's level_db then sets how
loud it is at 1 m, so a call's shape and its loudness stay independent.

Synthetic kinds are generated in code and are fully deterministic, so no
audio has to be downloaded or committed. They are stand-ins for direction
finding, not for species identification: BirdNET needs real recordings
(clips), from step 4.3.
"""
import os
import wave

import numpy as np


def _unit_rms(signal):
    rms = float(np.sqrt(np.mean(np.square(signal))))
    if rms == 0.0:
        raise ValueError('call is silent')
    return signal / rms


def _tukey(n, alpha):
    """Return a Tukey window: flat in the middle, with cosine fades of alpha / 2 at each end."""
    window = np.ones(n)
    fade = int(alpha * (n - 1) / 2)
    if fade > 0:
        ramp = 0.5 * (1 - np.cos(np.pi * np.arange(fade) / fade))
        window[:fade] = ramp
        window[-fade:] = ramp[::-1]
    return window


def _sweep(t, f_start, f_end, duration_s):
    """Return a linear frequency sweep evaluated at times t (seconds from its start)."""
    rate = (f_end - f_start) / duration_s
    return np.sin(2 * np.pi * (f_start * t + 0.5 * rate * t * t))


def chirp(sample_rate):
    """Return a 0.5 s upward sweep from 2 kHz to 6 kHz with 50 ms fades."""
    duration_s = 0.5
    t = np.arange(int(round(duration_s * sample_rate))) / sample_rate
    return _unit_rms(_sweep(t, 2000.0, 6000.0, duration_s) * _tukey(len(t), 0.2))


def trill(sample_rate):
    """Return a 0.96 s trill: ten 60 ms notes sweeping down from 5 to 3 kHz, 40 ms apart."""
    note_s, gap_s, notes = 0.06, 0.04, 10
    t = np.arange(int(round(note_s * sample_rate))) / sample_rate
    note = _sweep(t, 5000.0, 3000.0, note_s) * np.hanning(len(t))
    gap = np.zeros(int(round(gap_s * sample_rate)))
    return _unit_rms(np.concatenate([np.concatenate([note, gap]) for _ in range(notes)])[
        :-len(gap)])


SYNTHETIC = {'chirp': chirp, 'trill': trill}


def synthetic_call(kind, sample_rate):
    """Return the synthetic call of the given kind (see SYNTHETIC)."""
    if kind not in SYNTHETIC:
        raise ValueError(f'unknown synthetic call {kind!r}; choose from {sorted(SYNTHETIC)}')
    return SYNTHETIC[kind](sample_rate)


def clip_path(clips_dir, clip_id):
    """Return where a clip's WAV file is expected: <clips_dir>/<clip_id>.wav."""
    return os.path.join(clips_dir, f'{clip_id}.wav')


def load_clip(path, sample_rate):
    """
    Return a recorded call from a 16-bit PCM WAV file as a unit-RMS mono waveform.

    Several channels are averaged. A file at another sample rate is
    resampled (SciPy's polyphase resampler).
    """
    if not os.path.isfile(path):
        raise FileNotFoundError(
            f'clip {path} not found. Step 4.2 downloads nothing: put the WAV file there, '
            f'or use "synthetic: chirp" for this bird.')
    with wave.open(path, 'rb') as f:
        if f.getsampwidth() != 2:
            raise ValueError(f'{path}: only 16-bit PCM WAV files are supported')
        rate, channels = f.getframerate(), f.getnchannels()
        data = np.frombuffer(f.readframes(f.getnframes()), dtype='<i2')
    signal = data.reshape(-1, channels).mean(axis=1) / 32768.0
    if rate != sample_rate:
        from math import gcd

        from scipy.signal import resample_poly
        common = gcd(rate, sample_rate)
        signal = resample_poly(signal, sample_rate // common, rate // common)
    return _unit_rms(signal)
