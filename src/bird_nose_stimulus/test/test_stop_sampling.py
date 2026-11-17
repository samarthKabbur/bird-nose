from bird_nose_stimulus.stop_sampling import StopSampleGate


def test_gate_emits_once_after_dwell_and_rearms_after_motion():
    gate = StopSampleGate(0.05, 0.05, 0.5)

    assert not gate.update(0.0, 0.0, 1.0)
    assert gate.update(0.0, 0.0, 1.5)
    assert not gate.update(0.0, 0.0, 1.6)
    assert not gate.update(0.2, 0.0, 2.0)
    assert not gate.update(0.0, 0.0, 3.0)
    assert gate.update(0.0, 0.0, 3.5)


def test_gate_restarts_dwell_after_clock_reset():
    gate = StopSampleGate(0.05, 0.05, 0.5)
    assert not gate.update(0.0, 0.0, 5.0)
    assert not gate.update(0.0, 0.0, 0.1)
    assert gate.update(0.0, 0.0, 0.6)
