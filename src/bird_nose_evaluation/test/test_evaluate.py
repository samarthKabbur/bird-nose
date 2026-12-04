"""Tests for judging a run's survey events and samples against a scenario."""
import wave

from bird_nose_evaluation.evaluate_run import evaluate, inspect_wav, overall, write_report
import pytest

SCENARIO = {
    'name': 'demo', 'seed': 1,
    'robot_start': {'x': 0.0, 'y': 0.0, 'yaw': 0.0},
    'survey': {'waypoints': [[0.0, 0.0], [12.0, 0.0]], 'stop_spacing_m': 6.0, 'record_s': 1},
    'checks': {'stops_reached': 'all', 'max_nav_failures': 0, 'species_found': ['x']},
}


def event(kind, index=0, count=2, time_s=0.0, detail=''):
    """Return one survey event as read from a recording."""
    return {'event': kind, 'stop_index': index, 'stop_count': count, 'time_s': time_s,
            'target_xy': [0.0, 0.0], 'detail': detail}


def test_complete_survey_passes():
    """Both stops reached, no failures: every evaluated check passes."""
    events = [event('started'), event('arrived', 0, time_s=10, detail='attempts: ABORTED, '
                                      'SUCCEEDED'), event('recorded', 0),
              event('arrived', 1, time_s=20), event('recorded', 1),
              event('finished', time_s=30)]
    metrics, checks = evaluate(events, SCENARIO)
    assert metrics['stops_reached'] == 2
    assert metrics['duration_s'] == pytest.approx(30.0)
    assert metrics['stops_reached_after_retry'] == 1
    assert overall(checks)
    planned = [c for c in checks if c['name'] == 'species_found'][0]
    assert planned['passed'] is None


def test_failed_stop_fails_both_checks():
    """A stop Nav2 could not reach fails stops_reached and max_nav_failures."""
    events = [event('started'), event('arrived', 0), event('failed', 1, detail='ABORTED'),
              event('finished')]
    metrics, checks = evaluate(events, SCENARIO)
    assert metrics['failures'] == ['stop 2: ABORTED']
    failed = {c['name'] for c in checks if c['passed'] is False}
    assert failed == {'stops_reached', 'max_nav_failures'}
    assert not overall(checks)


def test_unfinished_survey_fails():
    """A run that never reports finished fails, even with stops reached."""
    events = [event('started'), event('arrived', 0), event('arrived', 1)]
    _, checks = evaluate(events, SCENARIO)
    assert not overall(checks)


def test_survey_that_never_started_says_why():
    """A survey that gave up waiting for Nav2 fails, and its reason is kept."""
    events = [event('finished', count=2, detail='Nav2 never became active, or no map arrived')]
    metrics, checks = evaluate(events, SCENARIO)
    assert metrics['stop_count'] == 2
    assert 'Nav2 never became active' in metrics['survey_result']
    assert [c['passed'] for c in checks if c['name'] == 'survey started'] == [False]


def test_wrong_stop_count_fails():
    """The survey must plan the stops the scenario implies."""
    events = [event('started', count=3), event('finished', count=3)]
    _, checks = evaluate(events, SCENARIO)
    assert [c['passed'] for c in checks if c['name'].startswith('stops planned')] == [False]


def test_report_files_are_written(tmp_path):
    """write_report produces report.md and metrics.json."""
    metrics, checks = evaluate([event('started'), event('finished')], SCENARIO)
    text = write_report(str(tmp_path), SCENARIO, '/bags/run', metrics, checks)
    assert text.startswith('# Scenario demo: FAIL')
    assert (tmp_path / 'metrics.json').is_file()
    assert (tmp_path / 'report.md').read_text() == text


SAMPLES_SCENARIO = dict(SCENARIO, checks={'stops_reached': 'all', 'samples_recorded': 'all'})


def wav_file(folder, stop, seconds=1.0, channels=8, rate=48000):
    """Write a silent 16-bit WAV for one stop and return its path."""
    path = folder / f'stop_{stop + 1:02d}.wav'
    with wave.open(str(path), 'wb') as f:
        f.setnchannels(channels)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(bytes(2 * channels * int(seconds * rate)))
    return str(path)


def sample(stop, path, channels=8, rate=48000):
    """Return one Sample as read from a recording."""
    return {'stop_index': stop, 'time_s': 0.0, 'duration_s': 1.0, 'wav_path': path,
            'sample_rate': rate, 'channels': channels, 'robot_xy': [0.0, 0.0]}


def survey_events():
    return [event('started'), event('arrived', 0), event('recorded', 0), event('arrived', 1),
            event('recorded', 1), event('finished')]


def test_samples_recorded_passes_with_a_good_wav_per_stop(tmp_path):
    """Both reached stops have a WAV with the right channels, rate, and length."""
    samples = [inspect_wav(sample(i, wav_file(tmp_path, i))) for i in (0, 1)]
    metrics, checks = evaluate(survey_events(), SAMPLES_SCENARIO, samples)
    assert metrics['samples_recorded'] == 2
    assert [r['problems'] for r in metrics['samples']] == [[], []]
    assert overall(checks)
    text = write_report(str(tmp_path / 'report'), SAMPLES_SCENARIO, '/bags/run', metrics, checks)
    assert 'Samples recorded: 2 of 2 stops reached' in text
    assert '| 2 | 1.0 | 8 | 48000 |' in text


def test_samples_recorded_fails_on_missing_short_or_wrong_files(tmp_path):
    """A missing WAV, a short one, or one with fewer channels does not count."""
    short = wav_file(tmp_path, 1, seconds=0.8)
    samples = [inspect_wav(sample(0, str(tmp_path / 'gone.wav'))), inspect_wav(sample(1, short))]
    metrics, checks = evaluate(survey_events(), SAMPLES_SCENARIO, samples)
    assert metrics['samples_recorded'] == 0
    assert 'WAV file not found' in metrics['samples'][0]['problems'][0]
    assert '0.80 s long; expected 1 s' in metrics['samples'][1]['problems'][0]
    assert [c['passed'] for c in checks if c['name'] == 'samples_recorded'] == [False]

    fewer = [inspect_wav(sample(0, wav_file(tmp_path, 0, channels=4), channels=8))]
    metrics, _ = evaluate(survey_events(), SAMPLES_SCENARIO, fewer)
    assert '4 channels' in metrics['samples'][0]['problems'][0]


def test_samples_recorded_as_a_number(tmp_path):
    """samples_recorded: 1 passes with one good sample out of two stops."""
    scenario = dict(SCENARIO, checks={'samples_recorded': 1})
    samples = [inspect_wav(sample(0, wav_file(tmp_path, 0)))]
    _, checks = evaluate(survey_events(), scenario, samples)
    assert overall(checks)


def test_failed_recording_is_not_a_navigation_failure(tmp_path):
    """A stop that was reached but failed to record counts against samples, not Nav2."""
    events = [event('started'), event('arrived', 0), event('failed', 0, detail='recording '
                                                                               'failed: ABORTED'),
              event('arrived', 1), event('recorded', 1), event('finished')]
    samples = [inspect_wav(sample(1, wav_file(tmp_path, 1)))]
    metrics, checks = evaluate(events, SAMPLES_SCENARIO, samples)
    assert metrics['nav_failures'] == 0
    assert metrics['recording_failures'] == ['stop 1: recording failed: ABORTED']
    failed = {c['name'] for c in checks if c['passed'] is False}
    assert failed == {'samples_recorded'}


def test_wav_is_found_in_the_runs_samples_folder(tmp_path):
    """A recording copied elsewhere still finds its WAV files by name."""
    path = wav_file(tmp_path, 0)
    moved = inspect_wav(sample(0, '/elsewhere/data/samples/run/stop_01.wav'), str(tmp_path))
    assert moved['wav']['path'] == path
