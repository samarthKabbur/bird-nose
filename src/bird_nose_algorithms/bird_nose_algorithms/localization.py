"""Numerical bearing-intersection and motion-planning helpers."""
import math


def ls_fix(positions, bearings, sigma_rad):
    """Return a Huber-weighted bearing intersection and covariance matrix."""
    count = len(positions)
    if count < 2:
        return None, None
    if len(bearings) != count:
        raise ValueError('One bearing is required per robot position')
    if isinstance(sigma_rad, (int, float)):
        sigmas = [sigma_rad] * count
    else:
        sigmas = list(sigma_rad)
        if len(sigmas) != count:
            raise ValueError('One bearing standard deviation is required per observation')
    if any(not math.isfinite(sigma) or sigma <= 0.0 for sigma in sigmas):
        raise ValueError('Bearing standard deviations must be finite and positive')

    normals = [(-math.sin(angle), math.cos(angle)) for angle in bearings]
    constants = [
        normal[0] * position[0] + normal[1] * position[1]
        for normal, position in zip(normals, positions)
    ]
    weights = [1.0] * count
    estimate = (math.nan, math.nan)

    for _ in range(5):
        a_xx = sum(weight * normal[0] ** 2 for weight, normal in zip(weights, normals))
        a_xy = sum(weight * normal[0] * normal[1]
                   for weight, normal in zip(weights, normals))
        a_yy = sum(weight * normal[1] ** 2 for weight, normal in zip(weights, normals))
        determinant = a_xx * a_yy - a_xy * a_xy
        trace = a_xx + a_yy
        discriminant = math.sqrt(max(0.0, (a_xx - a_yy) ** 2 + 4.0 * a_xy ** 2))
        eigen_min = (trace - discriminant) / 2.0
        eigen_max = (trace + discriminant) / 2.0
        if eigen_max <= 0.0 or eigen_min / eigen_max < 0.01 or determinant <= 0.0:
            return None, None

        b_x = sum(weight * normal[0] * constant
                  for weight, normal, constant in zip(weights, normals, constants))
        b_y = sum(weight * normal[1] * constant
                  for weight, normal, constant in zip(weights, normals, constants))
        estimate = (
            (b_x * a_yy - b_y * a_xy) / determinant,
            (b_y * a_xx - b_x * a_xy) / determinant,
        )
        ranges = [max(math.hypot(px - estimate[0], py - estimate[1]), 1.0)
                  for px, py in positions]
        variances = [(distance * sigma) ** 2 for distance, sigma in zip(ranges, sigmas)]
        residuals = [
            abs(normal[0] * estimate[0] + normal[1] * estimate[1] - constant)
            for normal, constant in zip(normals, constants)
        ]
        z_scores = [residual / math.sqrt(variance)
                    for residual, variance in zip(residuals, variances)]
        weights = [
            min(1.0, 1.5 / max(z_score, 1e-12)) / variance
            for z_score, variance in zip(z_scores, variances)
        ]

    # Match the reference script: use inverse range-weighted variance here,
    # then inflate the covariance if the observations are inconsistent.
    c_xx = sum(normal[0] ** 2 / variance
               for normal, variance in zip(normals, variances))
    c_xy = sum(normal[0] * normal[1] / variance
               for normal, variance in zip(normals, variances))
    c_yy = sum(normal[1] ** 2 / variance
               for normal, variance in zip(normals, variances))
    covariance_det = c_xx * c_yy - c_xy * c_xy
    if covariance_det <= 0.0:
        return None, None

    covariance = (
        (c_yy / covariance_det, -c_xy / covariance_det),
        (-c_xy / covariance_det, c_xx / covariance_det),
    )
    residual_sum = sum(score * score for score in z_scores)
    scale = max(1.0, math.sqrt(residual_sum / max(count - 2, 1)))
    covariance = tuple(tuple(value * scale ** 2 for value in row)
                       for row in covariance)
    return estimate, covariance


def fix_spread(estimate, covariance):
    """Return the largest one-sigma radius, or infinity for an invalid fix."""
    if estimate is None or covariance is None:
        return math.inf
    a, b = covariance[0]
    _, d = covariance[1]
    discriminant = math.sqrt(max(0.0, (a - d) ** 2 + 4.0 * b ** 2))
    largest_eigenvalue = (a + d + discriminant) / 2.0
    return math.sqrt(max(0.0, largest_eigenvalue))


def ellipse_points(center, covariance, sigma=2.0, samples=60):
    """Return points along a covariance ellipse for a visualization marker."""
    a, b = covariance[0]
    _, d = covariance[1]
    angle = 0.5 * math.atan2(2.0 * b, a - d)
    discriminant = math.sqrt(max(0.0, (a - d) ** 2 + 4.0 * b ** 2))
    major = max(0.0, (a + d + discriminant) / 2.0)
    minor = max(0.0, (a + d - discriminant) / 2.0)
    major_axis = (math.cos(angle), math.sin(angle))
    minor_axis = (-major_axis[1], major_axis[0])
    return [
        (
            center[0] + sigma * math.sqrt(major) * math.cos(t) * major_axis[0]
            + sigma * math.sqrt(minor) * math.sin(t) * minor_axis[0],
            center[1] + sigma * math.sqrt(major) * math.cos(t) * major_axis[1]
            + sigma * math.sqrt(minor) * math.sin(t) * minor_axis[1],
        )
        for t in (2.0 * math.pi * index / (samples - 1) for index in range(samples))
    ]


def plan_move(position, estimate, spread, last_bearing, listen_number,
              max_step=15.0, min_step=1.0, gain=0.6, lateral=2.0,
              limit=(-10.0, 130.0)):
    """Select the next stop using the reference planner's movement rules."""
    if estimate is None or not math.isfinite(spread) or spread > max_step:
        next_position = (
            position[0] + max_step * math.cos(last_bearing),
            position[1] + max_step * math.sin(last_bearing),
        )
    else:
        dx = estimate[0] - position[0]
        dy = estimate[1] - position[1]
        distance = math.hypot(dx, dy)
        if distance == 0.0:
            next_position = position
        else:
            unit = (dx / distance, dy / distance)
            step = min(distance, max_step, max(min_step, gain * distance))
            next_position = (
                position[0] + step * unit[0],
                position[1] + step * unit[1],
            )
            if distance < 10.0:
                side = lateral * (-1) ** listen_number
                next_position = (
                    next_position[0] - side * unit[1],
                    next_position[1] + side * unit[0],
                )
    return tuple(max(limit[0], min(limit[1], coordinate)) for coordinate in next_position)
