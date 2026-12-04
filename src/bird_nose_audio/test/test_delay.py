"""
The delays between microphones in a recorded WAV file match the geometry.

This is step 4.2's acceptance test. A source is synthesized at a known
position with the nominal array (config/mic_array.yaml), 100 ms at a time
as the node does, written to a WAV file with the recorder's writer, and read
back. Each microphone pair's delay is then measured by cross-correlation
with sub-sample peak interpolation and compared with the geometry:
(d_i - d_j) / 343 m/s * 48000 samples.
"""
import itertools
import math
import os

from bird_nose_audio.calls import synthetic_call
from bird_nose_audio.geometry import load_mic_array, MicArray, to_world, yaw_quaternion
from bird_nose_audio.synthesis import ArraySynthesizer, Bird, SPEED_OF_SOUND_M_S, to_int16
from bird_nose_audio.wav import read_wav, write_wav
import numpy as np
import pytest

RATE = 48000
CHUNK = RATE // 10
CONFIG = os.path.join(os.path.dirname(__file__), '..', 'config', 'mic_array.yaml')
# Robot somewhere in the world, turned 40 degrees, so the test also covers
# the robot-to-world transform.
ROBOT_XYZ = (2.0, -1.0, 0.0)
ROBOT_YAW = math.radians(40.0)


def measured_delay(a, b, max_lag=400):
    """
    Return how many samples later the sound reaches a than b.

    Cross-correlation through the FFT; the peak's position is refined to a
    fraction of a sample by fitting a parabola through it and its neighbours.
    """
    n = 1 << (len(a) + len(b) - 1).bit_length()
    corr = np.fft.irfft(np.fft.rfft(a, n) * np.conj(np.fft.rfft(b, n)), n)
    lags = np.arange(-max_lag, max_lag + 1)
    values = np.concatenate([corr[-max_lag:], corr[:max_lag + 1]])
    i = int(np.argmax(values))
    y0, y1, y2 = values[i - 1], values[i], values[i + 1]
    return lags[i] + 0.5 * (y0 - y2) / (y0 - 2 * y1 + y2)


def record(tmp_path, array, source_xyz, mic_world, seconds=2.0):
    """Synthesize a chirping source as the node does, write it to a WAV, and read it back."""
    bird = Bird(position=source_xyz, waveform=synthetic_call('chirp', RATE), level_db=70.0,
                repeat_s=1.0)
    synth = ArraySynthesizer([bird], RATE, seed=5, self_noise_db=30.0)
    chunks = [to_int16(synth.render(k * CHUNK, CHUNK, mic_world))[0]
              for k in range(int(seconds * 10))]
    path = str(tmp_path / 'sample.wav')
    write_wav(path, np.concatenate(chunks), RATE)
    rate, frames = read_wav(path)
    assert rate == RATE
    assert frames.shape == (int(seconds * RATE), array.channels)
    return frames.astype(float)


def expected_delay(mic_world, source_xyz, i, j):
    d = np.linalg.norm(mic_world - np.asarray(source_xyz), axis=1)
    return (d[i] - d[j]) / SPEED_OF_SOUND_M_S * RATE


@pytest.mark.parametrize('name, offset', [
    ('ahead', (6.0, 0.0, 1.5)),              # in front of the robot
    ('left', (0.0, 7.0, 3.0)),               # to its left, higher up
    ('behind right', (-5.0, -5.0, 2.0)),     # behind and to the right
    ('far front left', (10.0, 9.0, 4.0)),
])
def test_pair_delays_match_geometry(tmp_path, name, offset):
    """Every pair of the nominal eight microphones is within one sample of the geometry."""
    array = load_mic_array(CONFIG)
    quaternion = yaw_quaternion(ROBOT_YAW)
    mic_world = to_world(array.positions, ROBOT_XYZ, quaternion)
    # The source is placed relative to the robot, then moved to the world.
    source = tuple(to_world([offset], ROBOT_XYZ, quaternion)[0])
    frames = record(tmp_path, array, source, mic_world)
    errors = {}
    for i, j in itertools.combinations(range(array.channels), 2):
        errors[(i, j)] = (measured_delay(frames[:, i], frames[:, j])
                          - expected_delay(mic_world, source, i, j))
    worst = max(errors, key=lambda pair: abs(errors[pair]))
    assert abs(errors[worst]) < 1.0, f'{name}: pair {worst} off by {errors[worst]:.2f} samples'
    # In practice the error is a small fraction of a sample.
    assert abs(errors[worst]) < 0.1, f'{name}: pair {worst} off by {errors[worst]:.2f} samples'


def test_non_integer_delay_is_kept(tmp_path):
    """A 37.4-sample delay is measured as 37.4, not rounded to 37."""
    spacing = 37.4 / RATE * SPEED_OF_SOUND_M_S  # about 0.267 m
    array = MicArray(frame_id='base_link', names=('a', 'b'),
                     positions=np.array([[0.0, 0.0, 0.3], [-spacing, 0.0, 0.3]]))
    mic_world = array.positions  # robot at the world origin
    source = (20.0, 0.0, 0.3)  # straight ahead, in line with both microphones
    frames = record(tmp_path, array, source, mic_world)
    delay = measured_delay(frames[:, 1], frames[:, 0])
    assert expected_delay(mic_world, source, 1, 0) == pytest.approx(37.4)
    assert delay == pytest.approx(37.4, abs=0.15)
