"""P0.3 camera-frustum and effective observation coverage model.

All optical and physical values are simulation assumptions until calibrated.
Panel geometry is represented by a convex XY polygon at a declared surface height.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _area(poly):
    return abs(sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1]
                   for i in range(len(poly))) / 2) if len(poly) >= 3 else 0.0


def _inside(p, a, b, sign):
    return sign * _cross(a, b, p) >= -1e-9


def _intersection(p1, p2, a, b):
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    ex, ey = b[0] - a[0], b[1] - a[1]
    den = dx * ey - dy * ex
    if abs(den) < 1e-12:
        return list(p2)
    t = ((a[0] - p1[0]) * ey - (a[1] - p1[1]) * ex) / den
    return [p1[0] + t * dx, p1[1] + t * dy]


def convex_intersection(subject, clip):
    output = [list(p) for p in subject]
    sign = 1 if sum(_cross(clip[i], clip[(i + 1) % len(clip)], clip[(i + 2) % len(clip)])
                    for i in range(len(clip))) >= 0 else -1
    for i, a in enumerate(clip):
        b = clip[(i + 1) % len(clip)]
        if not output:
            break
        inp, output = output, []
        prev = inp[-1]
        for cur in inp:
            cur_in, prev_in = _inside(cur, a, b, sign), _inside(prev, a, b, sign)
            if cur_in != prev_in:
                output.append(_intersection(prev, cur, a, b))
            if cur_in:
                output.append(cur)
            prev = cur
    return output


@dataclass(frozen=True)
class CameraModel:
    horizontal_fov_deg: float
    vertical_fov_deg: float
    pixels_x: int
    gsd_cm_px: float
    max_view_angle_deg: float = 45.0
    calibrated: bool = False


@dataclass(frozen=True)
class CameraPose:
    x_m: float
    y_m: float
    height_above_surface_m: float
    yaw_deg: float = 0.0
    pitch_from_nadir_deg: float = 0.0
    roll_deg: float = 0.0


def _validate_camera_and_pose(camera: CameraModel, pose: CameraPose):
    if not 0 < float(camera.horizontal_fov_deg) < 180 or not 0 < float(camera.vertical_fov_deg) < 180:
        raise ValueError("camera FOV angles must be between 0 and 180 degrees")
    if not math.isfinite(float(camera.gsd_cm_px)) or float(camera.gsd_cm_px) <= 0:
        raise ValueError("camera gsd_cm_px must be finite and positive")
    if not math.isfinite(float(camera.max_view_angle_deg)) or not 0 <= float(camera.max_view_angle_deg) <= 90:
        raise ValueError("max_view_angle_deg must be finite and between 0 and 90")
    if isinstance(camera.pixels_x, bool) or not isinstance(camera.pixels_x, int) or camera.pixels_x <= 0:
        raise ValueError("camera pixels_x must be a positive integer")
    pose_values = (pose.x_m, pose.y_m, pose.height_above_surface_m, pose.yaw_deg,
                   pose.pitch_from_nadir_deg, pose.roll_deg)
    if not all(math.isfinite(float(value)) for value in pose_values):
        raise ValueError("camera pose values must be finite")
    if pose.height_above_surface_m <= 0:
        raise ValueError("height_above_surface_m must be positive")


def _validate_polygon(poly):
    if len(poly) < 3 or any(len(point) != 2 or not all(math.isfinite(float(v)) for v in point) for point in poly):
        raise ValueError("panel_polygon must contain at least three finite 2D points")
    if _area(poly) <= 1e-12:
        raise ValueError("panel_polygon must have positive area")


def frustum_ground_polygon(camera: CameraModel, pose: CameraPose):
    """Intersect four camera rays with the PV surface plane.

    Pitch is measured away from nadir. A ray that cannot meet the surface returns
    no polygon, which produces a safe missed-region result.
    """
    _validate_camera_and_pose(camera, pose)
    yaw, pitch, roll = map(math.radians, (pose.yaw_deg, pose.pitch_from_nadir_deg, pose.roll_deg))
    # Ground-forward, right and camera-up basis. Roll rotates right/up around view axis.
    forward = [math.sin(pitch) * math.cos(yaw), math.sin(pitch) * math.sin(yaw), -math.cos(pitch)]
    right = [-math.sin(yaw), math.cos(yaw), 0.0]
    up = [math.cos(pitch) * math.cos(yaw), math.cos(pitch) * math.sin(yaw), math.sin(pitch)]
    cr, sr = math.cos(roll), math.sin(roll)
    right2 = [cr * right[i] + sr * up[i] for i in range(3)]
    up2 = [-sr * right[i] + cr * up[i] for i in range(3)]
    tx, ty = math.tan(math.radians(camera.horizontal_fov_deg) / 2), math.tan(math.radians(camera.vertical_fov_deg) / 2)
    polygon = []
    for sx, sy in [(-1, -1), (1, -1), (1, 1), (-1, 1)]:
        ray = [forward[i] + sx * tx * right2[i] + sy * ty * up2[i] for i in range(3)]
        if ray[2] >= -1e-9:
            return []
        scale = -pose.height_above_surface_m / ray[2]
        polygon.append([pose.x_m + scale * ray[0], pose.y_m + scale * ray[1]])
    return polygon


def evaluate_coverage(panel_polygon, camera: CameraModel, pose: CameraPose, *, occluded_fraction=0.0):
    _validate_polygon(panel_polygon)
    _validate_camera_and_pose(camera, pose)
    if not math.isfinite(float(occluded_fraction)) or not 0 <= occluded_fraction <= 1:
        raise ValueError("occluded_fraction must be between 0 and 1")
    panel_area = _area(panel_polygon)
    frustum = frustum_ground_polygon(camera, pose)
    observed = _area(convex_intersection(panel_polygon, frustum)) if frustum else 0.0
    geometric = observed / panel_area if panel_area else 0.0
    angle = abs(float(pose.pitch_from_nadir_deg)) + abs(float(pose.roll_deg))
    quality = max(0.0, 1.0 - occluded_fraction)
    if camera.gsd_cm_px > 10.0:
        quality *= 10.0 / camera.gsd_cm_px
    if angle > camera.max_view_angle_deg:
        quality = 0.0
    effective = min(1.0, geometric * quality)
    overlap = max(0.0, observed - panel_area) / panel_area if panel_area else 0.0
    missed = 1.0 - effective
    return {"geometric_coverage": geometric, "effective_observation_coverage": effective,
            "overlap_rate": overlap, "missed_or_low_quality_zones": missed,
            "quality_factor": quality, "simulation_assumption": not camera.calibrated,
            "frustum_ground_polygon": frustum}
