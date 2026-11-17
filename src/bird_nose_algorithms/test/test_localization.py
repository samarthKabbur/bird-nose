import math

from bird_nose_algorithms.localization import (
    ellipse_points,
    fix_spread,
    ls_fix,
    plan_move,
)


def test_ls_fix_recovers_intersection_from_multiple_bearings():
    source = (85.0, 90.0)
    positions = [(10.0, 10.0), (40.0, 10.0), (55.0, 60.0), (20.0, 75.0)]
    bearings = [math.atan2(source[1] - y, source[0] - x) for x, y in positions]

    estimate, covariance = ls_fix(positions, bearings, math.radians(2.5))

    assert math.dist(estimate, source) < 1e-8
    assert covariance[0][0] > 0.0
    assert covariance[1][1] > 0.0
    assert fix_spread(estimate, covariance) > 0.0


def test_ls_fix_rejects_nearly_parallel_bearing_lines():
    positions = [(0.0, 0.0), (10.0, 0.0), (20.0, 0.0)]
    bearings = [0.2, 0.201, 0.199]

    estimate, covariance = ls_fix(positions, bearings, math.radians(2.5))

    assert estimate is None
    assert covariance is None
    assert math.isinf(fix_spread(estimate, covariance))


def test_ls_fix_uses_each_observation_standard_deviation():
    source = (85.0, 90.0)
    positions = [(10.0, 10.0), (40.0, 10.0), (55.0, 60.0), (20.0, 75.0)]
    bearings = [math.atan2(source[1] - y, source[0] - x) for x, y in positions]
    sigmas = [math.radians(2.5)] * len(positions)

    estimate, covariance = ls_fix(positions, bearings, sigmas)
    _, wider_covariance = ls_fix(positions, bearings, [2.0 * sigma for sigma in sigmas])

    assert math.dist(estimate, source) < 1e-8
    assert math.isclose(fix_spread(estimate, wider_covariance),
                        2.0 * fix_spread(estimate, covariance))


def test_ellipse_has_closed_two_sigma_boundary():
    points = ellipse_points((1.0, 2.0), ((4.0, 0.0), (0.0, 1.0)))

    assert len(points) == 60
    assert math.dist(points[0], points[-1]) < 1e-8
    assert math.isclose(points[0][0], 5.0)


def test_plan_move_uses_last_bearing_without_a_fix():
    target = plan_move((10.0, 10.0), None, math.inf, 0.0, 1)

    assert target == (25.0, 10.0)


def test_plan_move_uses_gain_and_lateral_offset_near_fix():
    target = plan_move(
        (0.0, 0.0), (5.0, 0.0), 0.5, 0.0, 2,
        max_step=15.0, min_step=1.0, gain=0.6, lateral=2.0,
    )

    assert target == (3.0, 2.0)
