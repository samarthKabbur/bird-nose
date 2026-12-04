"""
Load and check scenario files (format version 1).

A scenario is one YAML file in config/scenarios/ that describes a simulated
run completely: world, start pose, seed, survey route, simulated birds, time
limit, and the checks that decide pass or fail. load_scenario() reports
every problem in a file at once, so a typo is found before a long run.

Coordinates in a scenario are in the Gazebo world frame, in metres. SLAM
puts the map frame's origin where the robot starts, so world_to_map()
converts using robot_start.
"""
import math
import os
import re

import yaml

FORMAT = 1
FEET_TO_M = 0.3048
# Survey goals must stay inside Nav2's rolling global costmap (20 m wide with
# SLAM), so stops may be at most this far apart.
MAX_STOP_SPACING_M = 9.0

REQUIRED_KEYS = ('format', 'name', 'world', 'robot_start', 'seed', 'survey', 'timeout_s',
                 'checks')
OPTIONAL_KEYS = ('description', 'birds', 'noise')

# Checks this version of evaluate_run can judge, and the ones planned for
# later steps (accepted in files, reported as not evaluated yet).
EVALUATED_CHECKS = ('stops_reached', 'max_nav_failures', 'samples_recorded')
PLANNED_CHECKS = {
    'species_found': '4.3', 'min_confidence': '4.3', 'max_analysis_s': '4.3',
    'max_bearing_error_deg': '4.4', 'max_location_error_ft': '4.4',
}


# Simulated birds (step 4.2). Each bird has either a recorded clip
# (data/clips/<clip>.wav) or a synthetic call generated in code; the kinds
# must match bird_nose_audio.calls.SYNTHETIC (a test checks they do).
SYNTHETIC_KINDS = ('chirp', 'trill')
BIRD_REQUIRED = ('species', 'x', 'y', 'z', 'level_db', 'repeat_s')
BIRD_SOUNDS = ('clip', 'synthetic')
CLIP_ID = re.compile(r'^[A-Za-z0-9_-]+$')
# Background ambience is not simulated yet (step 4.2 limitation).
NOISE_BACKGROUNDS = ('none',)


class ScenarioError(ValueError):
    """A scenario file is missing something or has a wrong value."""


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_whole(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _check_birds(birds):
    """Return a list of problems with the birds list."""
    if not isinstance(birds, list):
        return ['birds must be a list']
    problems = []
    for i, bird in enumerate(birds):
        where = f'birds[{i}]'
        if not isinstance(bird, dict):
            problems.append(f'{where} must be a mapping')
            continue
        for key in BIRD_REQUIRED:
            if key not in bird:
                problems.append(f'{where} is missing "{key}"')
        for key in bird:
            if key not in BIRD_REQUIRED + BIRD_SOUNDS:
                problems.append(f'unknown key "{where}.{key}" (typo?)')
        if 'species' in bird and not (isinstance(bird['species'], str) and bird['species']):
            problems.append(f'{where}.species must be a name')
        for key in ('x', 'y', 'z'):
            if key in bird and not _is_number(bird[key]):
                problems.append(f'{where}.{key} must be a number (metres, world frame)')
        level = bird.get('level_db')
        if 'level_db' in bird and not (_is_number(level) and 0 <= level <= 120):
            problems.append(f'{where}.level_db must be a sound level at 1 m from 0 to 120 dB SPL')
        repeat = bird.get('repeat_s')
        if 'repeat_s' in bird and not (_is_number(repeat) and repeat >= 1):
            problems.append(f'{where}.repeat_s must be at least 1 second')
        sounds = [key for key in BIRD_SOUNDS if key in bird]
        if len(sounds) != 1:
            problems.append(f'{where} needs exactly one of clip (a xeno-canto ID) or '
                            f'synthetic ({", ".join(SYNTHETIC_KINDS)})')
        if 'clip' in bird and not (isinstance(bird['clip'], str) and CLIP_ID.match(bird['clip'])):
            problems.append(f'{where}.clip must be a recording ID such as XC123456 '
                            f'(read from data/clips/<clip>.wav)')
        if 'synthetic' in bird and bird['synthetic'] not in SYNTHETIC_KINDS:
            problems.append(f'{where}.synthetic must be one of {", ".join(SYNTHETIC_KINDS)}')
    return problems


def _check_noise(noise):
    """Return a list of problems with the noise mapping."""
    if not isinstance(noise, dict):
        return ['noise must be a mapping, such as {mic_self_noise_db: 30, background: none}']
    problems = []
    for key in noise:
        if key not in ('mic_self_noise_db', 'background'):
            problems.append(f'unknown key "noise.{key}" (typo?)')
    level = noise.get('mic_self_noise_db')
    if 'mic_self_noise_db' in noise and not (_is_number(level) and 0 <= level <= 100):
        problems.append('noise.mic_self_noise_db must be from 0 to 100 dB SPL')
    if 'background' in noise and noise['background'] not in NOISE_BACKGROUNDS:
        problems.append('noise.background must be none: background ambience is not '
                        'simulated yet')
    return problems


def _check(data, stem):
    """Return a list of problems with a loaded scenario."""
    problems = []
    if not isinstance(data, dict):
        return ['the file must be a YAML mapping (key: value pairs)']
    for key in REQUIRED_KEYS:
        if key not in data:
            problems.append(f'missing required key "{key}"')
    for key in data:
        if key not in REQUIRED_KEYS + OPTIONAL_KEYS:
            problems.append(f'unknown key "{key}" (typo?)')
    if 'format' in data and data['format'] != FORMAT:
        problems.append(f'format is {data["format"]!r}; this version reads format {FORMAT}')
    if 'name' in data and data['name'] != stem:
        problems.append(f'name "{data["name"]}" must match the file name "{stem}"')
    if 'world' in data and not (isinstance(data['world'], str) and data['world']):
        problems.append('world must be a Gazebo world name, such as orchard')
    seed = data.get('seed')
    if 'seed' in data and (not isinstance(seed, int) or isinstance(seed, bool)):
        problems.append('seed must be an integer')
    if 'timeout_s' in data and not (_is_number(data['timeout_s']) and data['timeout_s'] > 0):
        problems.append('timeout_s must be a positive number of seconds')

    start = data.get('robot_start')
    if 'robot_start' in data:
        if not (isinstance(start, dict) and _is_number(start.get('x'))
                and _is_number(start.get('y')) and _is_number(start.get('yaw', 0.0))):
            problems.append('robot_start must have numbers x, y, and optionally yaw (radians)')
            start = None

    survey = data.get('survey')
    if 'survey' in data:
        if not isinstance(survey, dict):
            problems.append('survey must be a mapping with waypoints, stop_every_ft, record_s')
        else:
            points = survey.get('waypoints')
            if not (isinstance(points, list) and len(points) >= 2 and all(
                    isinstance(p, list) and len(p) == 2 and all(map(_is_number, p))
                    for p in points)):
                problems.append('survey.waypoints must be a list of at least two [x, y] pairs')
            elif start and math.dist(points[0], (start['x'], start['y'])) > 0.5:
                problems.append('survey.waypoints must start within 0.5 m of robot_start')
            spacing = survey.get('stop_every_ft')
            if not (_is_number(spacing) and 0 < spacing * FEET_TO_M <= MAX_STOP_SPACING_M):
                problems.append(f'survey.stop_every_ft must be more than 0 and at most '
                                f'{MAX_STOP_SPACING_M / FEET_TO_M:.0f} ft (Nav2 plans within '
                                f'about 10 m of the robot with SLAM)')
            if not (_is_number(survey.get('record_s')) and survey['record_s'] >= 0):
                problems.append('survey.record_s must be a number of seconds, 0 or more')
            for key in survey:
                if key not in ('waypoints', 'stop_every_ft', 'record_s'):
                    problems.append(f'unknown key "survey.{key}" (typo?)')

    problems += _check_birds(data.get('birds', []))
    problems += _check_noise(data.get('noise', {}))

    checks = data.get('checks')
    if 'checks' in data:
        if not isinstance(checks, dict):
            problems.append('checks must be a mapping')
        else:
            for key, value in checks.items():
                if key not in EVALUATED_CHECKS and key not in PLANNED_CHECKS:
                    problems.append(f'unknown check "{key}"')
            reached = checks.get('stops_reached')
            if 'stops_reached' in checks and not (
                    reached == 'all' or (isinstance(reached, int) and reached >= 0)):
                problems.append('checks.stops_reached must be "all" or a whole number')
            samples = checks.get('samples_recorded')
            if 'samples_recorded' in checks and not (
                    samples == 'all' or (_is_whole(samples) and samples >= 0)):
                problems.append('checks.samples_recorded must be "all" or a whole number')
            failures = checks.get('max_nav_failures')
            if 'max_nav_failures' in checks and not (isinstance(failures, int)
                                                     and failures >= 0):
                problems.append('checks.max_nav_failures must be a whole number')
    return problems


def load_scenario(path):
    """
    Load a scenario file and return it as a dictionary.

    Raises ScenarioError listing every problem found. The result has two
    added keys: path (the file) and survey.stop_spacing_m (metres).
    """
    with open(path, encoding='utf-8') as f:
        data = yaml.safe_load(f)
    stem = os.path.splitext(os.path.basename(path))[0]
    problems = _check(data, stem)
    if problems:
        raise ScenarioError(f'{path}:\n  - ' + '\n  - '.join(problems))
    data['robot_start'].setdefault('yaw', 0.0)
    data.setdefault('birds', [])
    data.setdefault('noise', {})
    data['path'] = os.path.abspath(path)
    data['survey']['stop_spacing_m'] = data['survey']['stop_every_ft'] * FEET_TO_M
    return data


def find_scenario(name_or_path, workspace):
    """Return the file for a scenario given as a path or as a name in config/scenarios/."""
    if os.path.isfile(name_or_path):
        return os.path.abspath(name_or_path)
    path = os.path.join(workspace, 'config', 'scenarios', f'{name_or_path}.yaml')
    if not os.path.isfile(path):
        raise ScenarioError(f'no scenario file {name_or_path!r} (looked for {path})')
    return path


def world_to_map(scenario, x, y):
    """Convert a world point to the map frame, whose origin is the robot's start pose."""
    start = scenario['robot_start']
    dx, dy = x - start['x'], y - start['y']
    c, s = math.cos(-start['yaw']), math.sin(-start['yaw'])
    return c * dx - s * dy, s * dx + c * dy


def route_in_map(scenario):
    """Return the survey waypoints converted to the map frame."""
    return [world_to_map(scenario, x, y) for x, y in scenario['survey']['waypoints']]
