"""Basic auto-rig for a humanoid with no skeleton (optional fallback).

Joints are placed from the silhouette landmarks the measuring step already
finds (crotch, armpits, neck, leg centre lines, arm direction). Weights come
from the distance to each bone, limited to the body part the vertex belongs
to, then smoothed over the mesh so joints bend softly. Bone names follow
Mixamo's, so Godot's and Unity's humanoid mapping picks them up.
"""
from __future__ import annotations

import os
import random
from dataclasses import dataclass

import numpy as np

from . import fbx_io, xform
from .bands import REF_HEIGHT
from .fbx_io import FBXArray, Node, Prop, add, arr
from .measure import runs

P = "mixamorig:"


@dataclass
class Rig:
    names: list
    parents: list
    joints: np.ndarray       # (J,3) world
    leaf: list               # True for end joints (no skin)
    is_arm: list
    idx: np.ndarray          # (N,4)
    w: np.ndarray            # (N,4)
    basis: np.ndarray | None = None   # Mixamo axes (columns) in world coordinates
    notes: list | None = None         # things the user should know (e.g. mitten hands)

    def rotations(self, joints=None):
        from .mixamo_skeleton import orient
        return orient(self.names, self.parents, self.joints if joints is None else joints, self.basis)


def _mirror_share(x, u, z, cx, H, tol=0.003):
    """Fraction of vertices that have a mirror image across the centre line."""
    try:
        from scipy.spatial import cKDTree
    except Exception:          # pragma: no cover
        return 0.0
    P = np.stack([x - cx, u, z], 1)
    step = max(1, len(P) // 20000)
    Q = P[::step] * np.array([-1.0, 1.0, 1.0])
    d, _ = cKDTree(P).query(Q, distance_upper_bound=tol * H)
    return float(np.isfinite(d).mean())


def _hand_score(J, side, info):
    """How believable a hand's finger joints are: found in the mesh beats the template,
    and every finger should run outward from the wrist without folding back on itself."""
    from .mixamo_skeleton import FINGERS
    hand = J[side + "Hand"][1]
    fore = J[side + "ForeArm"][1]
    d = hand - fore
    d = d / max(np.linalg.norm(d), 1e-12)
    score = 0.0
    if info.get("mode") == "detected":
        score += 4
    score += 0.5 * info.get("fingers_found", 0)
    if info.get("thumb") == "detected":
        score += 1
    for f in FINGERS:
        pts = [hand] + [J[f"{side}Hand{f}{k}"][1] for k in (1, 2, 3, 4)]
        seg = np.diff(np.array(pts), axis=0)
        ln = np.linalg.norm(seg, axis=1)
        if (ln[1:] < 1e-9).any():
            score -= 3
            continue
        u_ = seg[1:] / ln[1:, None]
        bends = (u_[1:] * u_[:-1]).sum(1)
        score -= 2 * float((bends < 0.3).sum())            # a finger joint folding back
        if f != "Thumb" and (seg[1:] @ d < 0).any():
            score -= 2                                    # a finger pointing back up the arm
    return score


def _match_hands(J, finger_info, hand_labels, cx, H):
    """When the arms are posed alike, both hands get the same finger layout: the better
    hand's fingers, mirrored onto the other hand (turned to its forearm), so one badly
    read hand doesn't end up with tangled finger bones."""
    from .mixamo_skeleton import FINGERS, align
    if not all(k in J for k in ("LeftHand", "RightHand", "LeftForeArm", "RightForeArm")):
        return hand_labels
    mir = np.array([-1.0, 1.0, 1.0])

    def m(p):
        return (p - np.array([cx, 0, 0])) * mir + np.array([cx, 0, 0])
    lh, rh = J["LeftHand"][1], J["RightHand"][1]
    if np.linalg.norm(lh - m(rh)) > 0.04 * H:
        return hand_labels            # the arms are posed differently: keep each hand as found
    sl = _hand_score(J, "Left", finger_info.get("Left", {}))
    sr = _hand_score(J, "Right", finger_info.get("Right", {}))
    if abs(sl - sr) < 1e-9:
        return hand_labels
    good, bad = ("Left", "Right") if sl > sr else ("Right", "Left")
    gh, bh = J[good + "Hand"][1], J[bad + "Hand"][1]
    gd = m(gh) - m(J[good + "ForeArm"][1])
    bd = bh - J[bad + "ForeArm"][1]
    rot = align(gd / max(np.linalg.norm(gd), 1e-12), bd / max(np.linalg.norm(bd), 1e-12))
    for f in FINGERS:
        for k in (1, 2, 3, 4):
            off = m(J[f"{good}Hand{f}{k}"][1]) - m(gh)
            J[f"{bad}Hand{f}{k}"][1][:] = bh + rot @ off
    finger_info[bad] = dict(finger_info.get(bad, {}), mode="mirrored", from_hand=good)
    from . import logs
    logs.log.info("Auto-rig: the %s hand's fingers read better (score %.1f vs %.1f); mirrored them onto the "
                  "%s hand", good.lower(), max(sl, sr), min(sl, sr), bad.lower())
    # the other hand's finger labels came from its own reading: let distance decide instead
    base = 0 if bad == "Left" else 10
    hand_labels = np.where((hand_labels >= base) & (hand_labels < base + 5), -1, hand_labels)
    return hand_labels


def _symmetrize_joints(J, x, u, z, cx, H, left_sign):
    """On a left-right symmetric mesh the joints are symmetric too: average each left
    joint with its mirrored right partner, so both hands and arms match exactly."""
    share = _mirror_share(x, u, z, cx, H)
    if share < 0.8:
        from . import logs
        logs.log.info("Auto-rig: the mesh isn't symmetric (%.0f %% mirrored), joints kept as found", 100 * share)
        return
    for n in list(J):
        if not n.startswith("Left"):
            continue
        r = "Right" + n[4:]
        if r not in J:
            continue
        pl, pr_ = J[n][1], J[r][1]
        ml = np.array([pl[0] - cx, pl[1], pl[2]])
        mr = np.array([-(pr_[0] - cx), pr_[1], pr_[2]])
        avg = 0.5 * (ml + mr)
        pl[:] = [cx + avg[0], avg[1], avg[2]]
        pr_[:] = [cx - avg[0], avg[1], avg[2]]


def _arm_pieces(sel, tris, weld, sname=""):
    """The arm's own surface: the connected pieces of the arm vertices, without stray
    vertices elsewhere (a hip or hair vertex taken for arm would make the arm reach it)."""
    from .measure import mesh_components
    if sel.sum() < 20 or len(tris) == 0:
        return sel
    wi = weld if weld is not None else np.arange(len(sel))
    nw = int(wi.max()) + 1
    wsel = np.zeros(nw, bool)
    wsel[wi[sel]] = True
    wt = wi[tris]
    wt = wt[wsel[wt].all(1)]
    if len(wt) == 0:
        return sel
    a = np.concatenate([wt[:, 0], wt[:, 1], wt[:, 2]])
    b = np.concatenate([wt[:, 1], wt[:, 2], wt[:, 0]])
    lab = mesh_components(nw, a, b)
    sizes = np.bincount(lab[wsel], minlength=nw)
    keep_lab = sizes >= max(20, 0.05 * sizes.max())
    keep = wsel & keep_lab[lab]
    out = sel & keep[wi]
    dropped = int(sel.sum() - out.sum())
    if dropped:
        from . import logs
        logs.log.info("%s arm: left out %d stray vertices that aren't connected to the arm", sname, dropped)
    return out if out.sum() >= 20 else sel


def _slab(mask_sel, t, t0, half):
    return mask_sel & (np.abs(t - t0) < half)


def build(session, progress=None) -> Rig:
    from .progress import ensure
    pr = ensure(progress)
    m = session.base
    fr = session.frame
    verts = session.rest
    x, u, z = fr.split(verts)
    H = m.height
    t = (m.top - u) / H
    cx = float(m.col_to_x(m.cx))
    arm = session.base.arm_w if session.base.arm_w is not None else np.zeros(len(verts))
    body = arm < 0.5
    tc = (m.crotch_pct or 50.0) / 100.0

    def zmid(sel):
        if sel.sum() < 3:
            return float(np.median(z[body])) if body.any() else 0.0
        return float(0.5 * (z[sel].min() + z[sel].max()))

    def tz(tt, sel=body):
        return zmid(_slab(sel, t, tt, 0.015))

    def leg_x(tt, side):
        r = int(np.clip(tt * REF_HEIGHT, 0, len(m.leg_centre) - 1))
        return float(m.col_to_x(m.leg_centre[r, 0 if side < 0 else 1]))

    # neck: narrowest whole-silhouette row between 8 % and 17 %
    best = None
    for r in range(int(0.08 * REF_HEIGHT), int(0.17 * REF_HEIGHT)):
        rr = runs(m.full[r])
        c = int(round(m.cx))
        ins = rr[(rr[:, 0] <= c) & (rr[:, 1] >= c)]
        if len(ins):
            wd = ins[0, 1] - ins[0, 0]
            if best is None or wd < best[0]:
                best = (wd, r)
    tn = (best[1] / REF_HEIGHT) if best else 0.13

    J = {}
    order = []

    def put(name, parent, tt, xx, zz, leaf=False, is_arm=False):
        J[name] = (parent, np.array([xx, m.top - tt * H, zz]), leaf, is_arm)
        order.append(name)

    # which way the character faces: the feet point forward
    feet = body & (t > 0.94)
    if feet.sum() > 5:
        za = zmid(_slab(body, t, 0.955, 0.01))
        facing = 1.0 if (z[feet].max() - za) >= (za - z[feet].min()) else -1.0
    else:
        facing = 1.0

    centre = body & (np.abs(x - cx) < 0.04 * H)

    def tzf(tt, frac):
        """Depth at a fraction of the way from the back to the front of the
        body, like Mixamo, whose spine sits nearer the back."""
        sel = _slab(centre, t, tt, 0.012)
        if sel.sum() < 3:
            return tz(tt)
        lo, hi = float(z[sel].min()), float(z[sel].max())
        back, front = (lo, hi) if facing > 0 else (hi, lo)
        return back + frac * (front - back)

    # heights and depths follow a Mixamo-rigged reference figure, relative to the crotch
    put("Hips", None, tc - 0.085, cx, tzf(tc - 0.085, 0.50))
    put("Spine", "Hips", tc - 0.14, cx, tzf(tc - 0.14, 0.42))
    put("Spine1", "Spine", tc - 0.20, cx, tzf(tc - 0.20, 0.33))
    t2 = (tc - 0.20 + tn + 0.03) / 2 + 0.006
    put("Spine2", "Spine1", t2, cx, tzf(t2, 0.30))
    put("Neck", "Spine2", tn + 0.04, cx, tzf(tn + 0.04, 0.45))
    put("Head", "Neck", tn - 0.02, cx, tzf(tn - 0.02, 0.42))
    put("HeadTop_End", "Head", 0.0, cx, tz(0.03), leaf=True)

    left_sign = float(np.sign(np.cross(fr.axis_vec("up"), fr.axis_vec("depth") * facing) @ fr.axis_vec("lat")))
    if left_sign == 0:
        left_sign = 1.0
    # Mixamo's axes (its left, up, front) in this model's (lateral, up, depth) coordinates
    basis_f = np.array([[left_sign, 0, 0], [0, 1.0, 0], [0, 0, facing]]).T
    vf = np.stack([x, u, z], 1)
    notes = []
    hand_labels = -np.ones(len(verts), dtype=np.int64)
    finger_info = {}
    for side in (-1, 1):
        sname = "Left" if side == left_sign else "Right"
        sel_arm = _arm_pieces((arm >= 0.5) & ((x - cx) * side > 0), session.tris, session.weld, sname)
        put(sname + "Shoulder", "Spine2", tn + 0.05, cx + side * 0.025 * H, tz(tn + 0.05))
        arm_pts = {}
        if sel_arm.sum() > 20:
            a = vf[sel_arm]
            # The arm joint stays put whatever the arm pose: Mixamo puts it
            # about 0.104 of the height out from the centre line, a little
            # below the neck.
            aj = np.array([cx + side * 0.104 * H, m.top - (tn + 0.076) * H, 0.0])
            near = (np.abs(vf[:, 0] - aj[0]) < 0.012 * H) & (np.abs(vf[:, 1] - aj[1]) < 0.03 * H)
            aj[2] = float(vf[near, 2].mean()) if near.sum() >= 3 else tz(tn + 0.076)
            d = np.linalg.norm(a - aj, axis=1)
            tip = a[np.argmax(d)]
            L = float(d.max())
            ax = (tip - aj) / max(L, 1e-9)
            lam = (a - aj) @ ax

            def at(f, width=0.04):
                sel = np.abs(lam - f * L) < width * L
                if sel.sum() < 3:
                    return aj + ax * f * L
                return a[sel].mean(0)

            # Mixamo proportions: elbow at 34 %, wrist at 68 % of shoulder-to-fingertip
            arm_pts["Arm"] = aj
            arm_pts["ForeArm"] = at(0.34)
            arm_pts["Hand"] = at(0.68)
            for name, parent in (("Arm", "Shoulder"), ("ForeArm", "Arm"), ("Hand", "ForeArm")):
                J[sname + name] = (sname + parent, arm_pts[name], False, True)
                order.append(sname + name)
            # Mixamo's shoulder joint is level with the arm joint, between it and the spine
            sh = J[sname + "Shoulder"][1]
            sh[1] = arm_pts["Arm"][1] + 0.002 * H
            sh[0] = cx + side * 0.034 * H
            sh[2] = 0.5 * (arm_pts["Arm"][2] + J["Spine2"][1][2])
        else:
            # no arm found: a stub along the template so the skeleton is complete
            sh = np.array([cx + side * 0.07 * H, m.top - (tn + 0.06) * H, tz(tn + 0.06)])
            out = basis_f @ np.array([1.0 if sname == "Left" else -1.0, 0, 0])
            for name, dist, parent in (("Arm", 0.0, "Shoulder"), ("ForeArm", 0.15, "Arm"), ("Hand", 0.30, "ForeArm")):
                arm_pts[name] = sh + out * dist * H
                J[sname + name] = (sname + parent, arm_pts[name], False, True)
                order.append(sname + name)
            notes.append(f"No {sname.lower()} arm was found, so its joints are placed from proportions.")
        hand = arm_pts["Hand"]
        fdir = hand - arm_pts["ForeArm"]
        fdir /= max(np.linalg.norm(fdir), 1e-12)
        from . import fingers
        try:
            fj, lab, info = fingers.place(vf, sel_arm, hand, fdir, basis_f, sname, H)
        except Exception as e:  # never let the fingers stop the rig
            from . import logs
            logs.log.error("Finger placement failed on the %s hand: %s", sname, logs.text_of(e))
            fj, lab, info = fingers._template(sname, hand, basis_f, 0.13 * H / fingers.HAND_TO_MIDDLE_TIP), \
                -np.ones(len(verts), dtype=np.int64), {"mode": "template", "fingers_found": 0}
        finger_info[sname] = info
        hand_labels = np.where(lab >= 0, lab + (0 if sname == "Left" else 10), hand_labels)
        if info.get("mode") != "detected":
            notes.append(f"{sname} hand: the fingers aren't separate in the mesh, so finger joints are spread "
                         "across the hand from Mixamo's proportions; they bend the hand more like a mitten.")
        from .mixamo_skeleton import FINGERS
        for f in FINGERS:
            for k in (1, 2, 3, 4):
                n = f"{sname}Hand{f}{k}"
                parent = sname + "Hand" if k == 1 else f"{sname}Hand{f}{k - 1}"
                J[n] = (parent, fj[n], k == 4, True)
                order.append(n)
        # legs
        sel_leg = body & ((x - cx) * side > 0) & (t > tc)
        tk = tc + 0.377 * (1 - tc)
        put(sname + "UpLeg", "Hips", tc - 0.05, leg_x(tc + 0.03, side), tz(tc - 0.05))
        put(sname + "Leg", sname + "UpLeg", tk, leg_x(tk, side), zmid(_slab(sel_leg, t, tk, 0.012)))
        ankle_z = zmid(_slab(sel_leg, t, 0.943, 0.01))
        put(sname + "Foot", sname + "Leg", 0.943, leg_x(0.943, side), ankle_z)
        foot = sel_leg & (t > 0.94)
        if foot.sum() > 5:
            fwd = (z[foot].max() - ankle_z) if facing > 0 else (z[foot].min() - ankle_z)
        else:
            fwd = 0.05 * H * facing
        put(sname + "ToeBase", sname + "Foot", 0.985, leg_x(0.985, side), ankle_z + 0.6 * fwd)
        put(sname + "Toe_End", sname + "ToeBase", 0.995, leg_x(0.99, side), ankle_z + 0.95 * fwd, leaf=True)

    hand_labels = _match_hands(J, finger_info, hand_labels, cx, H)
    _symmetrize_joints(J, x, u, z, cx, H, left_sign)

    names = order
    index = {n: i for i, n in enumerate(names)}
    parents = [index[J[n][0]] if J[n][0] else -1 for n in names]
    joints = np.array([fr.join(np.array([J[n][1][0]]), np.array([J[n][1][1]]), np.array([J[n][1][2]]))[0]
                       for n in names])
    leaf = [J[n][2] for n in names]
    is_arm = [J[n][3] for n in names]
    pr(0.3, "Weighting the skin to the bones")
    idx, w = _weights(session, names, parents, joints, leaf, is_arm, cx, tc, t, x, pr.sub(0.3, 1.0),
                      hand_labels, left_sign)
    basis_w = np.stack([fr.join(*[np.array([c]) for c in basis_f[:, k]])[0] for k in range(3)], 1)
    rig = Rig([P + n for n in names], parents, joints, leaf, is_arm, idx, w, basis_w, notes)
    rig.finger_info = finger_info
    return rig


def _finger_id(name):
    from .mixamo_skeleton import FINGERS
    for k, f in enumerate(FINGERS):
        if f"Hand{f}" in name:
            return k
    return None


def _seg_dist(p, a, b):
    ab = b - a
    L2 = max(float(ab @ ab), 1e-12)
    s = np.clip(((p - a) @ ab) / L2, 0, 1)
    return np.linalg.norm(p - (a + s[:, None] * ab), axis=1)


def _weights(session, names, parents, joints, leaf, is_arm, cx, tc, t, x, pr, hand_labels=None, left_sign=1.0):
    verts = session.rest
    n = len(verts)
    H0 = session.base.height
    # which side of the body each vertex is on (+1 = the character's left): below the
    # crotch the leg it belongs to along the surface, so touching thighs don't swap legs
    vside = np.where((x - cx) * left_sign > 0, 1.0, -1.0)
    centre_line = np.abs(x - cx) < 1e-4 * H0
    try:
        ls = session._leg_sides()
    except Exception:
        ls = None
    if ls is not None and len(ls) == n:
        lab = np.where(np.isnan(ls), np.nan, np.where(ls > 0.5, 1.0, -1.0) * np.sign(left_sign))
        below = ~np.isnan(lab)
        vside = np.where(below, lab, vside)
        centre_line &= ~below
    arm = session.arm_soft
    kids = {i: [] for i in range(len(names))}
    for i, p in enumerate(parents):
        if p >= 0:
            kids[p].append(i)
    skinned = [i for i in range(len(names)) if not leaf[i]]
    W = np.zeros((n, len(names)))
    H = session.base.height
    for k, i in enumerate(skinned):
        pr(0.6 * k / max(len(skinned), 1), f"Weighting the skin: {names[i]}")
        a = joints[i]
        b = joints[kids[i][0]] if kids[i] else a
        if names[i] == "Hips":
            b = joints[names.index("Spine")]
        d = _seg_dist(verts, a, b) / H
        # finger joints are about 1% of the height apart: a softer falloff would blur them together
        eps = 4e-6 if _finger_id(names[i]) is not None else 1e-4
        w = 1.0 / (d * d + eps) ** 2
        # no bone reaches far from itself (keeps e.g. a hand off the spine)
        w = np.where(d < (0.06 if _finger_id(names[i]) is not None else 0.22), w, 0.0)
        nm = names[i]
        side = 1 if nm.startswith("Left") else (-1 if nm.startswith("Right") else 0)
        lat = (x - cx) * left_sign
        if is_arm[i]:
            allow = (arm > 0.02) & (lat * side > 0)
            fid = _finger_id(nm)
            if hand_labels is not None:
                base = 0 if nm.startswith("Left") else 10
                if fid is not None:
                    # a finger's bones only take that finger's vertices, plus unclaimed palm ones for the base
                    own = hand_labels == base + fid
                    palm = hand_labels < 0
                    if own.any():
                        allow &= own | (palm if nm.endswith("1") else False)
                    else:
                        # fingers not separate in the mesh: every joint of the finger takes the
                        # nearby hand vertices by distance, so the whole finger can curl
                        allow &= palm
                elif nm.endswith("Hand"):
                    pass
                else:
                    allow &= ~((hand_labels >= base) & (hand_labels < base + 5))
        elif nm.endswith(("UpLeg", "Leg", "Foot", "ToeBase")):
            allow = (arm < 0.98) & ((vside == side) | centre_line) & (t > tc - 0.08)
        elif nm.endswith("Shoulder"):
            allow = (lat * side > -0.01 * H) & (t < tc - 0.1) & (d < 0.12)
        else:
            allow = (arm < 0.98) & (t < tc + 0.06)
        W[:, i] = np.where(allow, w, 0.0)
    W = _keep_hair_on_spine(W, session, names, leaf, verts, joints)
    # arm vertices: keep them on arm bones; body vertices on body bones
    arm_cols = np.array(is_arm)
    W[:, arm_cols] *= np.clip(arm, 0, 1)[:, None] + 1e-6
    W[:, ~arm_cols] *= np.clip(1 - arm, 0, 1)[:, None] + 1e-6
    W = _top_k(W, 3)
    tot = W.sum(1, keepdims=True)
    W = np.where(tot > 0, W / np.maximum(tot, 1e-12), 0)
    # vertices nothing claimed go to the nearest joint
    empty = tot[:, 0] <= 0
    if empty.any():
        nearest = np.argmin(np.linalg.norm(verts[empty, None] - joints[None, skinned], axis=2), axis=1)
        W[np.nonzero(empty)[0], np.array(skinned)[nearest]] = 1.0
    pr(0.7, "Smoothing the skin weights")
    W = _smooth_weights(W, session.tris, iters=6, weld=session.weld)
    legs = _leg_columns(names)
    W = _keep_leg_sides(W, legs, vside, centre_line)
    pr(0.85, "Matching the left and right weights")
    W = _mirror_average(W, names, verts, session.frame, cx, left_sign, H0)
    W = _keep_leg_sides(W, legs, vside, centre_line)
    W = _crotch_blend(W, names, x, t, cx, tc, H0, session.tris, session.weld)
    W = _keep_leg_sides(W, legs, vside, centre_line)
    W = _keep_hair_on_spine(W, session, names, leaf, verts, joints)
    W = _top_k(W, 4)
    W /= np.maximum(W.sum(1, keepdims=True), 1e-12)
    order = np.argsort(-W, axis=1)[:, :4]
    wv = np.take_along_axis(W, order, 1)
    idx = np.where(wv > 1e-4, order, -1)
    wv = np.where(idx >= 0, wv, 0)
    wv /= np.maximum(wv.sum(1, keepdims=True), 1e-12)
    return idx, wv


def _keep_hair_on_spine(W, session, names, leaf, verts, joints):
    """Loose parts beside the body (long hair, straps) follow the spine and head only,
    never a leg, shoulder or arm, which would drag them when those move."""
    loose = getattr(session, "measure_loose", None)
    if loose is None:
        loose = getattr(session.base, "loose_w", None)
    if loose is None or len(loose) != len(W):
        return W
    hairy = np.asarray(loose, float) > 0.5
    if not hairy.any():
        return W
    ok_cols = np.array([nm in ("Hips", "Spine", "Spine1", "Spine2", "Neck", "Head") for nm in names])
    W = W.copy()
    W[np.ix_(hairy, ~ok_cols)] = 0.0
    empty = hairy & (W.sum(1) <= 1e-9)
    if empty.any():   # nothing left: the nearest spine or head joint takes it
        chain = [i for i, nm in enumerate(names) if ok_cols[i] and not leaf[i]]
        dd = np.linalg.norm(verts[empty][:, None] - joints[chain][None], axis=2)
        W[np.nonzero(empty)[0], np.array(chain)[dd.argmin(1)]] = 1.0
    return W / np.maximum(W.sum(1, keepdims=True), 1e-12)


def _crotch_blend(W, names, x, t, cx, tc, H, tris, weld):
    """At the cleft between the legs the two thighs' skin meets. Hand part of the thigh
    weight there to the hips, fading out sideways and down the leg, so lifting one leg
    stretches the cleft gently instead of tearing it (like Mixamo's rigs)."""
    up = [i for i, nm in enumerate(names) if nm.endswith("UpLeg")]
    if not up or "Hips" not in names:
        return W
    hips = names.index("Hips")
    lat = np.abs(x - cx) / H
    across = 1.0 - _smooth(0.004, 0.06, lat)                  # 1 at the centre line
    along = _smooth(tc - 0.10, tc - 0.04, t) * (1.0 - _smooth(tc + 0.01, tc + 0.06, t))
    share = 0.85 * across * along
    if not (share > 0).any():
        return W
    W = W.copy()
    moved = W[:, up].sum(1) * share
    W[:, up] *= (1.0 - share)[:, None]
    W[:, hips] += moved
    W = _smooth_weights(W, tris, iters=3, weld=weld)
    return W / np.maximum(W.sum(1, keepdims=True), 1e-12)


def _smooth(a, b, v):
    s = np.clip((v - a) / max(b - a, 1e-12), 0, 1)
    return s * s * (3 - 2 * s)


def _leg_columns(names):
    cols = {1: [], -1: []}
    for i, nm in enumerate(names):
        if nm.endswith(("UpLeg", "Leg", "Foot", "ToeBase")):
            cols[1 if nm.startswith("Left") else -1].append(i)
    return cols


def _keep_leg_sides(W, legs, vside, centre_line):
    """A leg's bones never move the other leg's skin (smoothing spreads weights across the crotch)."""
    W = W.copy()
    for s_, cols in legs.items():
        if cols:
            other = (vside != s_) & ~centre_line
            W[np.ix_(other, cols)] = 0.0
    tot = W.sum(1, keepdims=True)
    return np.where(tot > 0, W / np.maximum(tot, 1e-12), W)


def _mirror_average(W, names, verts, frame, cx, left_sign, H, tol=0.002):
    """Average each vertex's weights with its mirror image's (left and right bones swapped),
    where the mesh is symmetric, so both sides of the body bend the same way."""
    try:
        from scipy.spatial import cKDTree
    except Exception:          # pragma: no cover
        return W
    x, u, z = frame.split(verts)
    P = np.stack([x - cx, u, z], 1)
    Q = P * np.array([-1.0, 1.0, 1.0])
    d, j = cKDTree(P).query(Q, distance_upper_bound=tol * H)
    ok = np.isfinite(d) & (j < len(P))
    if ok.mean() < 0.3:        # hardly symmetric: leave it
        return W
    bare = [nm.replace("mixamorig:", "") for nm in names]
    where = {nm: i for i, nm in enumerate(bare)}
    perm = np.arange(len(names))
    for i, nm in enumerate(bare):
        for a, b in (("Left", "Right"), ("Right", "Left")):
            if nm.startswith(a) and b + nm[len(a):] in where:
                perm[i] = where[b + nm[len(a):]]
    W = W.copy()
    idx = np.nonzero(ok)[0]
    W[idx] = 0.5 * (W[idx] + W[j[idx]][:, perm])
    return W


def _top_k(W, k):
    if W.shape[1] <= k:
        return W
    thr = -np.partition(-W, k - 1, axis=1)[:, k - 1:k]
    return np.where(W >= thr, W, 0)


def _smooth_weights(W, tris, iters, weld=None):
    if len(tris) == 0:
        return W
    if weld is not None:
        nw = int(weld.max()) + 1
        cnt = np.bincount(weld, minlength=nw).astype(float)[:, None]
        Ww = np.zeros((nw, W.shape[1]))
        np.add.at(Ww, weld, W)
        Ww /= np.maximum(cnt, 1)
        return _smooth_weights(Ww, weld[tris], iters)[weld]
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    a, b = e[:, 0], e[:, 1]
    n = len(W)
    deg = np.bincount(np.concatenate([a, b]), minlength=n).astype(float)[:, None]
    for _ in range(iters):
        acc = np.zeros_like(W)
        np.add.at(acc, a, W[b])
        np.add.at(acc, b, W[a])
        W = np.where(deg > 0, 0.5 * W + 0.5 * acc / np.maximum(deg, 1), W)
    return W


# ============================================================ FBX writing
def _new_id(used):
    while True:
        v = random.getrandbits(62) + 1000
        if v not in used:
            used.add(v)
            return v


def _p70(node, entries):
    p = add(node, "Properties70")
    for e in entries:
        add(p, "P", *e)
    return p


def _definitions_add(doc, counts):
    d = doc.root.find("Definitions")
    if d is None:
        return
    total = 0
    for ot in d.find_all("ObjectType"):
        name = ot.props[0].get()
        if name in counts:
            c = ot.find("Count")
            c.props[0].value = int(c.props[0].value) + counts.pop(name)
    for name, c in counts.items():
        ot = add(d, "ObjectType", name)
        add(ot, "Count", fbx_io.I(c))
    for ot in d.find_all("ObjectType"):
        total += int(ot.find("Count").props[0].value)
    cnt = d.find("Count")
    if cnt is not None:
        cnt.props[0].value = total


def new_document(up_axis=1, unit_scale=1.0) -> fbx_io.FBXDocument:
    root = Node("")
    hdr = add(root, "FBXHeaderExtension")
    add(hdr, "FBXHeaderVersion", fbx_io.I(1003))
    add(hdr, "FBXVersion", fbx_io.I(7400))
    add(hdr, "EncryptionType", fbx_io.I(0))
    ts = add(hdr, "CreationTimeStamp")
    for k, v in (("Version", 1000), ("Year", 1970), ("Month", 1), ("Day", 1), ("Hour", 10), ("Minute", 0),
                 ("Second", 0), ("Millisecond", 0)):
        add(ts, k, fbx_io.I(v))
    add(hdr, "Creator", "Body Shape Editor")
    add(root, "FileId", fbx_io.FILE_ID)
    add(root, "CreationTime", fbx_io.TIME_ID)
    add(root, "Creator", "Body Shape Editor")
    gs = add(root, "GlobalSettings")
    add(gs, "Version", fbx_io.I(1000))
    front = 2 if up_axis == 1 else 1
    _p70(gs, [
        ("UpAxis", "int", "Integer", "", fbx_io.I(up_axis)), ("UpAxisSign", "int", "Integer", "", fbx_io.I(1)),
        ("FrontAxis", "int", "Integer", "", fbx_io.I(front)),
        ("FrontAxisSign", "int", "Integer", "", fbx_io.I(1 if up_axis == 1 else -1)),
        ("CoordAxis", "int", "Integer", "", fbx_io.I(0)), ("CoordAxisSign", "int", "Integer", "", fbx_io.I(1)),
        ("OriginalUpAxis", "int", "Integer", "", fbx_io.I(-1)),
        ("OriginalUpAxisSign", "int", "Integer", "", fbx_io.I(1)),
        ("UnitScaleFactor", "double", "Number", "", float(unit_scale)),
        ("OriginalUnitScaleFactor", "double", "Number", "", float(unit_scale)),
    ])
    docs = add(root, "Documents")
    add(docs, "Count", fbx_io.I(1))
    dn = add(docs, "Document", fbx_io.L(1000000), "", "Scene")
    _p70(dn, [("SourceObject", "object", "", ""), ("ActiveAnimStackName", "KString", "", "", "")])
    add(dn, "RootNode", fbx_io.L(0))
    add(root, "References")
    d = add(root, "Definitions")
    add(d, "Version", fbx_io.I(100))
    add(d, "Count", fbx_io.I(1))
    ot = add(d, "ObjectType", "GlobalSettings")
    add(ot, "Count", fbx_io.I(1))
    add(root, "Objects")
    add(root, "Connections")
    takes = add(root, "Takes")
    add(takes, "Current", "")
    return fbx_io.FBXDocument(root, 7400, True)


def _vertex_normals(v, polys):
    n = np.zeros_like(v)
    for poly in polys:
        ids = [p[0] for p in poly]
        a, b, c = v[ids[0]], v[ids[1]], v[ids[2]]
        n[ids] += np.cross(b - a, c - a)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    return n


def obj_to_fbx(sc, up_axis):
    """Give an OBJ scene an FBX document holding the same mesh (UVs, normals,
    materials, diffuse textures), so a rig can be attached and saved."""
    from .scene import obj_details
    det = obj_details(sc)
    part = sc.parts[0]
    v = part.local
    hgt = float(np.ptp(v[:, up_axis])) if len(v) else 1.0
    unit = 100.0 if hgt < 10 else 1.0  # metres -> tell importers; Tripo exports metres
    doc = new_document(up_axis, unit)
    objs, conns = doc.objects(), doc.connections()
    used = set()
    gid, mid = _new_id(used), _new_id(used)
    name = part.name or "Body"
    g = add(objs, "Geometry", fbx_io.L(gid), fbx_io.make_name(doc, name, "Geometry"), "Mesh")
    add(g, "Properties70")
    add(g, "GeometryVersion", fbx_io.I(124))
    add(g, "Vertices", FBXArray("d", value=v.reshape(-1)))
    pvi = []
    for poly in det["polys"]:
        ids = [p[0] for p in poly]
        pvi.extend(ids[:-1] + [~ids[-1]])
    add(g, "PolygonVertexIndex", FBXArray("i", value=np.array(pvi)))
    layer_elems = []
    # normals
    if len(det["normals"]) and all(p[2] >= 0 for poly in det["polys"] for p in poly):
        nrm = np.array([det["normals"][p[2]] for poly in det["polys"] for p in poly])
    else:
        vn = _vertex_normals(v, det["polys"])
        nrm = np.array([vn[p[0]] for poly in det["polys"] for p in poly])
    le = add(g, "LayerElementNormal", fbx_io.I(0))
    add(le, "Version", fbx_io.I(101))
    add(le, "Name", "")
    add(le, "MappingInformationType", "ByPolygonVertex")
    add(le, "ReferenceInformationType", "Direct")
    add(le, "Normals", FBXArray("d", value=nrm.reshape(-1)))
    layer_elems.append("LayerElementNormal")
    if len(det["uvs"]) and all(p[1] >= 0 for poly in det["polys"] for p in poly):
        uvi = np.array([p[1] for poly in det["polys"] for p in poly])
        le = add(g, "LayerElementUV", fbx_io.I(0))
        add(le, "Version", fbx_io.I(101))
        add(le, "Name", "UVMap")
        add(le, "MappingInformationType", "ByPolygonVertex")
        add(le, "ReferenceInformationType", "IndexToDirect")
        add(le, "UV", FBXArray("d", value=det["uvs"].reshape(-1)))
        add(le, "UVIndex", FBXArray("i", value=uvi))
        layer_elems.append("LayerElementUV")
    le = add(g, "LayerElementMaterial", fbx_io.I(0))
    add(le, "Version", fbx_io.I(101))
    add(le, "Name", "")
    add(le, "MappingInformationType", "ByPolygon")
    add(le, "ReferenceInformationType", "IndexToDirect")
    add(le, "Materials", FBXArray("i", value=np.array(det["mats"] or [0])))
    layer_elems.append("LayerElementMaterial")
    lay = add(g, "Layer", fbx_io.I(0))
    add(lay, "Version", fbx_io.I(100))
    for t in layer_elems:
        e = add(lay, "LayerElement")
        add(e, "Type", t)
        add(e, "TypedIndex", fbx_io.I(0))
    mdl = add(objs, "Model", fbx_io.L(mid), fbx_io.make_name(doc, name, "Model"), "Mesh")
    add(mdl, "Version", fbx_io.I(232))
    _p70(mdl, [("DefaultAttributeIndex", "int", "Integer", "", fbx_io.I(0))])
    add(mdl, "Shading", Prop("C", 1))
    add(mdl, "Culling", "CullingOff")
    add(conns, "C", "OO", fbx_io.L(mid), fbx_io.L(0))
    add(conns, "C", "OO", fbx_io.L(gid), fbx_io.L(mid))
    counts = {"Geometry": 1, "Model": 1, "Material": 0, "Texture": 0, "Video": 0}
    obj_dir = os.path.dirname(os.path.abspath(sc.path))
    for mname in det["mat_names"]:
        matid = _new_id(used)
        mt = add(objs, "Material", fbx_io.L(matid), fbx_io.make_name(doc, mname, "Material"), "")
        add(mt, "Version", fbx_io.I(102))
        add(mt, "ShadingModel", "phong")
        add(mt, "MultiLayer", fbx_io.I(0))
        _p70(mt, [("DiffuseColor", "Color", "", "A", 0.8, 0.8, 0.8)])
        add(conns, "C", "OO", fbx_io.L(matid), fbx_io.L(mid))
        counts["Material"] += 1
        tex = det["textures"].get(mname)
        if tex:
            full = tex if os.path.isabs(tex) else os.path.join(obj_dir, tex)
            tid, vid = _new_id(used), _new_id(used)
            base = os.path.basename(tex)
            vd = add(objs, "Video", fbx_io.L(vid), fbx_io.make_name(doc, base, "Video"), "Clip")
            add(vd, "Type", "Clip")
            _p70(vd, [("Path", "KString", "XRefUrl", "", full)])
            add(vd, "UseMipMap", fbx_io.I(0))
            add(vd, "Filename", full)
            add(vd, "RelativeFilename", tex)
            tx = add(objs, "Texture", fbx_io.L(tid), fbx_io.make_name(doc, base, "Texture"), "")
            add(tx, "Type", "TextureVideoClip")
            add(tx, "Version", fbx_io.I(202))
            add(tx, "TextureName", fbx_io.make_name(doc, base, "Texture"))
            add(tx, "Media", fbx_io.make_name(doc, base, "Video"))
            add(tx, "FileName", full)
            add(tx, "RelativeFilename", tex)
            add(conns, "C", "OP", fbx_io.L(tid), fbx_io.L(matid), "DiffuseColor")
            add(conns, "C", "OO", fbx_io.L(vid), fbx_io.L(tid))
            counts["Texture"] += 1
            counts["Video"] += 1
    _definitions_add(doc, {k: c for k, c in counts.items() if c})
    sc.doc = doc
    sc.kind = "fbx"
    part.geom, part.model = g, mdl
    part.node_matrix = np.eye(4)
    from .scene import FBXIndex
    sc.ix = FBXIndex(doc)
    return sc


def attach(sc, rig: Rig, world_verts, joints=None):
    """Add rig's skeleton and skin to a freshly loaded scene (FBX or OBJ)."""
    if sc.kind == "obj":
        from .measure import choose_frame
        fr = choose_frame(sc.world_vertices())
        obj_to_fbx(sc, fr.up)
    doc = sc.doc
    joints = rig.joints if joints is None else joints
    objs, conns = doc.objects(), doc.connections()
    used = set()
    for c in objs.children:
        if c.props:
            used.add(c.props[0].get())
    ids = [_new_id(used) for _ in rig.names]
    rots = rig.rotations(joints) if rig.basis is not None else np.array([np.eye(3)] * len(rig.names))
    from .mixamo_skeleton import euler_xyz
    gl = []
    for i, name in enumerate(rig.names):
        g = np.eye(4)
        g[:3, :3] = rots[i]
        g[:3, 3] = joints[i]
        gl.append(g)
    size = float(np.ptp(world_verts, axis=0).max()) * 0.02
    for i, name in enumerate(rig.names):
        aid = _new_id(used)
        at = add(objs, "NodeAttribute", fbx_io.L(aid), fbx_io.make_name(doc, name, "NodeAttribute"), "LimbNode")
        _p70(at, [("Size", "double", "Number", "", size)])
        add(at, "TypeFlags", "Skeleton")
        p = rig.parents[i]
        lm = np.linalg.inv(gl[p]) @ gl[i] if p >= 0 else gl[i]
        local = lm[:3, 3]
        lrot = euler_xyz(lm[:3, :3])
        md = add(objs, "Model", fbx_io.L(ids[i]), fbx_io.make_name(doc, name, "Model"), "LimbNode")
        add(md, "Version", fbx_io.I(232))
        _p70(md, [("Lcl Translation", "Lcl Translation", "", "A", *[float(v) for v in local]),
                  ("Lcl Rotation", "Lcl Rotation", "", "A", *[float(v) for v in lrot]),
                  ("InheritType", "enum", "", "", fbx_io.I(1)),
                  ("DefaultAttributeIndex", "int", "Integer", "", fbx_io.I(0))])
        add(md, "Shading", Prop("C", 1))
        add(md, "Culling", "CullingOff")
        add(conns, "C", "OO", fbx_io.L(aid), fbx_io.L(ids[i]))
        add(conns, "C", "OO", fbx_io.L(ids[i]), fbx_io.L(ids[p] if p >= 0 else 0))
    offs, _ = sc.offsets()
    n_clusters = 0
    pose_id = _new_id(used)
    pose = add(objs, "Pose", fbx_io.L(pose_id), fbx_io.make_name(doc, "BindPose", "Pose"), "BindPose")
    add(pose, "Type", "BindPose")
    add(pose, "Version", fbx_io.I(100))
    nb = add(pose, "NbPoseNodes", fbx_io.I(0))
    pose_nodes = 0
    for pi, part in enumerate(sc.parts):
        o = offs[pi]
        nv = len(part.local)
        node_m = part.node_matrix if part.node_matrix is not None else part.matrix
        skin_id = _new_id(used)
        sk = add(objs, "Deformer", fbx_io.L(skin_id), fbx_io.make_name(doc, part.name, "Deformer"), "Skin")
        add(sk, "Version", fbx_io.I(101))
        add(sk, "Link_DeformAcuracy", 50.0)
        add(conns, "C", "OO", fbx_io.L(skin_id), fbx_io.L(part.geom.props[0].get()))
        pidx = rig.idx[o:o + nv]
        pw = rig.w[o:o + nv]
        for i, name in enumerate(rig.names):
            if rig.leaf[i]:
                continue
            sel = (pidx == i)
            vi = np.nonzero(sel.any(1))[0]
            if not len(vi):
                continue
            ww = (pw * sel).sum(1)[vi]
            cid = _new_id(used)
            cl = add(objs, "Deformer", fbx_io.L(cid), fbx_io.make_name(doc, name, "SubDeformer"), "Cluster")
            add(cl, "Version", fbx_io.I(100))
            add(cl, "UserData", "", "")
            add(cl, "Indexes", FBXArray("i", value=vi))
            add(cl, "Weights", FBXArray("d", value=ww))
            add(cl, "Transform", FBXArray("d", value=xform.to_fbx_array(np.linalg.inv(gl[i]) @ node_m)))
            add(cl, "TransformLink", FBXArray("d", value=xform.to_fbx_array(gl[i])))
            add(conns, "C", "OO", fbx_io.L(cid), fbx_io.L(skin_id))
            add(conns, "C", "OO", fbx_io.L(ids[i]), fbx_io.L(cid))
            n_clusters += 1
        pn = add(pose, "PoseNode")
        add(pn, "Node", fbx_io.L(part.model.props[0].get()))
        add(pn, "Matrix", FBXArray("d", value=xform.to_fbx_array(node_m)))
        pose_nodes += 1
    for i in range(len(rig.names)):
        pn = add(pose, "PoseNode")
        add(pn, "Node", fbx_io.L(ids[i]))
        add(pn, "Matrix", FBXArray("d", value=xform.to_fbx_array(gl[i])))
        pose_nodes += 1
    nb.props[0].value = pose_nodes
    _definitions_add(doc, {"Model": len(rig.names), "NodeAttribute": len(rig.names),
                           "Deformer": n_clusters + len(sc.parts), "Pose": 1})
    return sc


def as_scene_rig(sc, rig: Rig):
    """Let the session treat the auto-rig like a loaded rig (for A-pose measuring)."""
    from .scene import Bone
    sc.bones = []
    rots = rig.rotations() if rig.basis is not None else [np.eye(3)] * len(rig.names)
    for i in range(len(rig.names)):
        g = np.eye(4)
        g[:3, :3] = rots[i]
        g[:3, 3] = rig.joints[i]
        sc.bones.append(Bone(rig.names[i], rig.parents[i], g))
    sc.skin_idx = rig.idx.copy()
    sc.skin_w = rig.w.copy()
