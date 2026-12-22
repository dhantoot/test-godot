"""Reshape the body so each band reaches its target width.

Rows 1-12 scale sideways around the body centre line; rows 13-21 scale each
leg around its own centre line; row 22 moves the feet apart or together.
Between bands the scale follows a smooth curve, so there are no ridges.
Arms are not scaled: they move sideways with the shoulder they hang from.
"""
from __future__ import annotations

import numpy as np

from .bands import BANDS, REF_HEIGHT
from .measure import Frame, Measurement

T12, T13 = 0.50, 0.535


def pchip(xk, yk, x):
    """Monotone cubic interpolation, held flat outside the knots."""
    xk = np.asarray(xk, float)
    yk = np.asarray(yk, float)
    order = np.argsort(xk)
    xk, yk = xk[order], yk[order]
    # merge duplicate knots
    keep = np.concatenate([[True], np.diff(xk) > 1e-9])
    xk, yk = xk[keep], yk[keep]
    x = np.clip(np.asarray(x, float), xk[0], xk[-1])
    if len(xk) == 1:
        return np.full_like(x, yk[0])
    h = np.diff(xk)
    d = np.diff(yk) / h
    m = np.zeros_like(yk)
    for i in range(1, len(xk) - 1):
        if d[i - 1] * d[i] > 0:
            w1, w2 = 2 * h[i] + h[i - 1], h[i] + 2 * h[i - 1]
            m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i])
    m[0], m[-1] = d[0], d[-1]
    if len(xk) > 2:
        m[0] = d[0] if d[0] * d[1] > 0 else 0
        m[-1] = d[-1] if d[-1] * d[-2] > 0 else 0
    i = np.clip(np.searchsorted(xk, x) - 1, 0, len(xk) - 2)
    t = (x - xk[i]) / h[i]
    h00 = 2 * t**3 - 3 * t**2 + 1
    h10 = t**3 - 2 * t**2 + t
    h01 = -2 * t**3 + 3 * t**2
    h11 = t**3 - t**2
    return h00 * yk[i] + h10 * h[i] * m[i] + h01 * yk[i + 1] + h11 * h[i] * m[i + 1]


def smoothstep(a, b, x):
    t = np.clip((np.asarray(x, float) - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


class Deformer:
    def __init__(self, rest_world, frame: Frame, meas: Measurement, arm_w, arm_roots=None,
                 depth_strength=0.5, keep_chest=True, leg_side=None):
        """arm_roots: {side(-1/+1): (x_attach, u_attach)} in frame coordinates,
        e.g. from the shoulder joints of a rig. Without it the attach points
        come from the measurement."""
        self.rest = rest_world
        self.frame = frame
        self.m = meas
        n = len(rest_world)
        self.arm = np.zeros(n) if arm_w is None else np.clip(arm_w, 0, 1)
        self.depth_strength = depth_strength
        self.keep_chest = keep_chest
        x, u, z = frame.split(rest_world)
        self.x, self.u, self.z = x, u, z
        self.cx = float(meas.col_to_x(meas.cx))
        self.t = (meas.top - u) * meas.k / REF_HEIGHT
        self.side_w = smoothstep(-0.01 * meas.height, 0.01 * meas.height, x - self.cx)
        if leg_side is not None:
            # below the crotch each vertex follows the leg it belongs to
            ls = np.asarray(leg_side, float)
            self.side_w = np.where(np.isnan(ls), self.side_w, ls)
        # leg centre lines (world X) by row
        lc = meas.leg_centre
        self.lc_rows = np.arange(len(lc)) / REF_HEIGHT
        self.lc_left = meas.col_to_x(lc[:, 0])
        self.lc_right = meas.col_to_x(lc[:, 1])
        # depth centre line from the body (not the arms)
        body = self.arm < 0.5
        bins = np.linspace(0, 1, 121)
        zc = np.full(len(bins) - 1, np.nan)
        bi = np.clip(np.digitize(self.t, bins) - 1, 0, len(bins) - 2)
        for b in range(len(bins) - 1):
            sel = body & (bi == b)
            if sel.sum() >= 3:
                zc[b] = 0.5 * (z[sel].min() + z[sel].max())
        ok = ~np.isnan(zc)
        mids = 0.5 * (bins[1:] + bins[:-1])
        zc = np.interp(mids, mids[ok], zc[ok]) if ok.any() else np.zeros_like(mids)
        zc = np.convolve(np.pad(zc, 3, mode="edge"), np.ones(7) / 7, mode="valid")
        self.zc_t, self.zc = mids, zc
        # arm attach points: the outer edges of the shoulder row (row 4), so
        # arms move exactly as much as the shoulder width changes
        self.attach = {}
        seg4 = meas.segments.get(4) or []
        t4 = meas.y_pct.get(4, 18.5) / 100.0
        for side in (-1, 1):
            if seg4:
                # outermost edges, also when the row is split into several pieces
                edge = seg4[0][0] if side < 0 else seg4[-1][1]
                self.attach[side] = (float(meas.col_to_x(edge)), t4)
            elif arm_roots and side in arm_roots:
                xa, ua = arm_roots[side]
                self.attach[side] = (xa, (meas.top - ua) * meas.k / REF_HEIGHT)
            else:
                self.attach[side] = (self.cx, t4)

    # ------------------------------------------------------------------
    def knots(self, factors):
        tk, sk, lk, ls = [], [], [], []
        for n, _, pct, kind in BANDS:
            if n not in factors:
                continue
            y = self.m.y_pct.get(n, pct if pct is not None else 35.0) / 100.0
            if kind == "torso":
                if n == 4:
                    # the shoulder row's edges are the deltoids: its change moves the arms
                    # (see `attach`), and the chest underneath is left to rows 3 and 5
                    continue
                tk.append(y)
                sk.append(factors[n])
            elif kind == "leg":
                lk.append(y)
                ls.append(factors[n])
        return (tk or [0.0], sk or [1.0]), (lk or [1.0], ls or [1.0])

    def apply(self, factors, stance_px=0.0, pts=None, pts_arm=None):
        """factors: {band: scale}. stance_px: change in foot centre distance (px).
        pts/pts_arm: other points (e.g. joints) to move with the same field.
        Returns (new world points, Jacobian per point (N,3,3))."""
        if pts is None:
            x, u, z, t, arm, side_w = self.x, self.u, self.z, self.t, self.arm, self.side_w
        else:
            x, u, z = self.frame.split(pts)
            t = (self.m.top - u) * self.m.k / REF_HEIGHT
            arm = np.zeros(len(pts)) if pts_arm is None else pts_arm
            side_w = smoothstep(-0.01 * self.m.height, 0.01 * self.m.height, x - self.cx)
        (tk, sk), (lk, ls) = self.knots(factors)
        s_t = pchip(tk, sk, t)
        s_l = pchip(lk, ls, t)
        b = smoothstep(T12, T13, t)
        cx = self.cx
        x_torso = cx + (x - cx) * s_t
        lcl = np.interp(t, self.lc_rows, self.lc_left)
        lcr = np.interp(t, self.lc_rows, self.lc_right)
        stance = 0.5 * stance_px / self.m.k * np.clip((t - T13) / (0.99 - T13), 0, 1)
        x_left = lcl + (x - lcl) * s_l - stance
        x_right = lcr + (x - lcr) * s_l + stance
        x_leg = (1 - side_w) * x_left + side_w * x_right
        x_body = (1 - b) * x_torso + b * x_leg
        s_eff = (1 - b) * s_t + b * s_l
        sd = 1 + self.depth_strength * (s_eff - 1)
        zc = np.interp(t, self.zc_t, self.zc)
        z_body = zc + (z - zc) * sd
        # arms: shift with their shoulder
        if self.keep_chest:
            # never flatten the chest front to back: between the shoulders and the waist
            # depth may grow with the width but not shrink
            c = smoothstep(0.15, 0.20, t) * (1 - smoothstep(0.31, 0.36, t))
            sd = (1 - c) * sd + c * np.maximum(sd, 1.0)
            z_body = zc + (z - zc) * sd
        shift = np.zeros(len(x))
        s4 = factors.get(4, 1.0)
        for side, (xa, ta) in self.attach.items():
            st = s4
            d = (xa - cx) * (st - 1)
            sel = (x - cx) * side > 0
            shift[sel] = d
        x_arm = x + shift
        xn = (1 - arm) * x_body + arm * x_arm
        zn = (1 - arm) * z_body + arm * z
        new = self.frame.join(xn, u, zn)
        jl = (1 - arm) * s_eff + arm
        jd = (1 - arm) * sd + arm
        jac = np.zeros((len(x), 3, 3))
        fr = self.frame
        jac[:, fr.lat, fr.lat] = jl
        jac[:, fr.depth, fr.depth] = jd
        jac[:, fr.up, fr.up] = 1
        return new, jac


def leg_sides(x, t, tris, cx, crotch_t, height, iters=400):
    """Which leg each vertex below the crotch belongs to (0 left, 1 right),
    following the surface rather than the centre line, so thighs or feet
    that touch don't get torn between the two legs. NaN above the crotch."""
    n = len(x)
    side = np.full(n, np.nan)
    if crotch_t is None or n == 0 or len(tris) == 0:
        return side
    below = t >= crotch_t
    far = np.abs(x - cx) > 0.04 * height
    side[below & far & (x < cx)] = 0.0
    side[below & far & (x > cx)] = 1.0
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    e = e[below[e[:, 0]] & below[e[:, 1]]]
    if len(e) == 0:
        return side
    a = np.concatenate([e[:, 0], e[:, 1]])
    b = np.concatenate([e[:, 1], e[:, 0]])
    for _ in range(iters):
        todo = np.isnan(side[a]) & ~np.isnan(side[b])
        if not todo.any():
            break
        # a vertex reached from both legs in the same step goes by its side of the centre line
        votes = np.zeros(n)
        cnt = np.zeros(n)
        np.add.at(votes, a[todo], side[b[todo]])
        np.add.at(cnt, a[todo], 1.0)
        got = cnt > 0
        v = votes[got] / cnt[got]
        side[got] = np.where(v > 0.5, 1.0, np.where(v < 0.5, 0.0, (x[got] > cx).astype(float)))
    rest = below & np.isnan(side)
    side[rest] = (x[rest] > cx).astype(float)
    return side
