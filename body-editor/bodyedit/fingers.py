"""Finger joints from the hand's shape, with a template fallback.

Works in the model's own axes. The hand is cut into thin slices across its
length; where the slices break into four separate pieces, the fingers have
split apart, and each piece is followed out to its tip. If they never split
(a "mitten" hand, common in generated models), the fingers are laid out from
Mixamo's hand proportions across the hand's width instead, and the caller is
told so.
"""
from __future__ import annotations

import numpy as np

from . import logs
from .mixamo_skeleton import FINGERS, OFFSET, align

HAND_TO_MIDDLE_TIP = float(np.linalg.norm(OFFSET["LeftHandMiddle1"]) + sum(
    np.linalg.norm(OFFSET[f"LeftHandMiddle{k}"]) for k in (2, 3, 4)))


def _template(side_name, hand, rot, scale):
    """Template finger joints: rot maps Mixamo axes to world for this hand."""
    out = {}
    for f in FINGERS:
        p = hand.copy()
        for k in (1, 2, 3, 4):
            n = f"LeftHand{f}{k}"
            off = OFFSET[n].copy()
            if side_name == "Right":
                off[0] = -off[0]
            p = p + rot @ (off * scale)
            out[f"{side_name}Hand{f}{k}"] = p.copy()
    return out


def _clusters(vals, gap):
    """1D clusters of sorted values split where neighbours are > gap apart."""
    if len(vals) == 0:
        return []
    s = np.sort(vals)
    cuts = np.nonzero(np.diff(s) > gap)[0]
    starts = np.concatenate([[0], cuts + 1])
    ends = np.concatenate([cuts, [len(s) - 1]])
    return [(s[a], s[b], b - a + 1) for a, b in zip(starts, ends)]


def place(verts, hand_sel, hand, arm_dir, basis, side_name, body_height):
    """verts: (N,3) model coords. hand_sel: bool mask of this side's arm/hand
    vertices. hand: wrist joint. arm_dir: unit vector along the forearm.
    basis: Mixamo axes (columns) in model coords.

    Returns (joints dict, labels (N,) with -1 or finger index 0..4 (thumb=0),
    info dict)."""
    labels = -np.ones(len(verts), dtype=np.int64)
    canon = np.array([1.0, 0, 0]) if side_name == "Left" else np.array([-1.0, 0, 0])
    sel_idx = np.nonzero(hand_sel)[0]
    rel_all = verts[sel_idx] - hand
    along_all = rel_all @ arm_dir
    in_hand = along_all > -0.01 * body_height
    hidx = sel_idx[in_hand]
    info = {"mode": "template", "fingers_found": 0, "thumb": "template"}
    rot = align(basis @ canon, arm_dir) @ basis
    est_len = 0.13 * body_height
    if len(hidx) < 40:
        info["reason"] = "too few hand vertices"
        return _template(side_name, hand, rot, est_len / HAND_TO_MIDDLE_TIP), labels, info
    hv = verts[hidx]
    rel = hv - hand
    along = rel @ arm_dir
    Lh = float(np.percentile(along, 99.7))
    if not np.isfinite(Lh) or Lh < 0.03 * body_height:
        info["reason"] = "hand too short"
        return _template(side_name, hand, rot, est_len / HAND_TO_MIDDLE_TIP), labels, info
    # turn the template around the forearm so its width matches the hand's
    perp = rel - np.outer(along, arm_dir)
    band = (along > 0.5 * Lh) & (along < 0.85 * Lh)
    if band.sum() > 20:
        q = perp[band] - perp[band].mean(0)
        evals, evecs = np.linalg.eigh(q.T @ q)
        w_pca = evecs[:, -1]
        if evals[-1] > 2.0 * max(evals[-2], 1e-12):
            w_t = rot @ np.array([0, 0, 1.0])
            w_t = w_t - (w_t @ arm_dir) * arm_dir
            if np.linalg.norm(w_t) > 1e-6:
                if w_pca @ w_t < 0:
                    w_pca = -w_pca
                rot = align(w_t / np.linalg.norm(w_t), w_pca) @ rot
    scale = Lh / HAND_TO_MIDDLE_TIP
    joints = _template(side_name, hand, rot, scale)
    w_dir = rot @ np.array([0, 0, 1.0])      # index side (front)
    n_dir = rot @ np.array([0, 1.0, 0])      # back of the hand
    across = rel @ w_dir
    normal = rel @ n_dir

    # find where the fingers split apart
    gap = 0.03 * Lh
    slab = 0.025 * Lh
    split = None
    for s in np.linspace(0.45, 0.92, 48):
        m = np.abs(along - s * Lh) < slab
        if m.sum() < 8:
            continue
        cl = [c for c in _clusters(across[m], gap) if c[2] >= 3]
        if len(cl) >= 4:
            split = s
            break
    if split is None:
        info["reason"] = "fingers are joined (mitten hand)"
        logs.log.warning("%s hand: the fingers don't separate in the mesh; finger joints follow the "
                         "Mixamo template across the hand", side_name)
        return joints, labels, info

    # follow each finger from the split to its tip
    m = np.abs(along - split * Lh) < slab
    cl = sorted([c for c in _clusters(across[m], gap) if c[2] >= 3], key=lambda c: -(c[0] + c[1]))
    if len(cl) > 4:
        # an extra piece on the index side, low on the palm side, is the thumb tip: drop it
        cl = sorted(cl, key=lambda c: -(c[0] + c[1]))
        centres = []
        for c0, c1, _ in cl:
            mm = m & (across >= c0) & (across <= c1)
            centres.append(normal[mm].mean())
        if len(cl) == 5 and centres[0] < np.mean(centres[1:]) - 0.03 * Lh:
            cl = cl[1:]
        else:
            cl = cl[:4]
    found = 0
    for fi, (c0, c1, _) in enumerate(cl[:4]):
        fname = FINGERS[fi + 1]
        centre = 0.5 * (c0 + c1)
        width = max(c1 - c0, 0.02 * Lh)
        path = []
        members = np.zeros(len(hv), bool)
        for s in np.arange(split, 1.06, 0.02):
            ms = np.abs(along - s * Lh) < slab
            if ms.sum() < 2:
                break
            cls = [c for c in _clusters(across[ms], gap) if c[2] >= 2]
            if not cls:
                break
            best = min(cls, key=lambda c: abs(0.5 * (c[0] + c[1]) - centre))
            if abs(0.5 * (best[0] + best[1]) - centre) > 1.2 * width:
                break
            mm = ms & (across >= best[0] - 1e-9) & (across <= best[1] + 1e-9)
            members |= mm
            path.append(hv[mm].mean(0))
            centre = 0.5 * (best[0] + best[1])
        if len(path) < 3:
            continue
        found += 1
        fv = hv[members]
        tip = fv[np.argmax((fv - hand) @ arm_dir)]
        base_off = joints[f"{side_name}Hand{fname}1"]
        # knuckle: on the line from the split back towards the wrist, at the template's depth along the hand
        first = path[0]
        k_along = (base_off - hand) @ arm_dir
        back = first - arm_dir * (((first - hand) @ arm_dir) - k_along)
        pts = [back] + path + [tip]
        seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
        cum = np.concatenate([[0], np.cumsum(seg)])
        total = cum[-1]

        def at(frac):
            d = frac * total
            i = int(np.clip(np.searchsorted(cum, d) - 1, 0, len(seg) - 1))
            t = (d - cum[i]) / max(seg[i], 1e-12)
            return pts[i] + t * (pts[i + 1] - pts[i])

        joints[f"{side_name}Hand{fname}1"] = back
        joints[f"{side_name}Hand{fname}2"] = at(0.336)
        joints[f"{side_name}Hand{fname}3"] = at(0.658)
        joints[f"{side_name}Hand{fname}4"] = tip
        labels[hidx[members]] = fi + 1
    info["fingers_found"] = found
    if found < 4:
        # half a detection mixes up which finger is which: use the template for all four
        logs.log.warning("%s hand: only %d of 4 fingers could be followed; using the Mixamo template",
                         side_name, found)
        joints = _template(side_name, hand, rot, scale)
        labels[:] = -1
        info["mode"] = "template"
        info["reason"] = f"only {found} of 4 fingers separate"
    else:
        info["mode"] = "detected"

    # thumb: the hand vertex reaching furthest along the template thumb, not on a finger
    t1 = joints[f"{side_name}HandThumb1"]
    t4 = joints[f"{side_name}HandThumb4"]
    dt = (t4 - t1) / max(np.linalg.norm(t4 - t1), 1e-12)
    free = labels[hidx] < 0
    cand = free & (along < split * Lh + 0.05 * Lh) & (across > np.percentile(across, 40))
    if cand.sum() > 10:
        reach = (hv - t1) @ dt
        r = np.where(cand, reach, -np.inf)
        k = int(np.argmax(r))
        tip = hv[k]
        if r[k] > 0.25 * Lh:
            line_d = np.linalg.norm(np.cross(hv - t1, dt), axis=1)
            thumb_m = cand & (reach > 0.05 * Lh) & (line_d < 0.12 * Lh)
            pts = [t1, tip]
            for frac, name in ((0.36, "Thumb2"), (0.68, "Thumb3")):
                p = t1 + frac * (tip - t1)
                near = thumb_m & (np.linalg.norm(hv - p, axis=1) < 0.08 * Lh)
                joints[f"{side_name}Hand{name}"] = hv[near].mean(0) if near.sum() >= 3 else p
            joints[f"{side_name}HandThumb4"] = tip
            labels[hidx[thumb_m]] = 0
            info["thumb"] = "detected"
            del pts
    logs.log.info("%s hand: fingers %s (%d of 4 found), thumb %s", side_name, info["mode"], found, info["thumb"])
    return joints, labels, info
