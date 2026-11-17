"""Identify one synthetic listen sample after each robot stop."""


class StopSampleGate:
    """Emit one sample after odometry stays within stationary speed limits."""

    def __init__(self, linear_threshold, angular_threshold, dwell_s):
        self._linear_threshold = linear_threshold
        self._angular_threshold = angular_threshold
        self._dwell_s = dwell_s
        self._stationary_since = None
        self._sample_emitted = False

    def update(self, linear_speed, angular_speed, time_s):
        """Return true once per stationary interval after its dwell time."""
        stationary = (
            linear_speed <= self._linear_threshold
            and abs(angular_speed) <= self._angular_threshold
        )
        if not stationary:
            self._stationary_since = None
            self._sample_emitted = False
            return False
        if self._stationary_since is None or time_s < self._stationary_since:
            self._stationary_since = time_s
            self._sample_emitted = False
        if not self._sample_emitted and time_s - self._stationary_since >= self._dwell_s:
            self._sample_emitted = True
            return True
        return False
