"""Tests for synthesis: levels, seeding, chunking, calls, and the fractional delay."""
import wave

from bird_nose_audio.calls import (chirp, clip_path, load_clip, SYNTHETIC, synthetic_call,
                                   trill)
from bird_nose_audio.chunking import CHUNK_NS, ChunkClock
from bird_nose_audio.synthesis import (ArraySynthesizer, Bird, CallTrack,
                                       fractional_delay_kernel, spl_to_full_scale, to_int16)
import numpy as np
import pytest

RATE = 48000
CHUNK = RATE // 10


def one_bird(level_db=70.0, repeat_s=4.0, position=(0.0, 0.0, 0.0)):
    return Bird(position=position, waveform=chirp(RATE), level_db=level_db, repeat_s=repeat_s)


# --- Levels ---------------------------------------------------------------

def test_level_at_one_metre_matches_level_db():
    """A call's RMS at 1 m is the level_db converted with the nominal sensitivity."""
    track = CallTrack(one_bird(level_db=70.0), 0, RATE, seed=1)
    start = track.call_start_frame(1)
    call = track.render(start, start + len(track.bird.waveform))
    assert np.sqrt(np.mean(call ** 2)) == pytest.approx(spl_to_full_scale(70.0), rel=1e-9)
    # 94 dB SPL reads as -26 dBFS: an RMS of 10^(-26/20) / sqrt(2) of full scale.
    assert spl_to_full_scale(94.0) == pytest.approx(10 ** (-26 / 20) / np.sqrt(2))
    assert spl_to_full_scale(74.0) / spl_to_full_scale(94.0) == pytest.approx(0.1)


def test_level_falls_as_one_over_distance():
    """Doubling the distance halves the amplitude; the gains are exactly 1/d."""
    bird = one_bird(repeat_s=1.0)
    synth = ArraySynthesizer([bird], RATE, seed=1, self_noise_db=None)
    mics = np.array([[1.0, 0.0, 0.0], [2.0, 0.0, 0.0], [0.0, -4.0, 0.0]])
    _, gains = synth.delays_and_gains(bird, mics)
    assert gains == pytest.approx([1.0, 0.5, 0.25])
    audio = synth.render(0, 5 * RATE, mics)
    rms = np.sqrt(np.mean(audio ** 2, axis=0))
    assert rms[1] / rms[0] == pytest.approx(0.5, rel=0.02)
    assert rms[2] / rms[0] == pytest.approx(0.25, rel=0.02)


def test_seventy_db_bird_at_one_metre_does_not_clip():
    """A 70 dB SPL bird at 1 m peaks far below full scale."""
    synth = ArraySynthesizer([one_bird(repeat_s=1.0)], RATE, seed=1)
    audio = synth.render(0, 3 * RATE, np.array([[1.0, 0.0, 0.0]]))
    samples, clipped = to_int16(audio)
    assert clipped == 0
    assert np.abs(audio).max() < 0.01  # about -40 dBFS peak
    assert np.abs(samples).max() > 50  # but clearly above the noise


def test_to_int16_counts_clipping():
    """Values beyond full scale are clipped and counted."""
    samples, clipped = to_int16(np.array([[0.5, 1.5], [-2.0, 0.0]]))
    assert clipped == 2
    assert samples.tolist() == [[16384, 32767], [-32768, 0]]


# --- Seeding ---------------------------------------------------------------

def test_same_seed_gives_identical_audio():
    """Two synthesizers with the same seed produce bit-identical samples."""
    mics = np.array([[0.0, 1.0, 0.3], [0.5, -1.0, 0.3]])
    birds = [one_bird(repeat_s=1.5, position=(5.0, 2.0, 2.0))]
    a = to_int16(ArraySynthesizer(birds, RATE, seed=7).render(9600, 3 * CHUNK, mics))[0]
    b = to_int16(ArraySynthesizer(birds, RATE, seed=7).render(9600, 3 * CHUNK, mics))[0]
    assert np.array_equal(a, b)


def test_different_seed_gives_different_noise():
    """Another seed changes the self-noise (no birds, so noise is all there is)."""
    mics = np.zeros((2, 3))
    a = ArraySynthesizer([], RATE, seed=1).render(0, CHUNK, mics)
    b = ArraySynthesizer([], RATE, seed=2).render(0, CHUNK, mics)
    assert not np.array_equal(a, b)
    assert np.std(a) == pytest.approx(spl_to_full_scale(30.0), rel=0.05)


def test_birds_do_not_call_in_lockstep():
    """Two birds with the same repeat_s start their calls at different times."""
    a = CallTrack(one_bird(), 0, RATE, seed=3)
    b = CallTrack(one_bird(), 1, RATE, seed=3)
    starts = [(a.call_start_frame(c), b.call_start_frame(c)) for c in range(3)]
    assert all(x != y for x, y in starts)
    # Calls stay close to every repeat_s (jitter is at most 10 % of it).
    gaps = np.diff([a.call_start_frame(c) for c in range(10)]) / RATE
    assert np.all(np.abs(gaps - 4.0) <= 0.8 + 1e-9)


# --- Chunk continuity -------------------------------------------------------

def test_chunks_join_without_gaps_or_overlaps():
    """Whatever the clock steps, every chunk is produced once, in order, only when complete."""
    clock = ChunkClock(RATE)
    rng = np.random.default_rng(0)
    now = 12_345_678_901  # simulation time when the node starts
    produced = []
    steps = list(rng.uniform(0.001, 0.37, size=400)) + [3.0] + list(rng.uniform(0.0, 0.05, 50))
    for step in steps:
        now += int(step * 1e9)
        chunks, note = clock.due(now)
        assert note == ''
        for k in chunks:
            assert (k + 1) * CHUNK_NS <= now  # never ahead of simulation time
        produced += chunks
        assert clock.next_chunk == now // CHUNK_NS  # nothing completed is left over
    assert produced == list(range(produced[0], produced[-1] + 1))
    assert ChunkClock.stamp_ns(produced[1]) - ChunkClock.stamp_ns(produced[0]) == CHUNK_NS
    assert clock.first_frame(produced[1]) - clock.first_frame(produced[0]) == CHUNK


def test_chunked_audio_equals_one_long_render():
    """Audio made 100 ms at a time joins exactly: the same as rendering it in one go."""
    bird = one_bird(repeat_s=0.7, position=(3.0, 4.0, 2.0))
    synth = ArraySynthesizer([bird], RATE, seed=4, self_noise_db=None)
    mics = np.array([[0.38, 0.29, 0.24], [-0.29, -0.29, 0.24], [0.0, 0.12, 0.3]])
    chunks = [synth.render(k * CHUNK, CHUNK, mics) for k in range(5, 25)]
    whole = synth.render(5 * CHUNK, 20 * CHUNK, mics)
    assert np.allclose(np.concatenate(chunks), whole, rtol=0, atol=1e-12)
    assert np.abs(whole).max() > 0  # the bird called in this stretch


def test_clock_going_back_restarts_the_stream():
    """A Gazebo reset is reported, and the stream starts again from the new time."""
    clock = ChunkClock(RATE)
    clock.due(10 * CHUNK_NS)
    clock.due(20 * CHUNK_NS)
    chunks, note = clock.due(3 * CHUNK_NS + 5)
    assert 'went back' in note and chunks == []
    assert clock.due(5 * CHUNK_NS)[0] == [3, 4]


def test_falling_far_behind_skips_and_says_so():
    """More than max_catch_up chunks behind: the gap is reported, not silently bridged."""
    clock = ChunkClock(RATE, max_catch_up=5)
    clock.due(0)
    chunks, note = clock.due(20 * CHUNK_NS)
    assert 'behind' in note
    assert chunks == list(range(15, 20))


def test_sample_rate_must_divide_into_100_ms():
    """Rates that do not give whole frames per 100 ms are refused."""
    with pytest.raises(ValueError):
        ChunkClock(44101)


# --- Calls and the fractional delay -------------------------------------------

@pytest.mark.parametrize('kind, seconds', [('chirp', 0.5), ('trill', 0.96)])
def test_synthetic_calls(kind, seconds):
    """Synthetic calls have their documented length and unit RMS, and are deterministic."""
    call = synthetic_call(kind, RATE)
    assert len(call) == pytest.approx(seconds * RATE, abs=2)
    assert np.sqrt(np.mean(call ** 2)) == pytest.approx(1.0)
    assert np.array_equal(call, synthetic_call(kind, RATE))
    with pytest.raises(ValueError):
        synthetic_call('warble', RATE)


def test_every_scenario_kind_has_a_generator():
    """The scenario loader's list of synthetic kinds and the generators agree."""
    scenario = pytest.importorskip('bird_nose_evaluation.scenario')
    assert set(scenario.SYNTHETIC_KINDS) == set(SYNTHETIC)
    assert trill(RATE).size > chirp(RATE).size


@pytest.mark.parametrize('fraction', [0.0, 0.25, 0.5, 0.9])
def test_fractional_delay_matches_a_delayed_tone(fraction):
    """The windowed-sinc filter delays a 4 kHz tone by exactly the fraction of a sample."""
    half = 16
    n = np.arange(400)
    omega = 2 * np.pi * 4000 / RATE
    taps = fractional_delay_kernel(fraction, half)
    assert taps.sum() == pytest.approx(1.0)
    out = np.convolve(np.sin(omega * n), taps, mode='valid')
    # Output i is the input at n = i + half - fraction.
    expected = np.sin(omega * (np.arange(len(out)) + half - fraction))
    assert np.abs(out - expected).max() < 1e-3


def write_clip(path, rate, channels, seconds=0.3):
    """Write a short 16-bit test clip (a 3 kHz tone) and return its path."""
    t = np.arange(int(rate * seconds)) / rate
    tone = (8000 * np.sin(2 * np.pi * 3000 * t)).astype('<i2')
    with wave.open(str(path), 'wb') as f:
        f.setnchannels(channels)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(np.repeat(tone, channels).tobytes())
    return str(path)


def test_clip_is_loaded_as_unit_rms_mono(tmp_path):
    """A stereo clip at the array's rate becomes one unit-RMS channel."""
    write_clip(tmp_path / 'XC1.wav', RATE, 2)
    clip = load_clip(clip_path(str(tmp_path), 'XC1'), RATE)
    assert clip.ndim == 1 and len(clip) == int(0.3 * RATE)
    assert np.sqrt(np.mean(clip ** 2)) == pytest.approx(1.0)


def test_clip_at_another_rate_is_resampled(tmp_path):
    """A 24 kHz clip is resampled to 48 kHz and keeps its length in seconds."""
    pytest.importorskip('scipy')
    clip = load_clip(write_clip(tmp_path / 'XC2.wav', 24000, 1), RATE)
    assert len(clip) == int(0.3 * RATE)


def test_missing_clip_is_a_clear_error(tmp_path):
    """A clip that is not on disk names the file and the synthetic alternative."""
    with pytest.raises(FileNotFoundError, match='XC404.wav not found.*synthetic'):
        load_clip(clip_path(str(tmp_path), 'XC404'), RATE)
