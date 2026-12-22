"""Mixamo's Standard skeleton (65 bones): names, hierarchy, and the T-pose
offsets of a typical Mixamo character (cm, Y up, facing +Z, its left = +X).

Mixamo rigs keep every joint's rest rotation at zero in T-pose, so a bone's
own axes line up with the world. An animation's rotation keys are then
relative to those axes. To play Mixamo animations directly on a rig in any
rest pose, each joint gets the rotation that turns its T-pose direction into
its actual direction (see `orient`).
"""
from __future__ import annotations

import numpy as np

P = "mixamorig:"

# (name, parent, offset from the parent in the T-pose, left side; right mirrors X)
_LEFT_ARM = [
    ("LeftShoulder", "Spine2", (6.11, 9.11, 0.71)),
    ("LeftArm", "LeftShoulder", (12.66, -0.27, -2.60)),
    ("LeftForeArm", "LeftArm", (27.40, 0.0, 0.0)),
    ("LeftHand", "LeftForeArm", (27.61, 0.0, 0.0)),
    ("LeftHandThumb1", "LeftHand", (3.79, -2.17, 3.00)),
    ("LeftHandThumb2", "LeftHandThumb1", (3.68, -2.12, 2.12)),
    ("LeftHandThumb3", "LeftHandThumb2", (3.39, -1.96, 1.96)),
    ("LeftHandThumb4", "LeftHandThumb3", (2.68, -1.55, 1.55)),
    ("LeftHandIndex1", "LeftHand", (12.27, -0.23, 2.82)),
    ("LeftHandIndex2", "LeftHandIndex1", (3.89, 0.0, 0.0)),
    ("LeftHandIndex3", "LeftHandIndex2", (3.42, 0.0, 0.0)),
    ("LeftHandIndex4", "LeftHandIndex3", (3.08, 0.0, 0.0)),
    ("LeftHandMiddle1", "LeftHand", (12.78, 0.0, 0.0)),
    ("LeftHandMiddle2", "LeftHandMiddle1", (3.61, 0.0, 0.0)),
    ("LeftHandMiddle3", "LeftHandMiddle2", (3.46, 0.0, 0.0)),
    ("LeftHandMiddle4", "LeftHandMiddle3", (3.68, 0.0, 0.0)),
    ("LeftHandRing1", "LeftHand", (12.15, 0.01, -2.22)),
    ("LeftHandRing2", "LeftHandRing1", (3.60, 0.0, 0.0)),
    ("LeftHandRing3", "LeftHandRing2", (3.31, 0.0, 0.0)),
    ("LeftHandRing4", "LeftHandRing3", (3.66, 0.0, 0.0)),
    ("LeftHandPinky1", "LeftHand", (10.91, -0.23, -4.73)),
    ("LeftHandPinky2", "LeftHandPinky1", (4.14, 0.0, 0.0)),
    ("LeftHandPinky3", "LeftHandPinky2", (2.59, 0.0, 0.0)),
    ("LeftHandPinky4", "LeftHandPinky3", (2.92, 0.0, 0.0)),
]
_LEFT_LEG = [
    ("LeftUpLeg", "Hips", (9.12, -6.66, -0.06)),
    ("LeftLeg", "LeftUpLeg", (0.24, -40.60, -0.52)),
    ("LeftFoot", "LeftLeg", (-0.24, -42.05, -2.06)),
    ("LeftToeBase", "LeftFoot", (0.37, -10.49, 12.64)),
    ("LeftToe_End", "LeftToeBase", (0.0, 0.0, 9.99)),
]
_SPINE = [
    ("Hips", None, (0.0, 99.67, 0.25)),
    ("Spine", "Hips", (0.0, 9.92, -1.23)),
    ("Spine1", "Spine", (0.0, 11.65, -1.42)),
    ("Spine2", "Spine1", (0.0, 13.36, -1.63)),
    ("Neck", "Spine2", (0.0, 15.03, 0.79)),
    ("Head", "Neck", (0.0, 10.32, 3.14)),
    ("HeadTop_End", "Head", (0.0, 18.47, 6.64)),
]


def _mirror(entries):
    out = []
    for n, p, (x, y, z) in entries:
        out.append((n.replace("Left", "Right"), p.replace("Left", "Right") if p else p, (-x, y, z)))
    return out


BONES = _SPINE + _LEFT_ARM + _mirror(_LEFT_ARM) + _LEFT_LEG + _mirror(_LEFT_LEG)
NAMES = [b[0] for b in BONES]
PARENT = {b[0]: b[1] for b in BONES}
OFFSET = {b[0]: np.array(b[2], float) for b in BONES}
LEAVES = {n for n in NAMES if n.endswith(("_End", "4"))}

# the child that sets each bone's direction
MAIN_CHILD = {
    "Hips": "Spine", "Spine": "Spine1", "Spine1": "Spine2", "Spine2": "Neck", "Neck": "Head",
    "Head": "HeadTop_End",
}
for side in ("Left", "Right"):
    MAIN_CHILD.update({
        side + "Shoulder": side + "Arm", side + "Arm": side + "ForeArm", side + "ForeArm": side + "Hand",
        side + "Hand": side + "HandMiddle1", side + "UpLeg": side + "Leg", side + "Leg": side + "Foot",
        side + "Foot": side + "ToeBase", side + "ToeBase": side + "Toe_End",
    })
    for f in ("Thumb", "Index", "Middle", "Ring", "Pinky"):
        for k in (1, 2, 3):
            MAIN_CHILD[f"{side}Hand{f}{k}"] = f"{side}Hand{f}{k + 1}"

FINGERS = ("Thumb", "Index", "Middle", "Ring", "Pinky")
assert len(NAMES) == 65


def tpose_positions():
    pos = {}
    for n in NAMES:
        p = PARENT[n]
        pos[n] = OFFSET[n] + (pos[p] if p else 0)
    return pos


def canonical_dir(name):
    """Direction of the bone in Mixamo's T-pose (Mixamo axes)."""
    c = MAIN_CHILD.get(name)
    d = OFFSET[c] if c else OFFSET[name]
    return d / np.linalg.norm(d)


def align(a, b):
    """The smallest rotation turning unit vector a into unit vector b."""
    a = a / np.linalg.norm(a)
    b = b / np.linalg.norm(b)
    v = np.cross(a, b)
    c = float(a @ b)
    s = np.linalg.norm(v)
    if s < 1e-9:
        if c > 0:
            return np.eye(3)
        # opposite: turn 180 degrees around any axis at right angles to a
        perp = np.cross(a, [1.0, 0, 0])
        if np.linalg.norm(perp) < 1e-6:
            perp = np.cross(a, [0, 1.0, 0])
        perp /= np.linalg.norm(perp)
        return 2 * np.outer(perp, perp) - np.eye(3)
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k * ((1 - c) / s**2)


def orient(names, parents, joints, basis):
    """Global rest rotation of every joint (world), Mixamo style.

    basis: 3x3 whose columns are Mixamo's X (character's left), Y (up) and
    Z (front) in world coordinates.

    Mixamo animations store absolute local rotations that assume every bone
    is unrotated in T-pose. So every joint keeps the basis (local rotation
    0) and the bone offsets go into the translations, as in Mixamo's own
    rigs. Only the arms are different: when the model is in A-pose, the arm
    gets the rotation from T-pose to the model's pose, and the bones below
    it keep T-pose offsets, so an animation lifts the arm to where Mixamo
    expects it."""
    idx = {n.split(":")[-1]: i for i, n in enumerate(names)}
    rots = np.array([basis.copy() for _ in names])
    children = {}
    for i, p in enumerate(parents):
        children.setdefault(p, []).append(i)
    for short in ("LeftArm", "RightArm"):
        c = MAIN_CHILD.get(short)
        if short not in idx or c not in idx:
            continue
        i = idx[short]
        d = joints[idx[c]] - joints[i]
        if np.linalg.norm(d) < 1e-9:
            continue
        r = align(basis @ canonical_dir(short), d) @ basis
        stack = [i]
        while stack:
            k = stack.pop()
            rots[k] = r
            stack.extend(children.get(k, []))
    return rots


def euler_xyz(r):
    """Degrees (X, Y, Z) for FBX rotation order XYZ, where R = Rz @ Ry @ Rx."""
    sy = -r[2, 0]
    sy = max(-1.0, min(1.0, sy))
    y = np.arcsin(sy)
    if abs(np.cos(y)) > 1e-6:
        x = np.arctan2(r[2, 1], r[2, 2])
        z = np.arctan2(r[1, 0], r[0, 0])
    else:
        x = np.arctan2(-r[1, 2], r[1, 1])
        z = 0.0
    return np.degrees([x, y, z])
