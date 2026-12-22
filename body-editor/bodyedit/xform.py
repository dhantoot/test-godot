"""4x4 matrix helpers that follow FBX transform rules (column vectors)."""
from __future__ import annotations

import numpy as np


def translate(t):
    m = np.eye(4)
    m[:3, 3] = t
    return m


def scale(s):
    m = np.eye(4)
    m[0, 0], m[1, 1], m[2, 2] = s
    return m


def _rx(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def _ry(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def _rz(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


# FBX EFbxRotationOrder: the first letter is applied first.
_ORDERS = {0: "XYZ", 1: "XZY", 2: "YZX", 3: "YXZ", 4: "ZXY", 5: "ZYX", 6: "XYZ"}


def euler(deg, order=0):
    rad = np.radians(np.asarray(deg, dtype=float))
    mats = {"X": _rx(rad[0]), "Y": _ry(rad[1]), "Z": _rz(rad[2])}
    seq = _ORDERS.get(int(order), "XYZ")
    r = np.eye(3)
    for axis in seq:  # first applied first => left-multiply
        r = mats[axis] @ r
    m = np.eye(4)
    m[:3, :3] = r
    return m


def fbx_local(t=(0, 0, 0), r=(0, 0, 0), s=(1, 1, 1), order=0, pre=(0, 0, 0), post=(0, 0, 0),
              roff=(0, 0, 0), rpiv=(0, 0, 0), soff=(0, 0, 0), spiv=(0, 0, 0)):
    """FBX local matrix: T Roff Rp Rpre R Rpost^-1 Rp^-1 Soff Sp S Sp^-1."""
    rp = translate(rpiv)
    sp = translate(spiv)
    rpost = euler(post, 0)
    return (translate(t) @ translate(roff) @ rp @ euler(pre, 0) @ euler(r, order) @ np.linalg.inv(rpost)
            @ np.linalg.inv(rp) @ translate(soff) @ sp @ scale(s) @ np.linalg.inv(sp))


def apply(m, pts):
    pts = np.asarray(pts, dtype=np.float64)
    return pts @ m[:3, :3].T + m[:3, 3]


def to_fbx_array(m):
    """FBX stores matrices column-major (translation in the last 4 values)."""
    return np.asarray(m, dtype=np.float64).T.reshape(16)


def from_fbx_array(a):
    return np.asarray(a, dtype=np.float64).reshape(4, 4).T
