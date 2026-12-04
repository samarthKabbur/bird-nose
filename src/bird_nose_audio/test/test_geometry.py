"""Tests for the microphone array file and the robot-to-world transform."""
import math
import os

from bird_nose_audio.geometry import (ArrayConfigError, load_mic_array, parse_mic_array,
                                      to_world, yaw_quaternion)
import numpy as np
import pytest

CONFIG = os.path.join(os.path.dirname(__file__), '..', 'config', 'mic_array.yaml')


def test_nominal_array_loads():
    """The committed file has eight microphones on channels 0-7, on the robot's top."""
    array = load_mic_array(CONFIG)
    assert array.channels == 8
    assert array.frame_id == 'base_link'
    assert array.positions.shape == (8, 3)
    assert np.all((array.positions[:, 2] > 0.2) & (array.positions[:, 2] < 0.4))
    # Corners of the 0.67 m x 0.59 m top plate: about 0.89 m apart diagonally.
    corners = array.positions[:4]
    span = max(np.linalg.norm(a - b) for a in corners for b in corners)
    assert span == pytest.approx(0.89, abs=0.02)


def test_any_number_of_microphones():
    """N comes from the file: three microphones work as well as eight."""
    array = parse_mic_array({'microphones': [
        {'channel': 2, 'name': 'c', 'x': 0, 'y': 0, 'z': 1},
        {'channel': 0, 'name': 'a', 'x': 1, 'y': 0, 'z': 0},
        {'channel': 1, 'name': 'b', 'x': 0, 'y': 1, 'z': 0}]})
    assert array.channels == 3
    assert array.names == ('a', 'b', 'c')  # ordered by channel
    assert array.positions[2].tolist() == [0, 0, 1]


def test_every_problem_is_reported():
    """A file with several mistakes names all of them."""
    with pytest.raises(ArrayConfigError) as error:
        parse_mic_array({'microphones': [
            {'channel': 0, 'name': 'a', 'x': 0, 'y': 0, 'z': 0},
            {'channel': 0, 'name': 'b', 'x': 0, 'y': 0, 'z': 0},
            {'channel': 3, 'name': 'a', 'x': 'left', 'y': 0, 'z': 0, 'gain': 2}]})
    text = str(error.value)
    for fragment in ('listed twice', 'unknown keys', 'numbers x, y, z'):
        assert fragment in text
    with pytest.raises(ArrayConfigError, match='without gaps'):
        parse_mic_array({'microphones': [{'channel': 1, 'name': 'a', 'x': 0, 'y': 0, 'z': 0}]})
    with pytest.raises(ArrayConfigError, match='microphones'):
        parse_mic_array({'mics': []})


def test_to_world_rotates_and_translates():
    """A microphone 1 m ahead of a robot turned 90 degrees left is 1 m along world y."""
    world = to_world([[1.0, 0.0, 0.3]], (5.0, 2.0, 0.1), yaw_quaternion(math.pi / 2))
    assert world[0] == pytest.approx([5.0, 3.0, 0.4])
