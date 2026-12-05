"""
Microphone array geometry: load the array file and place it in the world.

The array file (config/mic_array.yaml) lists each microphone's channel,
name, and position in the robot's base frame. Nothing here assumes a number
of microphones: N comes from the file.

No ROS needed, so the unit tests use it directly.
"""
from dataclasses import dataclass
import math

import numpy as np
import yaml


class ArrayConfigError(ValueError):
    """The microphone array file is missing something or has a wrong value."""


@dataclass(frozen=True)
class MicArray:
    """Microphone positions in the robot's base frame."""

    frame_id: str
    names: tuple
    positions: np.ndarray  # shape (N, 3), metres; row i is channel i

    @property
    def channels(self):
        return len(self.names)


def _is_number(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def parse_mic_array(data, source='mic array'):
    """Return a MicArray from loaded YAML, or raise ArrayConfigError listing every problem."""
    if not isinstance(data, dict) or not isinstance(data.get('microphones'), list):
        raise ArrayConfigError(f'{source}: needs a "microphones" list')
    problems = []
    entries = {}
    for i, mic in enumerate(data['microphones']):
        where = f'microphones[{i}]'
        if not isinstance(mic, dict):
            problems.append(f'{where} must be a mapping with channel, name, x, y, z')
            continue
        unknown = set(mic) - {'channel', 'name', 'x', 'y', 'z'}
        if unknown:
            problems.append(f'{where} has unknown keys {sorted(unknown)}')
        channel = mic.get('channel')
        if not isinstance(channel, int) or isinstance(channel, bool) or channel < 0:
            problems.append(f'{where}.channel must be a whole number, 0 or more')
            continue
        if channel in entries:
            problems.append(f'{where}: channel {channel} is listed twice')
        if not (isinstance(mic.get('name'), str) and mic['name']):
            problems.append(f'{where}.name must be a non-empty string')
        if not all(_is_number(mic.get(k)) for k in 'xyz'):
            problems.append(f'{where} needs numbers x, y, z (metres)')
            continue
        entries[channel] = (mic.get('name'), (mic['x'], mic['y'], mic['z']))
    if not data['microphones']:
        problems.append('at least one microphone is needed')
    if entries and sorted(entries) != list(range(len(entries))):
        problems.append(f'channels must run 0 to {len(entries) - 1} without gaps; '
                        f'found {sorted(entries)}')
    names = [entries[c][0] for c in sorted(entries)]
    if len(set(names)) != len(names):
        problems.append('microphone names must be unique')
    if problems:
        raise ArrayConfigError(f'{source}:\n  - ' + '\n  - '.join(problems))
    return MicArray(frame_id=str(data.get('frame_id', 'base_link')), names=tuple(names),
                    positions=np.array([entries[c][1] for c in sorted(entries)], dtype=float))


def load_mic_array(path):
    """Load a microphone array file (see config/mic_array.yaml)."""
    with open(path, encoding='utf-8') as f:
        return parse_mic_array(yaml.safe_load(f), source=path)


def quaternion_to_matrix(x, y, z, w):
    """Return the 3x3 rotation matrix of a unit quaternion (x, y, z, w)."""
    norm = math.sqrt(x * x + y * y + z * z + w * w)
    if norm == 0.0:
        raise ValueError('zero quaternion')
    x, y, z, w = x / norm, y / norm, z / norm, w / norm
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])


def to_world(positions, translation, quaternion):
    """
    Return robot-frame points expressed in the world frame.

    translation is the robot's (x, y, z) in the world, quaternion its
    orientation as (x, y, z, w); positions has shape (N, 3).
    """
    rotation = quaternion_to_matrix(*quaternion)
    return np.asarray(positions, dtype=float) @ rotation.T + np.asarray(translation, dtype=float)


def yaw_quaternion(yaw):
    """Return the quaternion (x, y, z, w) of a rotation by yaw radians about z."""
    return 0.0, 0.0, math.sin(yaw / 2.0), math.cos(yaw / 2.0)
