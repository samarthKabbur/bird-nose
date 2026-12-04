"""
Synthesize what each microphone of the array hears from simulated birds.

For each bird and each microphone: distance d, delay d / 343 m/s, and level
falling as 1 / d from the bird's level at 1 m. All birds are summed per
microphone, then seeded self-noise is added. No ROS needed: the node
(sim_mic_array_node) and the unit tests both use this module.

Time is counted in frames from simulation time zero (frame n is at
n / sample_rate seconds). Every bird's calls are scheduled on that absolute
timeline, and render() can produce any range of frames on demand, so audio
made 100 ms at a time joins up exactly, whatever the chunking.

Delays are almost never a whole number of samples (1 m is 140 samples at
48 kHz, and a 1 cm difference is 1.4 samples). They are applied with a
windowed-sinc fractional-delay filter, because direction finding measures
the differences between microphones and needs them accurate to well under
one sample; rounding each delay to the nearest sample would add up to half
a sample of error to every microphone.
"""
from dataclasses import dataclass
import math

import numpy as np

SPEED_OF_SOUND_M_S = 343.0

# Nominal microphone sensitivity: a 94 dB SPL tone (about 1 Pa RMS) reads as
# -26 dBFS, a typical digital MEMS microphone value. dBFS here is relative
# to a full-scale sine, whose RMS is 1 / sqrt(2) of full scale. Unmeasured;
# the 16SoundsUSB's own value is a Phase 5 item.
SENSITIVITY_DBFS_AT_94_DB_SPL = -26.0

# Self-noise of the microphones when the scenario does not set one (dB SPL;
# typical MEMS microphones are 29-35 dBA).
DEFAULT_SELF_NOISE_DB = 30.0

# Closest a bird may be to a microphone in the 1/d law, so a bird placed on
# top of a microphone cannot produce an infinite level.
MIN_DISTANCE_M = 0.05

# Each part of the random draws gets its own stream, so adding a bird does
# not change the noise, and so on. See seed_word().
SEED_OFFSET = 1000  # sim_mic_array's fixed offset from the scenario seed
_PHASE, _JITTER, _NOISE = 1, 2, 3

# Fractional-delay filter: 32 taps (16 either side of the delayed point).
# Accurate to far better than 1 % of a sample below 15 kHz at 48 kHz.
KERNEL_HALF = 16

# Calls start at a random point in each bird's first repeat interval, and
# each later call moves by up to this fraction of repeat_s either way.
JITTER_FRACTION = 0.1


def spl_to_full_scale(db_spl):
    """
    Return the digital RMS (1.0 = full scale) of a sound of db_spl dB SPL at the microphone.

    A 70 dB SPL bird at 1 m gives -50 dBFS, an RMS of 0.0022 of full scale.
    """
    dbfs = db_spl - 94.0 + SENSITIVITY_DBFS_AT_94_DB_SPL
    return 10 ** (dbfs / 20.0) / math.sqrt(2.0)


def seed_word(seed):
    """Return the non-negative integer every random stream of sim_mic_array starts from."""
    return (int(seed) + SEED_OFFSET) % 2 ** 32


def fractional_delay_kernel(fraction, half=KERNEL_HALF):
    """
    Return the taps that delay a signal by fraction (0 <= fraction < 1) of a sample.

    Tap j (j = 0 .. 2*half - 1) multiplies x[n - (j - half + 1)]: an ideal
    band-limited delay is a sinc centred on the delayed point, shortened to
    2*half taps and smoothed with a Blackman window so the cut-off does not
    ripple. The taps sum to 1, so a constant passes unchanged.
    """
    m = np.arange(-half + 1, half + 1) - fraction
    window = 0.42 + 0.5 * np.cos(np.pi * m / half) + 0.08 * np.cos(2 * np.pi * m / half)
    taps = np.sinc(m) * window
    return taps / taps.sum()


@dataclass
class Bird:
    """One simulated bird: where it is, what it sounds like, and how often it calls."""

    position: tuple       # (x, y, z) in the world frame, metres
    waveform: np.ndarray  # one call, unit RMS, at the array's sample rate
    level_db: float       # SPL at 1 m, dB
    repeat_s: float       # seconds between calls


class CallTrack:
    """
    One bird's calls on the absolute frame timeline, rendered on demand.

    Call c starts at phase + c * repeat_s + jitter_c seconds; the phase and
    each jitter come from the seed, the bird's index, and the call's index,
    so any range of frames can be rendered in any order with the same result.
    """

    def __init__(self, bird, index, sample_rate, seed):
        self.bird = bird
        self.sample_rate = sample_rate
        self._word = seed_word(seed)
        self._index = index
        self._amplitude = spl_to_full_scale(bird.level_db)  # at 1 m
        self._jitter_s = JITTER_FRACTION * bird.repeat_s
        self._phase_s = float(np.random.default_rng(
            [self._word, _PHASE, index]).uniform(0.0, bird.repeat_s))

    def call_start_frame(self, call):
        """Return the frame at which call number call (0, 1, ...) starts."""
        jitter = np.random.default_rng([self._word, _JITTER, self._index, call]).uniform(
            -self._jitter_s, self._jitter_s)
        start_s = self._phase_s + call * self.bird.repeat_s + jitter
        return int(round(start_s * self.sample_rate))

    def render(self, start, stop):
        """Return the bird's sound at 1 m for frames [start, stop), digital units."""
        out = np.zeros(stop - start)
        length = len(self.bird.waveform)
        rate, repeat = self.sample_rate, self.bird.repeat_s
        # Every call that can overlap [start, stop), allowing for jitter.
        first = max(0, math.floor(((start - length) / rate - self._phase_s - self._jitter_s)
                                  / repeat))
        last = math.ceil((stop / rate - self._phase_s + self._jitter_s) / repeat)
        for call in range(first, last + 1):
            begin = self.call_start_frame(call)
            lo, hi = max(begin, start), min(begin + length, stop)
            if lo < hi:
                out[lo - start:hi - start] += self.bird.waveform[lo - begin:hi - begin]
        return out * self._amplitude


class ArraySynthesizer:
    """Mix every bird at every microphone, then add self-noise."""

    def __init__(self, birds, sample_rate, seed, self_noise_db=DEFAULT_SELF_NOISE_DB,
                 half=KERNEL_HALF):
        self.sample_rate = sample_rate
        self.self_noise_db = self_noise_db
        self.half = half
        self.tracks = [CallTrack(b, i, sample_rate, seed) for i, b in enumerate(birds)]
        self._word = seed_word(seed)

    def delays_and_gains(self, bird, mic_world):
        """Return each microphone's delay (in samples) and 1/d gain for one bird."""
        distance = np.linalg.norm(mic_world - np.asarray(bird.position, dtype=float), axis=1)
        distance = np.maximum(distance, MIN_DISTANCE_M)
        return distance / SPEED_OF_SOUND_M_S * self.sample_rate, 1.0 / distance

    def render(self, first_frame, frames, mic_world, noise=True):
        """
        Return the array's audio for frames [first_frame, first_frame + frames).

        mic_world has shape (N, 3): each microphone's position in the world
        frame for this block. The result has shape (frames, N), in digital
        units (1.0 = full scale), not yet clipped or quantized.
        """
        mic_world = np.asarray(mic_world, dtype=float)
        out = np.zeros((frames, len(mic_world)))
        half = self.half
        for track in self.tracks:
            delays, gains = self.delays_and_gains(track.bird, mic_world)
            whole = np.floor(delays).astype(int)
            # One stretch of the bird's sound covers every microphone's needs.
            lo = first_frame - int(whole.max()) - half
            hi = first_frame + frames - int(whole.min()) + half - 1
            source = track.render(lo, hi)
            for mic, (w, delay, gain) in enumerate(zip(whole, delays, gains)):
                begin = first_frame - w - half - lo
                segment = source[begin:begin + frames + 2 * half - 1]
                kernel = fractional_delay_kernel(delay - w, half)
                out[:, mic] += gain * np.convolve(segment, kernel, mode='valid')
        if noise and self.self_noise_db is not None:
            rng = np.random.default_rng([self._word, _NOISE, first_frame])
            out += rng.standard_normal(out.shape) * spl_to_full_scale(self.self_noise_db)
        return out


def to_int16(signal):
    """Return (int16 samples, number of clipped samples) for a full-scale-1.0 signal."""
    scaled = np.round(np.asarray(signal) * 32767.0)
    clipped = int(np.count_nonzero((scaled > 32767) | (scaled < -32768)))
    return np.clip(scaled, -32768, 32767).astype(np.int16), clipped
