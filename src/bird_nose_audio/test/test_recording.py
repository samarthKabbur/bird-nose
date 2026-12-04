"""Tests for the recorder's core: window selection, gap refusal, and the WAV file."""
import os
import wave

from bird_nose_audio.recording import Chunk, ChunkBuffer, Recording, StreamGap
from bird_nose_audio.wav import read_wav, write_wav
import numpy as np
import pytest

RATE = 48000
CHUNK = RATE // 10
CHANNELS = 3


def chunk(k, rate=RATE, channels=CHANNELS, stamp_ns=None):
    """Return chunk k of a stream whose samples encode their own frame number."""
    frames = CHUNK if rate == RATE else rate // 10
    index = np.arange(k * frames, (k + 1) * frames)
    data = np.stack([(index + 1000 * c) % 30000 for c in range(channels)], axis=1)
    stamp = k * 100_000_000 if stamp_ns is None else stamp_ns
    return Chunk(stamp_ns=stamp, sample_rate=rate, frames=data.astype(np.int16))


def first_frame_number(frames):
    """Return the frame number encoded in a recording's first sample (modulo 30000)."""
    return int(frames[0, 0])


def test_recording_starts_at_first_frame_after_acceptance():
    """A goal accepted at 0.2537 s starts at frame 12178 (0.253708 s) and lasts exactly 1 s."""
    buffer = ChunkBuffer(max_ns=2_000_000_000)
    for k in range(5):  # 0.0-0.5 s already buffered when the goal arrives
        buffer.add(chunk(k))
    recording = Recording(start_ns=253_700_000, duration_s=1.0)
    assert not recording.feed_buffer(buffer)
    k = 5
    while not recording.feed(chunk(k)):
        k += 1
    frames = recording.frames()
    assert frames.shape == (RATE, CHANNELS)
    assert first_frame_number(frames) == 12178
    assert recording.first_frame_ns == 12178 * 1_000_000_000 // RATE
    # Contiguous, and every channel kept in order.
    assert np.array_equal(frames[:, 0], (np.arange(12178, 12178 + RATE)) % 30000)
    assert np.array_equal((frames[:, 2].astype(int) - frames[:, 0]) % 30000, np.full(RATE, 2000))


def test_frame_exactly_at_acceptance_is_included():
    """A frame stamped exactly at the acceptance time is the first one recorded."""
    recording = Recording(start_ns=300_000_000, duration_s=0.05)
    assert not recording.feed(chunk(2))  # ends at 0.3 s: before the start, skipped
    assert recording.feed(chunk(3))
    assert first_frame_number(recording.frames()) == 3 * CHUNK


def test_recording_waits_for_audio_that_has_not_arrived():
    """With nothing buffered, the recording begins with the first chunk that arrives."""
    recording = Recording(start_ns=1_000_000_000, duration_s=0.25)
    assert not recording.feed_buffer(ChunkBuffer(max_ns=10**9))
    assert recording.frames_wanted is None
    assert not recording.feed(chunk(12))
    assert not recording.feed(chunk(13))
    assert recording.feed(chunk(14))
    assert recording.frames().shape == (12000, CHANNELS)
    assert first_frame_number(recording.frames()) == (12 * CHUNK) % 30000


def test_gap_during_recording_is_refused():
    """A missing chunk fails the recording; nothing is padded."""
    recording = Recording(start_ns=0, duration_s=1.0)
    recording.feed(chunk(0))
    recording.feed(chunk(1))
    with pytest.raises(StreamGap, match='gap of 100.0 ms'):
        recording.feed(chunk(3))
    with pytest.raises(RuntimeError):
        recording.frames()


def test_overlap_and_format_change_are_refused():
    """A repeated chunk, or a change of channels or rate, is a break in the stream too."""
    for bad in (chunk(1, stamp_ns=50_000_000), chunk(1, channels=2), chunk(1, rate=44100)):
        recording = Recording(start_ns=0, duration_s=1.0)
        recording.feed(chunk(0))
        with pytest.raises(StreamGap):
            recording.feed(bad)


def test_buffer_holds_only_recent_contiguous_audio():
    """The ring buffer keeps about max_ns of audio and clears itself at a gap."""
    buffer = ChunkBuffer(max_ns=500_000_000)
    for k in range(20):
        buffer.add(chunk(k))
    assert [c.stamp_ns // 100_000_000 for c in buffer.chunks] == [15, 16, 17, 18, 19]
    with pytest.raises(StreamGap):
        buffer.add(chunk(25))
    assert [c.stamp_ns // 100_000_000 for c in buffer.chunks] == [25]


def test_wav_header_and_data(tmp_path):
    """The WAV file is 16-bit PCM with every channel, the right rate, and the exact frames."""
    frames = (np.arange(4800 * 8).reshape(4800, 8) % 2000 - 1000).astype(np.int16)
    path = str(tmp_path / 'run' / 'stop_03.wav')
    write_wav(path, frames, RATE)
    with wave.open(path, 'rb') as f:
        assert f.getnchannels() == 8
        assert f.getsampwidth() == 2
        assert f.getframerate() == RATE
        assert f.getnframes() == 4800
        assert f.getcomptype() == 'NONE'
    rate, back = read_wav(path)
    assert rate == RATE and np.array_equal(back, frames)
    assert os.listdir(tmp_path / 'run') == ['stop_03.wav']  # no temporary file left


def test_failed_write_leaves_no_file(tmp_path):
    """If the file cannot be written, the error is raised and no partial WAV remains."""
    blocker = tmp_path / 'not_a_folder'
    blocker.write_text('')
    with pytest.raises(OSError):
        write_wav(str(blocker / 'stop_00.wav'), np.zeros((10, 2), np.int16), RATE)
    with pytest.raises(ValueError):
        write_wav(str(tmp_path / 'x.wav'), np.zeros((10, 2), np.float32), RATE)
    assert sorted(os.listdir(tmp_path)) == ['not_a_folder']
