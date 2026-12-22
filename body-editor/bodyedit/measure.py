"""Front-view silhouette measuring, the same way the width map was made.

The model is drawn as a front silhouette scaled to 2045 px tall. Each band
is a pixel row at its Y % of height (0 % = top of the head). Rows 1-4 use
the whole silhouette; rows 5-21 use the silhouette with the arms taken out.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .bands import ARMS_INCLUDED, BANDS, REF_HEIGHT, WAIST_RANGE
from . import logs

log = logs.log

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
RASTER_CHUNK = 150_000


def rasterize(px, tris, shape):
    """Fill triangles given in pixel coordinates (col, row). Returns bool mask.
    Big meshes go in batches (less memory, and Cancel can stop between them)."""
    if len(tris) > RASTER_CHUNK:
        from .progress import checkpoint
        out = np.zeros(shape, bool)
        for i in range(0, len(tris), RASTER_CHUNK):
            checkpoint()
            out |= _rasterize(px, tris[i:i + RASTER_CHUNK], shape)
        return out
    return _rasterize(px, tris, shape)


def _rasterize(px, tris, shape):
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
    n = h * (w + 1)
    diff = (np.bincount(rows * (w + 1) + c0, minlength=n)
            - np.bincount(rows * (w + 1) + c1 + 1, minlength=n)).reshape(h, w + 1)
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
    key -= key.min(0)
    span = key.max(0) + 1
    if float(span[0]) * float(span[1]) * float(span[2]) < 9e18:
        # one number per position: a plain sort, which lets the window keep drawing meanwhile
        flat = (key[:, 0] * span[1] + key[:, 1]) * span[2] + key[:, 2]
        _, inv = np.unique(flat, return_inverse=True)
    else:   # pragma: no cover - only for absurd value ranges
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
    loose_w: object = None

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
            progress=None, loose_w=None):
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
        zpx = (z - float(z.min())) * k
        arm_w, info = geometric_arm_weight(px, tris, full, cx, len(world), weld, zpx=zpx)
        if any(a is not None for a in info.get("slice_armpit", ())):
            log.info("Arms found in 3D slices from rows %s", info["slice_armpit"])
        if loose_w is None and info.get("loose") is not None and info["loose"].any():
            loose_w = info["loose"].astype(float)
            log.info("Loose parts beside the body (hair, straps): %d vertices, left out of rows 5-21",
                     int(info["loose"].sum()))
        m.armpit_row = info["armpit"]
        arm_source = "shape"
    m.arm_w = arm_w
    m.loose_w = loose_w
    m.arm_source = arm_source
    if arm_w is not None and len(tris):
        tri_arm = arm_w[tris].mean(1) > 0.5
        if loose_w is not None:
            tri_arm |= np.asarray(loose_w)[tris].mean(1) > 0.5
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


def geometric_arm_weight(px, tris, full, cx, n_vert, weld=None, zpx=None):
    """Guess which vertices are arms from the silhouette, for unrigged models.

    Below the armpit an arm is any part outside the torso's own run of the
    row. Above the armpit (the shoulder) it is anything outside the torso
    edge measured at the armpit.

    Arms close to the body and loose parts (hair, straps) are found first in
    3D slices; loose parts are taken out of the silhouette before the
    front-view rules run, so a lock of hair is never mistaken for an arm or
    for the torso."""
    rows, _ = full.shape
    c = int(round(cx))
    sl, sl_info = None, {"armpit": (None, None), "xa": (None, None), "loose": np.zeros(n_vert, bool),
                         "sure_torso": np.zeros(n_vert, bool)}
    if zpx is not None:
        sl, sl_info = slice_arm_weight(px, zpx, tris, cx, int(0.17 * REF_HEIGHT),
                                       min(int(0.68 * REF_HEIGHT), rows) - 2)
    loose = sl_info["loose"]
    if loose.any():
        full = rasterize(px, tris[~(loose[tris].mean(1) > 0.5)], full.shape)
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
    # the run through the centre turns into a sliver just above the crotch
    # (thighs that touch): everything beside it would look like arm, so the
    # torso ends where the run gets much narrower than at the waist
    wd = torso_iv[:, 1] - torso_iv[:, 0]
    ref = wd[int(0.30 * REF_HEIGHT):int(0.40 * REF_HEIGHT)]
    ref = ref[~np.isnan(ref)]
    if len(ref):
        w_ref = float(np.median(ref))
        for r in range(int(0.40 * REF_HEIGHT), min(crotch_row, int(0.80 * REF_HEIGHT))):
            if not np.isnan(wd[r]) and wd[r] < 0.6 * w_ref:
                crotch_row = r
                torso_iv[r:] = np.nan
                break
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
    armpit_sil = list(armpit)
    col, row = px[:, 0], px[:, 1]
    ri = np.clip(np.floor(row).astype(int), 0, rows - 1)
    left = col < cx
    # arms that touch the torso in the front view but are apart in 3D
    arm = np.zeros(n_vert)
    for s, sel_side in ((0, left), (1, ~left)):
        ap, xs = armpit[s], xa[s]
        sl_ap = None if (sl is None or tpose[s]) else sl_info["armpit"][s]
        if sl_ap is not None:
            # the front view never showed a gap: take the armpit and torso edge from the slices
            ap, xs = sl_ap, sl_info["xa"][s]
            armpit[s] = ap
        if ap is None:
            continue
        # shoulder: outside the armpit torso edge, from 8 % above the armpit
        reach = 0.16 if tpose[s] else 0.08
        shoulder = (ri >= ap - int(reach * REF_HEIGHT)) & (ri < ap)
        out_edge = (col < xs) if s == 0 else (col > xs)
        if sl is not None and not tpose[s]:
            out_edge = out_edge & ~sl_info["sure_torso"]   # the slices saw it on the torso
        arm += (sel_side & shoulder & out_edge)
        if tpose[s]:
            # raised arms are above the armpit; only hanging parts (a thumb, a sleeve) reach a little
            # below it, and they sit well outside the torso
            below = (ri >= ap) & (ri < ap + int(0.12 * REF_HEIGHT))
            far = (col < xs - 0.03 * REF_HEIGHT) if s == 0 else (col > xs + 0.03 * REF_HEIGHT)
            arm += (sel_side & below & far)
            continue
        # below the armpit, down to the crotch: outside the torso run of the front view,
        # or a loop of its own in the slices
        mid = (ri >= (armpit_sil[s] if armpit_sil[s] is not None else ap)) & (ri < crotch_row)
        iv = torso_iv[ri]
        outside = (col < iv[:, 0] - 0.5) if s == 0 else (col > iv[:, 1] + 0.5)
        arm += (sel_side & mid & outside & ~np.isnan(iv[:, 0]))
        if sl_ap is not None:
            arm += sl * (sel_side & (ri >= sl_ap))
        # hands below the crotch: outside the leg area, down to 68 %
        if crotch_row < rows:
            low = (ri >= crotch_row) & (ri < int(0.68 * REF_HEIGHT))
            arm += (sel_side & low & _outside_legs(full, ri, col, cx, s, crotch_row))
    arm = np.clip(arm, 0, 1)
    arm[loose] = 0.0
    arm = _whole_arm_pieces(arm, tris, ri, left, armpit, tpose, n_vert, weld)
    arm = smooth_on_mesh(arm, tris, n_vert, iters=2, weld=weld)
    arm = (arm > 0.5).astype(float)
    return arm, {"armpit": tuple(armpit), "xa": tuple(xa), "crotch_row": crotch_row, "tpose": tuple(tpose),
                 "slice_armpit": tuple(sl_info["armpit"]), "loose": loose}


def _whole_arm_pieces(arm, tris, ri, left, armpit, tpose, n_vert, weld=None):
    """Below the armpit an arm is usually its own piece of surface. Where
    most of such a piece is already taken as arm, take all of it, so a thumb
    resting on the thigh or the far side of a wrist goes with its hand
    instead of being torn from it."""
    if len(tris) == 0:
        return arm
    out = arm.copy()
    for s, sel_side in ((0, left), (1, ~left)):
        if armpit[s] is None or tpose[s]:
            continue
        below = sel_side & (ri >= armpit[s] + int(0.01 * REF_HEIGHT))
        e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
        e = e[below[e[:, 0]] & below[e[:, 1]]]
        lab0 = None
        if weld is not None:
            w = np.asarray(weld)
            first = np.full(int(w.max()) + 1, n_vert, np.int64)
            np.minimum.at(first, w, np.arange(n_vert))
            lab0 = np.minimum(np.arange(n_vert), first[w])
        lab = mesh_components(n_vert, e[:, 0], e[:, 1], lab0) if len(e) else np.arange(n_vert)
        ids = lab[below]
        tot = np.bincount(ids, minlength=n_vert)
        armc = np.bincount(ids, weights=(arm[below] > 0.5).astype(float), minlength=n_vert)
        # a piece that is mostly arm, and not the torso itself
        good = (armc > 0.6 * tot) & (tot > 0)
        take = below & good[lab]
        out[take] = 1.0
    return out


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
        # the leg is the widest run on this side of the centre (not a sliver at the crotch, not a hand)
        cand = rr[rr[:, 0] <= cx] if side == 0 else rr[rr[:, 1] >= cx]
        if len(cand):
            leg_iv[r] = cand[np.argmax(cand[:, 1] - cand[:, 0])]
    for r, (a, b) in leg_iv.items():
        sel = ri == r
        # a hand hangs on the outer side of its leg, never between the legs
        res[sel] = (col[sel] < a - 0.5) if side == 0 else (col[sel] > b + 0.5)
    return res


# ------------------------------------------------------------ 3D slices
def _slice_contours(px, zpx, tris, y, tmin=None, tmax=None):
    """Points along the cut of the mesh by the horizontal plane at row y,
    as (col, depth) in pixels."""
    rows = px[:, 1]
    tu = rows[tris]
    if tmin is None:
        tmin, tmax = tu.min(1), tu.max(1)
    m = (tmin < y) & (tmax > y)
    if not m.any():
        return np.zeros((0, 2))
    tt = tris[m]
    uu = tu[m]
    P = np.stack([px[:, 0], zpx], 1)
    pts = np.full((len(tt), 3, 2), np.nan)
    for e, (i, j) in enumerate(((0, 1), (1, 2), (2, 0))):
        ua, ub = uu[:, i], uu[:, j]
        cr = (ua - y) * (ub - y) < 0
        f = (y - ua[cr]) / (ub[cr] - ua[cr])
        pa, pb = P[tt[cr, i]], P[tt[cr, j]]
        pts[cr, e] = pa + f[:, None] * (pb - pa)
    ok = ~np.isnan(pts[:, :, 0])
    two = ok.sum(1) == 2
    pts, ok = pts[two], ok[two]
    order = np.argsort(~ok, axis=1, kind="stable")[:, :2]
    p0 = pts[np.arange(len(pts)), order[:, 0]]
    p1 = pts[np.arange(len(pts)), order[:, 1]]
    return p0, p1


def _components(cells):
    """8-connected components of a set of integer cells. Returns {cell: id}."""
    lab = {}
    n = 0
    for c in cells:
        if c in lab:
            continue
        stack = [c]
        lab[c] = n
        while stack:
            a, b = stack.pop()
            for da in (-1, 0, 1):
                for db in (-1, 0, 1):
                    q = (a + da, b + db)
                    if q in cells and q not in lab:
                        lab[q] = n
                        stack.append(q)
        n += 1
    return lab, n


def slice_arm_weight(px, zpx, tris, cx, r_lo, r_hi, step=6, cell=4.0):
    """Arms that hang close to the body, and loose parts such as hair, found in 3D.

    Seen from the front an arm or a lock of hair can overlap the torso, but
    cut the mesh horizontally and each is still its own loop next to the
    torso's. The torso is the loop that spans the centre line (below the
    crotch, the biggest loop on each side). An arm is followed upwards from
    its hand, the outermost loop low down, loop by loop to where it joins the
    torso (the armpit). Any other loop beside the body is loose: hair, a
    strap, a sleeve end. Returns per-vertex arm 0/1 and info with the armpit
    row and torso edge per side, a per-vertex loose mask and a sure-torso
    mask."""
    n_vert = len(px)
    arm = np.zeros(n_vert)
    loose = np.zeros(n_vert, bool)
    sure_torso = np.zeros(n_vert, bool)   # on the torso loop in a slice where that side's arm is apart
    empty = {"armpit": (None, None), "xa": (None, None), "sure_torso": sure_torso, "loose": loose}
    if len(tris) == 0 or r_hi <= r_lo:
        return arm, empty
    rows = px[:, 1]
    tu = rows[tris]
    keep = (tu.max(1) >= r_lo - step) & (tu.min(1) <= r_hi + step)
    tris = tris[keep]
    # triangles sorted by their top row, so each cut looks at a short run of them
    tu = rows[tris]
    tmin_all, tmax_all = tu.min(1), tu.max(1)
    order = np.argsort(tmin_all, kind="stable")
    tris, tmin_all, tmax_all = tris[order], tmin_all[order], tmax_all[order]
    reach = float((tmax_all - tmin_all).max()) if len(tris) else 0.0
    vsel = np.nonzero((rows >= r_lo - step) & (rows <= r_hi + step))[0]
    vrow = rows[vsel]
    ccx = cx / cell
    H = REF_HEIGHT / cell        # body height in cells
    tw_ref = None                # torso loop width at the waist and hips
    slices = []                  # per cut: row, labels, loop info, body loops, torso edges
    for r in range(int(r_lo), int(r_hi), step):
        y = r + 0.5
        a_ = np.searchsorted(tmin_all, y - reach - 1)
        b_ = np.searchsorted(tmin_all, y)
        res = _slice_contours(px, zpx, tris[a_:b_], y, tmin_all[a_:b_], tmax_all[a_:b_])
        if not isinstance(res, tuple):
            continue
        p0, p1 = res
        if len(p0) < 8:
            continue
        seg = np.linalg.norm(p1 - p0, axis=1)
        k = np.clip(np.ceil(seg / (0.5 * cell)).astype(int), 1, 200)
        rep = np.repeat(np.arange(len(p0)), k)
        start = np.repeat(np.cumsum(k) - k, k)
        f = (np.arange(len(rep)) - start) / np.repeat(k, k)
        pts = p0[rep] + f[:, None] * (p1[rep] - p0[rep])
        cl = np.unique(np.floor(pts / cell).astype(np.int64), axis=0)
        cells = set(map(tuple, cl.tolist()))
        lab, n = _components(cells)
        if n < 2:
            continue
        info = {}
        for c, i in lab.items():
            a = info.setdefault(i, [c[0], c[0], 0, 0.0, 0.0])
            a[0] = min(a[0], c[0])
            a[1] = max(a[1], c[0])
            a[2] += 1
            a[3] += c[0]
            a[4] += c[1]
        for a in info.values():
            a[3] /= a[2]
            a[4] /= a[2]
        spans = [i for i, a in info.items() if a[0] <= ccx <= a[1]]
        body_ids = set(spans)
        sliver = False
        torso = None
        if spans:
            torso = max(spans, key=lambda i: info[i][2])
            tw = info[torso][1] - info[torso][0]
            # just above the crotch the loop through the centre can be a sliver between the thighs
            sliver = tw_ref is not None and tw < 0.6 * tw_ref
            if 0.30 * REF_HEIGHT <= r < 0.45 * REF_HEIGHT and not sliver:
                tw_ref = tw if tw_ref is None else max(tw_ref, tw)
        if spans and not sliver:
            ta, tb = info[torso][0], info[torso][1]
        else:
            if r < 0.40 * REF_HEIGHT:
                continue
            # below the crotch: the body is the biggest loop on each side (the thighs)
            for s_ in (0, 1):
                side_ids = [i for i, a in info.items() if i not in spans and (a[3] < ccx) == (s_ == 0)]
                if side_ids:
                    body_ids.add(max(side_ids, key=lambda i: info[i][2]))
            if not body_ids:
                continue
            ta = min(info[i][0] for i in body_ids)
            tb = max(info[i][1] for i in body_ids)
        side_loops = [[], []]
        for i, a in info.items():
            if i in body_ids or a[2] < 6:
                continue
            if a[1] < ccx:
                side_loops[0].append(i)
            elif a[0] > ccx:
                side_loops[1].append(i)
        slices.append(dict(r=r, y=y, lab=lab, cl=cl, info=info, body=body_ids, ta=ta, tb=tb, side=side_loops))
    if not slices:
        return arm, empty
    armpit = [None, None]
    xa = [None, None]
    arm_loops = [dict() for _ in slices]   # slice index -> set of loop ids per side
    for s in (0, 1):
        # the hand: the lowest cut, between 35 % and the bottom of the range, whose
        # outermost loop on this side reaches past the body
        start = None
        for k in range(len(slices) - 1, -1, -1):
            sl_ = slices[k]
            if sl_["r"] < 0.35 * REF_HEIGHT:
                break
            ids = sl_["side"][s]
            if not ids:
                continue
            out = min(ids, key=lambda i: sl_["info"][i][0]) if s == 0 else max(ids, key=lambda i: sl_["info"][i][1])
            a = sl_["info"][out]
            body_edge = sl_["ta"] if s == 0 else sl_["tb"]
            reach_out = (a[0] <= body_edge + 0.01 * H) if s == 0 else (a[1] >= body_edge - 0.01 * H)
            if reach_out and max(a[1] - a[0], 1) <= 0.12 * H:
                start = (k, out)
                break
        if start is None:
            continue
        k, cur = start
        a0 = slices[k]["info"][cur]
        prev = [i for i in slices[k]["side"][s]
                if np.hypot(slices[k]["info"][i][3] - a0[3], slices[k]["info"][i][4] - a0[4]) <= 0.05 * H]
        arm_loops[k].setdefault(s, set()).update(prev)
        misses = 0
        top = k
        for j in range(k - 1, -1, -1):
            sl_ = slices[j]
            ids = sl_["side"][s]
            pinfo = slices[top]["info"]
            wts = np.array([pinfo[i][2] for i in prev], float)
            pc = (np.array([[pinfo[i][3], pinfo[i][4]] for i in prev]) * wts[:, None]).sum(0) / wts.sum()
            pdia = max(max(pinfo[i][1] for i in prev) - min(pinfo[i][0] for i in prev), 0.02 * H)
            # a hand splits into fingers: take every loop within the arm's reach
            R = max(0.04 * H, 0.9 * pdia)
            best = []
            for i in ids:
                a = sl_["info"][i]
                d = np.hypot(a[3] - pc[0], a[4] - pc[1])
                if d <= R:
                    best.append((d, i))
            if not best:
                misses += 1
                if misses > 3:
                    break
                continue
            pick = [i for d, i in best]
            arm_loops[j].setdefault(s, set()).update(pick)
            prev, top, misses = pick, j, 0
        armpit[s] = slices[top]["r"]
        # torso edge at the armpit: the narrowest just below it, so hair or a strap that
        # touches both torso and arm in one cut doesn't push it out
        below = [j for j in range(top, min(len(slices), top + 5)) if s in arm_loops[j]] or [top]
        if s == 0:
            xa[s] = max(slices[j]["ta"] for j in below) * cell
        else:
            xa[s] = (min(slices[j]["tb"] for j in below) + 1) * cell
    # label the vertices of each cut: 0 body, 1 arm, 2 loose
    for k, sl_ in enumerate(slices):
        arms_here = set().union(*arm_loops[k].values()) if arm_loops[k] else set()
        # loose: other loops that hang against the body (hair, straps); loops far out are
        # hands or raised arms the walk missed, and are left to the front-view rules
        near_body = 0.03 * H
        loose_ids = {i for i in set(sl_["side"][0]) | set(sl_["side"][1])
                     if sl_["info"][i][0] <= sl_["tb"] + near_body and sl_["info"][i][1] >= sl_["ta"] - near_body}
        loose_ids -= arms_here
        # a loop right next to an arm loop is a finger or the far side of the hand, not hair
        if arms_here and loose_ids:
            inf = sl_["info"]
            ac = [(inf[i][3], inf[i][4]) for i in arms_here]
            loose_ids = {i for i in loose_ids
                         if min(np.hypot(inf[i][3] - a, inf[i][4] - b) for a, b in ac) > 0.05 * H}
        if not arms_here and not loose_ids:
            continue
        lab, cl = sl_["lab"], sl_["cl"]
        lo = cl.min(0) - 3
        hi = cl.max(0) + 4
        grid = -np.ones(tuple(hi - lo), np.int8)
        for c, i in lab.items():
            grid[c[0] - lo[0], c[1] - lo[1]] = 1 if i in arms_here else (2 if i in loose_ids else 0)
        for _ in range(3):
            g = grid
            nb = [np.zeros(g.shape, bool) for _ in range(3)]
            for da in (-1, 0, 1):
                for db in (-1, 0, 1):
                    sh = np.roll(np.roll(g, da, 0), db, 1)
                    for v in range(3):
                        nb[v] |= sh == v
            e_ = g < 0
            grid = np.where(e_ & nb[0], 0, np.where(e_ & nb[1], 1, np.where(e_ & nb[2], 2, g))).astype(np.int8)
        near = np.abs(vrow - sl_["y"]) <= step / 2 + 0.5
        vi = vsel[near]
        c0 = np.floor(px[vi, 0] / cell).astype(np.int64) - lo[0]
        c1 = np.floor(zpx[vi] / cell).astype(np.int64) - lo[1]
        inside = (c0 >= 0) & (c1 >= 0) & (c0 < grid.shape[0]) & (c1 < grid.shape[1])
        g = np.full(len(vi), -1, np.int8)
        g[inside] = grid[c0[inside], c1[inside]]
        arm[vi[g == 1]] = 1.0
        loose[vi[g == 2]] = True
        on_side = np.where(px[vi, 0] < cx, 0 in arm_loops[k], 1 in arm_loops[k])
        sure_torso[vi[(g == 0) & on_side]] = True
    return arm, {"armpit": tuple(armpit), "xa": tuple(xa), "sure_torso": sure_torso, "loose": loose}


# ------------------------------------------------------------ light copy
PROXY_ABOVE = 600_000      # triangles: measure denser meshes on a lighter copy
PROXY_TARGET = 300_000     # about this many vertices in the copy


def mesh_components(n, a, b, lab=None):
    """Connected components of a graph with n vertices and edges (a, b).
    Returns, per vertex, the smallest vertex index in its component."""
    lab = np.arange(n, dtype=np.int64) if lab is None else lab.copy()
    for _ in range(500):
        lab = lab[lab]
        m = np.minimum(lab[a], lab[b])
        new = lab.copy()
        np.minimum.at(new, a, m)
        np.minimum.at(new, b, m)
        new = np.minimum(new, new[new])
        if np.array_equal(new, lab):
            break
        lab = new
    while True:
        nl = lab[lab]
        if np.array_equal(nl, lab):
            break
        lab = nl
    return lab


def _split_by_surface(cell, tris, verts, weld=None):
    """Split each grid cell into the pieces of surface that are joined inside
    it. Two thighs, or a hand and a hip, that touch can share a cell, and
    merging them would glue them together once the reshape moves them
    apart. Returns a group id per vertex, numbered from 0."""
    n = len(cell)
    lab = np.arange(n, dtype=np.int64)
    # vertices at the same position (UV seams) belong together
    w = weld_index(verts) if weld is None else weld
    first = np.full(int(w.max()) + 1 if n else 0, n, np.int64)
    np.minimum.at(first, w, np.arange(n))
    lab = np.minimum(lab, first[w])
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    e = e[cell[e[:, 0]] == cell[e[:, 1]]]
    lab = mesh_components(n, e[:, 0], e[:, 1], lab)
    _, idx = np.unique(lab, return_inverse=True)
    return idx.ravel()


class Proxy:
    """A lighter copy of a dense mesh for measuring and display.

    Vertices are merged on a grid (vertex clustering). Each copy vertex is
    the mean of the originals in its cell, so any reshaped original mesh
    maps to its copy with reduce(). The reshape itself is still worked out
    and saved on every original vertex."""

    def __init__(self, verts, tris, target=None, progress=None):
        target = PROXY_TARGET if target is None else target
        if len(tris) > 50_000:
            try:
                self._from_simplified(verts, tris, target, progress)
                return
            except Exception as e:   # noqa: BLE001 - fall back to the grid
                if e.__class__.__name__ == "Cancelled":
                    raise
                log.warning("Couldn't simplify for the lighter copy (%s); merging on a grid instead", e)
        lo = verts.min(0)
        span = float(np.ptp(verts, 0).max()) or 1.0
        weld = weld_index(verts)
        n = 900
        # pick the grid from the cell count first (cheap), then split cells into surface pieces
        for attempt in range(3):
            for _ in range(8):
                cell = span / n
                q = np.floor((verts - lo) / cell).astype(np.int64)
                key = (q[:, 0] * (n + 2) + q[:, 1]) * (n + 2) + q[:, 2]
                uniq, idx = np.unique(key, return_inverse=True)
                if len(uniq) <= target * 1.05 or n <= 30:
                    break
                n = max(30, int(n * min(np.sqrt(target / len(uniq)), 0.8) * 0.97))
            idx = _split_by_surface(idx.ravel(), tris, verts, weld)
            n_groups = int(idx.max()) + 1 if len(idx) else 0
            if n_groups <= target * 1.4 or n <= 30:
                break
            n = max(30, int(n * min(np.sqrt(target / n_groups), 0.9)))
        self.idx = idx.astype(np.int64)
        self.count = np.bincount(self.idx).astype(np.float64)
        self.n = len(self.count)
        self.cell = cell
        t = self.idx[tris]
        ok = (t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])
        t = t[ok]
        if len(t):
            # drop repeats but keep each face's winding, for shading
            _, first = np.unique(np.sort(t, axis=1), axis=0, return_index=True)
            t = t[np.sort(first)]
        self.tris = t.astype(np.int64)
        self.weld = np.arange(self.n)

    def _from_simplified(self, verts, tris, target, progress):
        """The copy made by edge collapses (as Compress does): a clean surface with no
        holes or folds, and each copy vertex stands for the originals collapsed into it."""
        from .lowpoly import _simplify_in_child
        from .progress import ensure
        weld = weld_index(verts)
        nw = int(weld.max()) + 1
        first = np.zeros(nw, np.int64)
        first[weld[::-1]] = np.arange(len(weld))[::-1]
        pts = verts[first].astype(np.float32)
        f = weld[tris]
        f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])].astype(np.int32)
        reduction = max(0.0, 1.0 - target / max(len(f), 1))
        _, pf, mapping = _simplify_in_child(pts, f, reduction, ensure(progress), want_map=True,
                                            text="Making a lighter copy for the 3D view")
        self.idx = np.asarray(mapping, np.int64)[weld]
        self.n = int(self.idx.max()) + 1
        self.count = np.maximum(np.bincount(self.idx, minlength=self.n).astype(np.float64), 1)
        self.cell = 0.0
        t = np.asarray(pf, np.int64)
        t = t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])]
        self.tris = t
        self.weld = np.arange(self.n)

    def reduce(self, verts):
        out = np.empty((self.n, verts.shape[1]))
        for k in range(verts.shape[1]):
            out[:, k] = np.bincount(self.idx, weights=verts[:, k], minlength=self.n) / self.count
        return out

    def reduce_scalar(self, w):
        if w is None:
            return None
        return np.bincount(self.idx, weights=np.asarray(w, float), minlength=self.n) / self.count

    def expand(self, w):
        return None if w is None else np.asarray(w)[self.idx]
