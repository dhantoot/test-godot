"""Front-view silhouette measuring, the same way the width map was made.

The model is drawn as a front silhouette scaled to 2045 px tall. Each band
is a pixel row at its Y % of height (0 % = top of the head). Rows 1-4 use
the whole silhouette; rows 5-21 use the silhouette with the arms taken out.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .bands import ARMS_INCLUDED, BANDS, REF_HEIGHT, WAIST_RANGE

MARGIN = 12


# ------------------------------------------------------------------ frame
@dataclass
class Frame:
    up: int
    up_sign: int
    lat: int
    depth: int

    def split(self, v):
        """world -> (X lateral, U up, Z depth)"""
        return v[:, self.lat], v[:, self.up] * self.up_sign, v[:, self.depth]

    def join(self, x, u, z):
        out = np.zeros((len(x), 3))
        out[:, self.lat] = x
        out[:, self.up] = u * self.up_sign
        out[:, self.depth] = z
        return out

    def axis_vec(self, which):
        v = np.zeros(3)
        if which == "lat":
            v[self.lat] = 1
        elif which == "up":
            v[self.up] = self.up_sign
        else:
            v[self.depth] = 1
        return v


def choose_frame(verts, up_hint=None, up_sign=1, override=None):
    """override: None/'auto' or one of '+Y', '-Y', '+Z', '-Z', '+X', '-X'."""
    if override and override != "auto":
        up = "XYZ".index(override[1])
        sign = 1 if override[0] == "+" else -1
    elif up_hint is not None:
        up, sign = up_hint, up_sign
    else:
        ext = verts.max(0) - verts.min(0)
        up, sign = 1, 1
        # OBJ files are Y-up by convention; only switch if Y is clearly not the long axis
        if ext[1] < 0.55 * ext.max():
            up = int(np.argmax(ext))
    others = [a for a in range(3) if a != up]
    ext = verts.max(0) - verts.min(0)
    lat = others[0] if ext[others[0]] >= ext[others[1]] else others[1]
    depth = others[1] if lat == others[0] else others[0]
    return Frame(up, sign, lat, depth)


# ------------------------------------------------------------- raster
def rasterize(px, tris, shape):
    """Fill triangles given in pixel coordinates (col, row). Returns bool mask."""
    h, w = shape
    if len(tris) == 0:
        return np.zeros(shape, bool)
    t = px[tris]                               # (M,3,2)
    ys = t[:, :, 1]
    r0 = np.ceil(ys.min(1) - 0.5).astype(np.int64)
    r1 = np.floor(ys.max(1) - 0.5).astype(np.int64)
    r0 = np.clip(r0, 0, h - 1)
    r1 = np.clip(r1, -1, h - 1)
    cnt = np.maximum(r1 - r0 + 1, 0)
    keep = cnt > 0
    t, r0, cnt = t[keep], r0[keep], cnt[keep]
    tri_id = np.repeat(np.arange(len(t)), cnt)
    starts = np.repeat(r0, cnt)
    local = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt)
    rows = starts + local
    yc = rows + 0.5
    tt = t[tri_id]
    xmin = np.full(len(rows), np.inf)
    xmax = np.full(len(rows), -np.inf)
    for a, b in ((0, 1), (1, 2), (2, 0)):
        xa, ya = tt[:, a, 0], tt[:, a, 1]
        xb, yb = tt[:, b, 0], tt[:, b, 1]
        dy = yb - ya
        ok = ((ya - yc) * (yb - yc) <= 0) & (np.abs(dy) > 1e-12)
        x = xa + (yc - ya) * np.where(ok, (xb - xa) / np.where(ok, dy, 1), 0)
        xmin = np.where(ok, np.minimum(xmin, x), xmin)
        xmax = np.where(ok, np.maximum(xmax, x), xmax)
    good = np.isfinite(xmin)
    rows, xmin, xmax = rows[good], xmin[good], xmax[good]
    c0 = np.ceil(xmin - 0.5).astype(np.int64)
    c1 = np.floor(xmax - 0.5).astype(np.int64)
    thin = c1 < c0
    mid = np.floor((xmin + xmax) * 0.5).astype(np.int64)
    c0 = np.where(thin, mid, c0)
    c1 = np.where(thin, mid, c1)
    c0 = np.clip(c0, 0, w - 1)
    c1 = np.clip(c1, 0, w - 1)
    diff = np.zeros((h, w + 1), np.int32)
    np.add.at(diff, (rows, c0), 1)
    np.add.at(diff, (rows, c1 + 1), -1)
    return np.cumsum(diff[:, :w], axis=1) > 0


def runs(row):
    """Filled runs of a bool row as an (K,2) array of [start, end] inclusive."""
    d = np.diff(np.concatenate([[0], row.astype(np.int8), [0]]))
    s = np.nonzero(d == 1)[0]
    e = np.nonzero(d == -1)[0] - 1
    return np.stack([s, e], 1)


def weld_index(verts):
    """Map each vertex to one id per distinct position (UV/normal seams split
    vertices; smoothing must still flow across them)."""
    if len(verts) == 0:
        return np.zeros(0, np.int64)
    tol = 1e-6 * max(float(np.ptp(verts, axis=0).max()), 1e-9)
    key = np.round(verts / tol).astype(np.int64)
    _, inv = np.unique(key, axis=0, return_inverse=True)
    return inv.reshape(-1)


def smooth_on_mesh(values, tris, n_vert, iters=3, weld=None):
    if iters <= 0 or len(tris) == 0:
        return values
    if weld is not None:
        nw = int(weld.max()) + 1
        cnt = np.bincount(weld, minlength=nw).astype(float)
        vw = np.bincount(weld, weights=values, minlength=nw) / np.maximum(cnt, 1)
        return smooth_on_mesh(vw, weld[tris], nw, iters)[weld]
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    a, b = e[:, 0], e[:, 1]
    deg = np.bincount(np.concatenate([a, b]), minlength=n_vert).astype(float)
    v = values.astype(float).copy()
    for _ in range(iters):
        acc = np.zeros_like(v)
        np.add.at(acc, a, v[b])
        np.add.at(acc, b, v[a])
        nb = np.where(deg > 0, acc / np.maximum(deg, 1), v)
        v = 0.5 * v + 0.5 * nb
    return v


# -------------------------------------------------------------- results
@dataclass
class Measurement:
    k: float                 # px per world unit
    top: float               # U of the head top
    bottom: float
    xmin: float              # X of column MARGIN
    cx: float                # body centre column (px)
    full: np.ndarray
    body: np.ndarray
    widths: dict = field(default_factory=dict)      # band -> px
    y_pct: dict = field(default_factory=dict)       # band -> Y %
    segments: dict = field(default_factory=dict)    # band -> [(c0, c1), ...] px columns
    leg_centre: np.ndarray | None = None            # (rows, 2) px, left/right
    crotch_pct: float | None = None
    armpit_row: tuple = (None, None)
    arm_w: np.ndarray | None = None                 # per vertex 0..1
    arm_source: str = ""

    @property
    def height(self):
        return self.top - self.bottom

    def col_to_x(self, c):
        return (np.asarray(c, float) + 0.5 - MARGIN) / self.k + self.xmin

    def x_to_col(self, x):
        return (np.asarray(x, float) - self.xmin) * self.k + MARGIN - 0.5

    def u_to_row(self, u):
        return (self.top - np.asarray(u, float)) * self.k

    def row_to_u(self, r):
        return self.top - np.asarray(r, float) / self.k


def _px(meas_k, top, xmin, x, u):
    return np.stack([(x - xmin) * meas_k + MARGIN, (top - u) * meas_k], 1)


def _torso_extent(row, cx):
    rr = runs(row)
    if not len(rr):
        return None
    c = int(round(cx))
    inside = rr[(rr[:, 0] <= c) & (rr[:, 1] >= c)]
    if len(inside):
        return int(inside[0, 0]), int(inside[0, 1])
    left = rr[rr[:, 1] < c]
    right = rr[rr[:, 0] > c]
    if not len(left) or not len(right):
        return None
    return int(left[-1, 0]), int(right[0, 1])


def _leg_runs(row, cx):
    """(left (c0,c1), right (c0,c1)) for one row; legs touching are split at cx."""
    rr = runs(row)
    c = cx
    out = []
    for side in (0, 1):
        best = None
        for s, e in rr:
            if side == 0:
                if s > c:
                    continue
                seg = (s, min(e, int(np.floor(c))))
            else:
                if e < c:
                    continue
                seg = (max(s, int(np.ceil(c))), e)
            if seg[1] < seg[0]:
                continue
            if best is None or (seg[1] - seg[0]) > (best[1] - best[0]):
                best = seg
        out.append(best)
    return out


def measure(world, tris, frame: Frame, arm_w=None, arm_source="", geometric_arms=True, weld=None,
            progress=None):
    """Measure all 22 bands. world: (N,3). arm_w: optional per-vertex arm weight."""
    from .progress import ensure
    pr = ensure(progress)
    pr(0.0, "Drawing the front silhouette")
    x, u, z = frame.split(world)
    top, bottom = float(u.max()), float(u.min())
    hgt = top - bottom
    if hgt <= 0:
        raise ValueError("The model has no height along the chosen up axis.")
    k = REF_HEIGHT / hgt
    xmin = float(x.min())
    w = int(np.ceil((x.max() - xmin) * k)) + 2 * MARGIN
    shape = (REF_HEIGHT + 1, w)
    px = _px(k, top, xmin, x, u)
    full = rasterize(px, tris, shape)

    # body centre: the neck run nearest the middle of the figure
    neck_row = full[int(0.125 * REF_HEIGHT)]
    rr = runs(neck_row)
    mid = (x.mean() - xmin) * k + MARGIN
    if len(rr):
        centres = (rr[:, 0] + rr[:, 1]) / 2
        cx = float(centres[np.argmin(np.abs(centres - mid))])
    else:
        cx = float(mid)

    m = Measurement(k, top, bottom, xmin, cx, full, full)
    pr(0.35, "Finding the arms" if arm_w is None and geometric_arms else "Leaving the arms out")
    if arm_w is None and geometric_arms:
        arm_w, info = geometric_arm_weight(px, tris, full, cx, len(world), weld)
        m.armpit_row = info["armpit"]
        arm_source = "shape"
    m.arm_w = arm_w
    m.arm_source = arm_source
    if arm_w is not None and len(tris):
        tri_arm = arm_w[tris].mean(1) > 0.5
        body = rasterize(px, tris[~tri_arm], shape)
    else:
        body = full
    m.body = body
    pr(0.8, "Measuring the 22 bands")
    _measure_bands(m)
    pr(1.0)
    return m


def _measure_bands(m: Measurement):
    full, body, cx = m.full, m.body, m.cx
    rows = full.shape[0]

    # crotch: first row below 35 % where the body centre is empty
    m.crotch_pct = None
    c = int(round(cx))
    for r in range(int(0.35 * REF_HEIGHT), int(0.8 * REF_HEIGHT)):
        seg = body[r, max(c - 1, 0):c + 2]
        if not seg.any() and body[r, :c].any() and body[r, c + 1:].any():
            m.crotch_pct = 100.0 * r / REF_HEIGHT
            break

    # leg centres, tracked down from the crotch (or row 13)
    start = int((m.crotch_pct if m.crotch_pct else 53.5) / 100 * REF_HEIGHT)
    lc = np.full((rows, 2), np.nan)
    prev = [None, None]
    for r in range(start, rows):
        lr = _leg_runs(body[r], cx)
        for s in (0, 1):
            seg = lr[s]
            if seg is None:
                continue
            if prev[s] is not None:
                # follow the run that overlaps the previous one
                rr = runs(body[r])
                best = None
                for a, b in rr:
                    a2, b2 = (a, min(b, int(np.floor(cx)))) if s == 0 else (max(a, int(np.ceil(cx))), b)
                    if b2 < a2:
                        continue
                    ov = min(b2, prev[s][1]) - max(a2, prev[s][0])
                    if ov >= 0 and (best is None or ov > best[0]):
                        best = (ov, (a2, b2))
                if best is not None:
                    seg = best[1]
            prev[s] = seg
            lc[r, s] = (seg[0] + seg[1]) / 2
    # fill rows above the start with the first value
    for s in (0, 1):
        col = lc[:, s]
        ok = np.nonzero(~np.isnan(col))[0]
        if len(ok):
            col[: ok[0]] = col[ok[0]]
            # fill gaps by holding
            last = col[ok[0]]
            for r in range(ok[0], rows):
                if np.isnan(col[r]):
                    col[r] = last
                else:
                    last = col[r]
        else:
            col[:] = cx + (-1 if s == 0 else 1) * 0.05 * REF_HEIGHT
    m.leg_centre = lc

    for n, name, pct, kind in BANDS:
        mask = full if n in ARMS_INCLUDED else body
        if n == 7:
            best = None
            for r in range(int(WAIST_RANGE[0] / 100 * REF_HEIGHT), int(WAIST_RANGE[1] / 100 * REF_HEIGHT) + 1):
                ext = _torso_extent(mask[r], cx)
                if ext and (best is None or ext[1] - ext[0] < best[1][1] - best[1][0]):
                    best = (r, ext)
            if best is None:
                m.widths[n], m.y_pct[n], m.segments[n] = 0.0, 35.0, []
                continue
            r, ext = best
            m.widths[n] = float(ext[1] - ext[0] + 1)
            m.y_pct[n] = 100.0 * r / REF_HEIGHT
            m.segments[n] = [ext]
            continue
        r = min(int(round(pct / 100 * REF_HEIGHT)), rows - 1)
        if n == 21 or n == 22:
            # front of the feet sits right on the sole; search a little up if empty
            for rr_ in range(r, int(0.9 * REF_HEIGHT), -1):
                if mask[rr_].any():
                    r = rr_
                    break
        m.y_pct[n] = 100.0 * r / REF_HEIGHT if n in (21, 22) else pct
        if kind == "torso":
            ext = _torso_extent(mask[r], cx)
            m.widths[n] = float(ext[1] - ext[0] + 1) if ext else 0.0
            m.segments[n] = [ext] if ext else []
        else:
            lr = _leg_runs(mask[r], cx)
            segs = [s for s in lr if s is not None]
            if kind == "leg":
                ws = [s[1] - s[0] + 1 for s in segs]
                m.widths[n] = float(np.mean(ws)) if ws else 0.0
                m.segments[n] = segs
            else:
                if len(segs) == 2:
                    a = (segs[0][0] + segs[0][1]) / 2
                    b = (segs[1][0] + segs[1][1]) / 2
                    m.widths[n] = float(b - a)
                    m.segments[n] = [(int(a), int(b))]
                else:
                    m.widths[n] = 0.0
                    m.segments[n] = []


def geometric_arm_weight(px, tris, full, cx, n_vert, weld=None):
    """Guess which vertices are arms from the silhouette, for unrigged models.

    Below the armpit an arm is any part outside the torso's own run of the
    row. Above the armpit (the shoulder) it is anything outside the torso
    edge measured at the armpit."""
    rows, _ = full.shape
    c = int(round(cx))
    torso_iv = np.full((rows, 2), np.nan)
    crotch_row = rows
    for r in range(int(0.10 * REF_HEIGHT), int(0.80 * REF_HEIGHT)):
        rr = runs(full[r])
        inside = rr[(rr[:, 0] <= c) & (rr[:, 1] >= c)]
        if not len(inside):
            if r > 0.3 * REF_HEIGHT:
                crotch_row = r
                break
            continue
        torso_iv[r] = inside[0]
    armpit = [None, None]
    xa = [None, None]
    tpose = [False, False]
    for s in (0, 1):
        # find a row around the waist where the arm hangs apart from the body,
        # then follow that gap upwards until it closes: that is the armpit
        gap = None
        lo_, hi_ = int(0.10 * REF_HEIGHT), int(0.40 * REF_HEIGHT)
        halves = [(c - torso_iv[r_][0]) if s == 0 else (torso_iv[r_][1] - c) for r_ in range(lo_, hi_)
                  if not np.isnan(torso_iv[r_][0])]
        raised = bool(halves) and max(halves) > 0.28 * REF_HEIGHT
        for r0 in ([] if raised else range(int(0.30 * REF_HEIGHT), min(int(0.50 * REF_HEIGHT), crotch_row))):
            gap = _side_gap(full[r0], torso_iv[r0], s)
            if gap is not None:
                break
        if gap is None:
            # arms held up (T-pose): the torso run narrows sharply under the arm
            prev_half = None
            for r in range(int(0.10 * REF_HEIGHT), int(0.40 * REF_HEIGHT)):
                iv = torso_iv[r]
                if np.isnan(iv[0]):
                    continue
                half = (c - iv[0]) if s == 0 else (iv[1] - c)
                if prev_half is not None and prev_half > 0.28 * REF_HEIGHT and half < 0.17 * REF_HEIGHT:
                    # keep going while the run is still narrowing fast (the sloped underarm)
                    def hw(rr_):
                        iv_ = torso_iv[rr_]
                        return np.inf if np.isnan(iv_[0]) else ((c - iv_[0]) if s == 0 else (iv_[1] - c))
                    ahead = [hw(rr_) for rr_ in range(r, min(r + 60, crotch_row))]
                    floor_ = min(ahead) + 0.005 * REF_HEIGHT
                    r += next(i for i, h_ in enumerate(ahead) if h_ <= floor_)
                    iv = torso_iv[r]
                    armpit[s] = r
                    xa[s] = iv[0] if s == 0 else iv[1]
                    tpose[s] = True
                    break
                prev_half = half if prev_half is None else max(prev_half, half)
            continue
        r = r0
        while r - 1 >= int(0.10 * REF_HEIGHT):
            g2 = _side_gap(full[r - 1], torso_iv[r - 1], s)
            if g2 is None or g2[1] < gap[0] - 1 or g2[0] > gap[1] + 1:
                break
            gap, r = g2, r - 1
        armpit[s] = r
        xa[s] = torso_iv[r][0] if s == 0 else torso_iv[r][1]
    col, row = px[:, 0], px[:, 1]
    ri = np.clip(np.floor(row).astype(int), 0, rows - 1)
    left = col < cx
    arm = np.zeros(n_vert)
    for s, sel_side in ((0, left), (1, ~left)):
        if armpit[s] is None:
            continue
        ap = armpit[s]
        # shoulder: outside the armpit torso edge, from 8 % above the armpit
        reach = 0.16 if tpose[s] else 0.08
        shoulder = (ri >= ap - int(reach * REF_HEIGHT)) & (ri < ap)
        out_edge = (col < xa[s]) if s == 0 else (col > xa[s])
        arm += (sel_side & shoulder & out_edge)
        if tpose[s]:
            # raised arms are above the armpit; only hanging parts (a thumb, a sleeve) reach a little
            # below it, and they sit well outside the torso
            below = (ri >= ap) & (ri < ap + int(0.12 * REF_HEIGHT))
            far = (col < xa[s] - 0.03 * REF_HEIGHT) if s == 0 else (col > xa[s] + 0.03 * REF_HEIGHT)
            arm += (sel_side & below & far)
            continue
        # below the armpit, down to the crotch: outside the torso run
        mid = (ri >= ap) & (ri < crotch_row)
        iv = torso_iv[ri]
        outside = (col < iv[:, 0] - 0.5) if s == 0 else (col > iv[:, 1] + 0.5)
        arm += (sel_side & mid & outside & ~np.isnan(iv[:, 0]))
        # hands below the crotch: outside the leg area, down to 68 %
        if crotch_row < rows:
            low = (ri >= crotch_row) & (ri < int(0.68 * REF_HEIGHT))
            arm += (sel_side & low & _outside_legs(full, ri, col, cx, s, crotch_row))
    arm = np.clip(arm, 0, 1)
    arm = smooth_on_mesh(arm, tris, n_vert, iters=2, weld=weld)
    arm = (arm > 0.5).astype(float)
    return arm, {"armpit": tuple(armpit), "xa": tuple(xa), "crotch_row": crotch_row, "tpose": tuple(tpose)}


def _side_gap(row, iv, side):
    """Background columns between the torso run and the next run outward."""
    if np.isnan(iv[0]):
        return None
    a, b = int(iv[0]), int(iv[1])
    rr = runs(row)
    if side == 0:
        out = rr[rr[:, 1] < a]
        return (int(out[-1, 1]) + 1, a - 1) if len(out) else None
    out = rr[rr[:, 0] > b]
    return (b + 1, int(out[0, 0]) - 1) if len(out) else None


def _outside_legs(full, ri, col, cx, side, crotch_row):
    """True where a vertex lies outside the leg run of its row (hands by the thighs)."""
    res = np.zeros(len(ri), bool)
    rows = full.shape[0]
    # leg run per row on this side: the run nearest the centre line
    leg_iv = {}
    for r in np.unique(ri[(ri >= crotch_row) & (ri < rows)]):
        rr = runs(full[r])
        if side == 0:
            cand = rr[rr[:, 0] <= cx]
            if len(cand):
                leg_iv[r] = cand[-1]
        else:
            cand = rr[rr[:, 1] >= cx]
            if len(cand):
                leg_iv[r] = cand[0]
    for r, (a, b) in leg_iv.items():
        sel = ri == r
        res[sel] = (col[sel] < a - 0.5) | (col[sel] > b + 0.5)
    return res
