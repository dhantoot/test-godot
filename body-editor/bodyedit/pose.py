"""Lower raised (T-pose) arms of a rigged model into an A-pose for measuring.

Only used to measure: the file keeps its own rest pose.
"""
from __future__ import annotations

import numpy as np

from .measure import Frame


def _descendants(bones, root):
    kids = {i: [] for i in range(len(bones))}
    for i, b in enumerate(bones):
        if b.parent >= 0:
            kids[b.parent].append(i)
    out, stack = [], [root]
    while stack:
        i = stack.pop()
        out.append(i)
        stack.extend(kids[i])
    return out, kids


def arm_chains(scene, frame: Frame, heads=None):
    """[(root bone, chain bone indices, side -1/+1, direction vector)]"""
    res = []
    bones = scene.bones
    hd = [b.head for b in bones] if heads is None else heads
    for i, b in enumerate(bones):
        if not b.is_arm or (b.parent >= 0 and bones[b.parent].is_arm):
            continue
        chain, kids = _descendants(bones, i)
        if len(chain) < 2:
            continue
        # direction: to the furthest joint among the first two levels (the elbow)
        cand = kids[i] + [g for c in kids[i] for g in kids[c]]
        tip = max(cand, key=lambda j: np.linalg.norm(hd[j] - hd[i]))
        d = hd[tip] - hd[i]
        side = 1 if d @ frame.axis_vec("lat") > 0 else -1
        res.append((i, chain, side, d))
    return res


def arm_angle_from_down(d, frame):
    lat = d @ frame.axis_vec("lat")
    up = d @ frame.axis_vec("up")
    return float(np.degrees(np.arctan2(abs(lat), -up)))  # 0 = hanging down, 90 = T-pose


def needs_apose(scene, frame, limit=60.0):
    if not scene.has_skin:
        return False
    chains = arm_chains(scene, frame)
    return any(arm_angle_from_down(d, frame) > limit for _, _, _, d in chains)


def apose(scene, world, frame: Frame, angle=45.0, heads=None):
    """Return world positions with each arm turned down to `angle` degrees
    from vertical, around its shoulder joint, by linear blend skinning."""
    if not scene.has_skin:
        return world
    out = world.copy()
    dep = frame.axis_vec("depth")
    for root, chain, side, d in arm_chains(scene, frame, heads):
        cur = arm_angle_from_down(d, frame)
        delta = np.radians(cur - angle)
        if abs(delta) < 1e-4:
            continue
        # rotating about +depth turns +lat towards +up; the arm on the +lat side goes down with -delta
        theta = -delta * side
        r = _axis_rot(dep, theta)
        p0 = scene.bones[root].head if heads is None else heads[root]
        member = np.zeros(len(scene.bones) + 1)
        member[chain] = 1
        idx = np.where(scene.skin_idx < 0, len(scene.bones), scene.skin_idx)
        w = (scene.skin_w * member[idx]).sum(1)
        rotated = (world - p0) @ r.T + p0
        out += w[:, None] * (rotated - world)
    return out


def _axis_rot(axis, theta):
    axis = axis / np.linalg.norm(axis)
    x, y, z = axis
    c, s = np.cos(theta), np.sin(theta)
    cc = 1 - c
    return np.array([[c + x * x * cc, x * y * cc - z * s, x * z * cc + y * s],
                     [y * x * cc + z * s, c + y * y * cc, y * z * cc - x * s],
                     [z * x * cc - y * s, z * y * cc + x * s, c + z * z * cc]])
