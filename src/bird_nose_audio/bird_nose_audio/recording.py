"""
Cut a recording out of a stream of audio chunks.

The recorder keeps the last few seconds of chunks in a ring buffer
(ChunkBuffer). When a RecordSample goal arrives, a Recording starts at the
first frame at or after that moment, takes frames from the buffer and then
from each new chunk, and is complete after exactly the requested number of
frames. Any break in the stream (a missing or overlapping chunk, a change of
sample rate or channel count) fails the recording: it is never padded or
shortened to cover the gap.

Times are in nanoseconds of the stream's clock (simulation time in
simulation). Frame i of a chunk stamped s is at s + i * 1e9 / sample_rate.
No ROS needed; the recorder node and the unit tests both use this module.
"""
from collections import deque
from dataclasses import dataclass

import numpy as np


class StreamGap(RuntimeError):
    """The audio stream broke: a gap, an overlap, or a change of format."""


def _ceil_div(a, b):
    return -(-a // b)


@dataclass
class Chunk:
    """A block of audio: frames has shape (n, channels), int16."""

    stamp_ns: int
    sample_rate: int
    frames: np.ndarray

    @property
    def channels(self):
        return self.frames.shape[1]

    def frame_ns(self, i):
        """Return the time of frame i (may be one past the end)."""
        return self.stamp_ns + (i * 1_000_000_000) // self.sample_rate

    @property
    def end_ns(self):
        return self.frame_ns(len(self.frames))

    def first_at_or_after(self, time_ns):
        """Return the index of the first frame at or after time_ns (len(frames) if none)."""
        if time_ns <= self.stamp_ns:
            return 0
        index = _ceil_div((time_ns - self.stamp_ns) * self.sample_rate, 1_000_000_000)
        return min(index, len(self.frames))


def check_continuous(previous, chunk):
    """Raise StreamGap unless chunk follows previous with no gap, overlap, or format change."""
    if (chunk.sample_rate, chunk.channels) != (previous.sample_rate, previous.channels):
        raise StreamGap(f'audio format changed from {previous.channels} channels at '
                        f'{previous.sample_rate} Hz to {chunk.channels} channels at '
                        f'{chunk.sample_rate} Hz')
    # Allow half a frame of rounding in the stamps.
    tolerance = 500_000_000 // chunk.sample_rate
    offset = chunk.stamp_ns - previous.end_ns
    if abs(offset) > tolerance:
        kind = 'gap' if offset > 0 else 'overlap'
        raise StreamGap(f'{kind} of {abs(offset) / 1e6:.1f} ms in the audio stream at '
                        f'{previous.end_ns / 1e9:.3f} s')


class ChunkBuffer:
    """The most recent chunks, at most max_ns of audio, always without a gap."""

    def __init__(self, max_ns):
        self.max_ns = max_ns
        self.chunks = deque()

    def add(self, chunk):
        """
        Append a chunk.

        If it does not follow the newest buffered chunk, the buffer is cleared
        first (so it never holds a gap) and StreamGap is raised after adding,
        so the caller can fail a recording in progress.
        """
        gap = None
        if self.chunks:
            try:
                check_continuous(self.chunks[-1], chunk)
            except StreamGap as error:
                gap = error
                self.chunks.clear()
        self.chunks.append(chunk)
        while len(self.chunks) > 1 and chunk.end_ns - self.chunks[0].end_ns >= self.max_ns:
            self.chunks.popleft()
        if gap:
            raise gap


class Recording:
    """
    Collect duration_s of audio, starting at the first frame at or after start_ns.

    The number of frames, round(duration_s * sample_rate), is fixed by the
    first chunk used, so a recording can be set up before any audio arrives.
    """

    def __init__(self, start_ns, duration_s):
        if duration_s <= 0:
            raise ValueError('a recording needs a positive duration')
        self.start_ns = start_ns
        self.duration_s = duration_s
        self.frames_wanted = None  # known once the first chunk is used
        self.first_frame_ns = None  # time of the recording's first frame, once known
        self.sample_rate = None
        self._parts = []
        self._collected = 0
        self._last = None  # last chunk used

    @property
    def collected(self):
        return self._collected

    @property
    def done(self):
        return self.frames_wanted is not None and self._collected >= self.frames_wanted

    def feed(self, chunk):
        """
        Use one chunk; return True once the recording is complete.

        Chunks that end before start_ns are skipped. Raises StreamGap if the
        chunk does not follow the previous one used.
        """
        if self.done:
            return True
        if self._last is None:
            index = chunk.first_at_or_after(self.start_ns)
            if index >= len(chunk.frames):
                return False
            self.first_frame_ns = chunk.frame_ns(index)
            self.sample_rate = chunk.sample_rate
            self.frames_wanted = max(1, int(round(self.duration_s * chunk.sample_rate)))
        else:
            check_continuous(self._last, chunk)
            index = 0
        take = chunk.frames[index:index + self.frames_wanted - self._collected]
        self._parts.append(take)
        self._collected += len(take)
        self._last = chunk
        return self.done

    def feed_buffer(self, buffer):
        """Use every buffered chunk, oldest first; return True once complete."""
        for chunk in list(buffer.chunks):
            if self.feed(chunk):
                return True
        return self.done

    def frames(self):
        """Return the complete recording, shape (frames_wanted, channels), int16."""
        if not self.done:
            raise RuntimeError(f'recording incomplete: {self._collected} frames of '
                               f'{self.duration_s:g} s')
        return np.concatenate(self._parts, axis=0)
