"""A simple synthetic A-pose humanoid (metres, Y up, facing +Z) for tests."""
from __future__ import annotations

import numpy as np


def _tube(path, radii, depth_ratio=0.75, seg=24):
    """Closed tube along a polyline. radii: (half width, half depth) per point."""
    path = np.asarray(path, float)
    verts, faces = [], []
    n = len(path)
    for i in range(n):
        d = path[min(i + 1, n - 1)] - path[max(i - 1, 0)]
        d /= np.linalg.norm(d)
        # sideways axis in the front plane, depth axis = +Z
        side = np.cross(d, [0, 0, 1.0])
        if np.linalg.norm(side) < 1e-6:
            side = np.array([1.0, 0, 0])
        side /= np.linalg.norm(side)
        dep = np.cross(side, d)
        rw, rd = radii[i]
        for k in range(seg):
            a = 2 * np.pi * k / seg
            verts.append(path[i] + side * rw * np.cos(a) + dep * rd * np.sin(a))
    for i in range(n - 1):
        for k in range(seg):
            a, b = i * seg + k, i * seg + (k + 1) % seg
            c, e = a + seg, b + seg
            faces += [(a, b, e), (a, e, c)]
    # caps
    for i, flip in ((0, True), (n - 1, False)):
        centre = len(verts)
        verts.append(path[i])
        for k in range(seg):
            a, b = i * seg + k, i * seg + (k + 1) % seg
            faces.append((centre, b, a) if flip else (centre, a, b))
    return np.array(verts), np.array(faces)


def humanoid(height=1.75, hip_scale=1.0):
    H = height
    parts = []

    def y(pct):  # % from the head top
        return H * (1 - pct / 100.0)

    # torso: neck base down to the crotch, half widths in px of a 2045 px figure
    prof = [(16, 60), (18.5, 170), (24.5, 150), (29, 140), (33, 125), (37.3, 135), (40, 165 * hip_scale),
            (44, 185 * hip_scale), (47, 200 * hip_scale), (50.5, 205 * hip_scale), (53, 150)]
    path = [[0, y(p), 0] for p, _ in prof]
    rad = [(w / 2045 * H, w / 2045 * H * 0.7) for _, w in prof]
    parts.append(_tube(path, rad))
    # neck and head
    parts.append(_tube([[0, y(17), 0], [0, y(11), 0]], [(0.025 * H, 0.025 * H)] * 2))
    hp = np.linspace(0.5, 12.5, 9)
    hw = 0.045 * H * np.sin(np.linspace(0.25, np.pi - 0.25, 9))
    parts.append(_tube([[0, y(p), 0] for p in hp], [(w, w * 1.1) for w in hw]))
    for side in (-1, 1):
        lx = side * 0.05 * H
        lp = [(51, 95), (53.5, 95), (58, 85), (62, 75), (69.5, 70), (73, 68), (78, 70), (83, 52), (91.5, 33),
              (96, 33)]
        parts.append(_tube([[lx, y(p), 0] for p, _ in lp],
                           [(w / 2045 * H, w / 2045 * H) for _, w in lp]))
        # foot
        parts.append(_tube([[lx, y(98), -0.02 * H], [lx, y(98.5), 0.1 * H]],
                           [(0.028 * H, 0.016 * H), (0.03 * H, 0.012 * H)]))
        # arm hanging at 45 degrees from the shoulder
        sh = np.array([side * 0.10 * H, y(19.5), 0])
        d = np.array([side * np.sin(np.radians(40)), -np.cos(np.radians(40)), 0])
        ap = [sh + d * L for L in np.linspace(0, 0.42 * H, 8)]
        parts.append(_tube(ap, [(0.03 * H - 0.012 * H * t, 0.028 * H - 0.01 * H * t)
                                for t in np.linspace(0, 1, 8)]))
    verts, faces, off = [], [], 0
    for v, f in parts:
        verts.append(v)
        faces.append(f + off)
        off += len(v)
    return np.concatenate(verts), np.concatenate(faces)


def write_humanoid_obj(path, **kw):
    v, f = humanoid(**kw)
    with open(path, "w") as fh:
        fh.write("# synthetic test humanoid\n")
        for p in v:
            fh.write("v %.6f %.6f %.6f\n" % tuple(p))
        for t in f:
            fh.write("f %d %d %d\n" % tuple(t + 1))
    return path
