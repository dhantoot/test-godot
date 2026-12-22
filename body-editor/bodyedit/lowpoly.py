"""Low-poly copy of a dense model (e.g. a 1-5M triangle Tripo GLB).

1. The surface is simplified with quadric edge collapse (fast-simplification)
   down to the target triangle count, on welded positions so UV seams don't
   hold it back.
2. The low-poly mesh gets new UVs (xatlas).
3. The base-colour texture is baked: every texel of the new atlas looks up the
   nearest point of the original surface and copies its colour.

The result is written as a GLB (mesh, normals, UVs, one baked PNG texture)
or as a Mixamo zip (OBJ + MTL + PNG).
"""
from __future__ import annotations

import json
import os
import struct
import zlib

import numpy as np

from . import logs
from .progress import Cancelled, checkpoint, ensure

log = logs.log

DEFAULT_TRIANGLES = 26500   # the app reads the user's value from settings


# ------------------------------------------------------------ images
def decode_image(data):
    """PNG/JPEG bytes -> HxWx4 uint8 (via Qt, which the app ships)."""
    from PySide6 import QtGui
    img = QtGui.QImage.fromData(data)
    if img.isNull():
        return None
    img = img.convertToFormat(QtGui.QImage.Format_RGBA8888)
    w, h = img.width(), img.height()
    ptr = img.constBits()
    arr = np.frombuffer(ptr, np.uint8, count=img.sizeInBytes()).reshape(h, img.bytesPerLine())[:, :w * 4]
    return arr.reshape(h, w, 4).copy()


def encode_png(rgba):
    """HxWx3/4 uint8 -> PNG bytes (no extra libraries)."""
    h, w, c = rgba.shape
    ctype = 6 if c == 4 else 2
    raw = b"".join(b"\x00" + rgba[y].tobytes() for y in range(h))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, ctype, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


# ------------------------------------------------------------ source data
def source_surface(session):
    """World vertices (current shape), triangles, per-vertex UV and texture
    index, and the decoded base-colour images of the open model."""
    sc = session.scene
    verts = np.asarray(session.current, float)
    tris = session.tris
    uv = np.zeros((len(verts), 2))
    tex_of = -np.ones(len(verts), np.int64)
    images = []
    if sc.kind == "glb":
        g = sc.glb
        offs, _ = sc.offsets()
        img_index = {}
        for p, o in zip(sc.parts, offs):
            prim = p.glb_prim
            n = len(p.local)
            if "TEXCOORD_0" in prim.get("attributes", {}):
                uv[o:o + n] = g.read(prim["attributes"]["TEXCOORD_0"])[:, :2]
            mi = prim.get("material")
            if mi is None:
                continue
            bct = g.json["materials"][mi].get("pbrMetallicRoughness", {}).get("baseColorTexture")
            if bct is None:
                continue
            ti = bct["index"]
            if ti not in img_index:
                data, _ = g.image_bytes(ti)
                im = decode_image(data) if data else None
                img_index[ti] = len(images) if im is not None else -1
                if im is not None:
                    images.append(im)
            tex_of[o:o + n] = img_index[ti]
    return verts, tris, uv, tex_of, images


def base_colour_factor(session):
    sc = session.scene
    if sc.kind != "glb":
        return [0.8, 0.8, 0.8, 1.0]
    for m in sc.glb.json.get("materials", []):
        f = m.get("pbrMetallicRoughness", {}).get("baseColorFactor")
        if f:
            return f
    return [1.0, 1.0, 1.0, 1.0]


# ------------------------------------------------------------ steps
def simplify(verts, tris, target, progress=None):
    import fast_simplification
    from .measure import weld_index
    pr = ensure(progress)
    pr(0.0, "Welding the surface")
    w = weld_index(verts)
    first = np.zeros(int(w.max()) + 1, np.int64)
    first[w[::-1]] = np.arange(len(w))[::-1]
    pts = verts[first].astype(np.float32)
    f = w[tris]
    ok = (f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])
    f = f[ok].astype(np.int32)
    if len(f) <= target:
        return pts.astype(float), f.astype(np.int64)
    pr(0.1, f"Simplifying {len(f):,} triangles to about {target:,}")
    reduction = 1.0 - target / len(f)
    v2 = f2 = None
    if len(f) > CHILD_ABOVE:
        try:
            v2, f2 = _simplify_in_child(pts, f, reduction, pr)
        except Cancelled:
            raise
        except Exception as e:   # no child process here: do it in this thread instead
            log.warning("Simplifying in a separate process didn't work (%s); doing it here", e)
    if v2 is None:
        v2, f2 = fast_simplification.simplify(pts, f, target_reduction=reduction, agg=7)
    pr(1.0)
    return clean(np.asarray(v2, float), np.asarray(f2, np.int64))


CHILD_ABOVE = 200_000   # triangles: simplify bigger meshes in a child process


def _simplify_child(conn):
    try:
        job = conn.recv()
        pts, f, reduction = job[:3]
        want_map = len(job) > 3 and job[3]
        import fast_simplification
        if want_map:
            v2, f2, coll = fast_simplification.simplify(pts, f, target_reduction=reduction, agg=7,
                                                        return_collapses=True)
            v2, f2, mapping = fast_simplification.replay_simplification(pts, f, coll)
            msg = ("ok", np.asarray(v2, np.float32), np.asarray(f2, np.int64), np.asarray(mapping, np.int64))
        else:
            v2, f2 = fast_simplification.simplify(pts, f, target_reduction=reduction, agg=7)
            msg = ("ok", np.asarray(v2, np.float32), np.asarray(f2, np.int64))
    except BaseException as e:   # noqa: BLE001 - report anything to the parent
        msg = ("error", f"{e.__class__.__name__}: {e}", None)
    try:
        conn.send(msg)
    except OSError:              # the parent stopped listening (Cancel): nothing to do
        pass
    finally:
        conn.close()


def _simplify_in_child(pts, f, reduction, pr, want_map=False, text=None):
    """The simplifier is one long native call that can't be interrupted and holds the
    interpreter, so the window would freeze and Cancel would wait. In a child process
    the window keeps drawing, and Cancel ends the child at once."""
    import multiprocessing as mp
    import time
    import threading
    ctx = mp.get_context("spawn")
    parent, child = ctx.Pipe(duplex=True)
    proc = ctx.Process(target=_simplify_child, args=(child,), daemon=True)
    proc.start()
    child.close()

    def feed():   # the mesh goes over in the background, so Cancel works meanwhile
        try:
            parent.send((pts, f, reduction, want_map))
        except OSError:
            pass
    threading.Thread(target=feed, daemon=True, name="simplify-feed").start()
    t0 = time.perf_counter()
    try:
        while True:
            checkpoint()
            if parent.poll(0.1):
                msg = parent.recv()
                if msg[0] != "ok":
                    raise RuntimeError(msg[1])
                return msg[1:]
            if not proc.is_alive() and not parent.poll(0.2):
                raise RuntimeError(f"the simplifying process ended early (code {proc.exitcode})")
            pr(None, (text or f"Simplifying {len(f):,} triangles to about "
                              f"{int(round(len(f) * (1 - reduction))):,}") + f" ({int(time.perf_counter() - t0)} s)")
    except BaseException:
        proc.terminate()      # Cancel or an error: end the child now
        raise
    finally:
        parent.close()
        proc.join(timeout=5)
        if proc.is_alive():
            proc.kill()


def _collapse_tiny(v, f, size, limit=5e-4):
    """Merge the corners of triangles far smaller than the rest (all edges under
    `limit` of the model's size) into one point; the triangle then disappears without
    leaving a hole, and its neighbours close over it."""
    if len(f) == 0:
        return v, f
    e = np.stack([np.linalg.norm(v[f[:, 1]] - v[f[:, 0]], axis=1),
                  np.linalg.norm(v[f[:, 2]] - v[f[:, 1]], axis=1),
                  np.linalg.norm(v[f[:, 0]] - v[f[:, 2]], axis=1)], 1)
    tiny = e.max(1) < limit * size
    if not tiny.any():
        return v, f
    from .measure import mesh_components
    t = f[tiny]
    a = np.concatenate([t[:, 0], t[:, 1]])
    b = np.concatenate([t[:, 1], t[:, 2]])
    lab = mesh_components(len(v), a, b)
    v = v.copy()
    cnt = np.bincount(lab, minlength=len(v)).astype(float)
    for k in range(3):
        v[:, k] = (np.bincount(lab, weights=v[:, k], minlength=len(v)) / np.maximum(cnt, 1))[lab]
    log.info("Merged %d tiny triangles into points", int(tiny.sum()))
    return v, lab[f]


def clean(v, f):
    """Merge tiny triangles away, drop triangles that are degenerate (repeated corners) or
    so thin they have no area, and vertices nothing uses any more."""
    size0 = float(np.ptp(v, axis=0).max()) if len(v) else 1.0
    v, f = _collapse_tiny(v, f, size0 or 1.0)
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]
    if len(f) == 0:
        return v, f
    e1, e2 = v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]
    area2 = np.linalg.norm(np.cross(e1, e2), axis=1)
    longest = np.max(np.stack([np.linalg.norm(e1, axis=1), np.linalg.norm(e2, axis=1),
                               np.linalg.norm(v[f[:, 2]] - v[f[:, 1]], axis=1)], 1), axis=1)
    # height of the triangle under its longest edge, against the model's size
    size = float(np.ptp(v, axis=0).max()) or 1.0
    keep = area2 / np.maximum(longest, 1e-30) > 1e-6 * size
    dropped = int((~keep).sum())
    f = f[keep]
    used = np.zeros(len(v), bool)
    used[f.ravel()] = True
    remap = -np.ones(len(v), np.int64)
    remap[used] = np.arange(int(used.sum()))
    if dropped:
        log.info("Removed %d degenerate or zero-area triangles", dropped)
    return v[used], remap[f]


def unwrap(v, f, progress=None):
    import xatlas
    pr = ensure(progress)
    pr(0.0, "Laying out new UVs")
    vmap, idx, uvs = xatlas.parametrize(v.astype(np.float32), f.astype(np.uint32))
    pr(1.0)
    return np.asarray(vmap, np.int64), np.asarray(idx, np.int64), np.asarray(uvs, float)


def vertex_normals(v, f):
    n = np.zeros_like(v)
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    for k in range(3):
        np.add.at(n, f[:, k], fn)
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)


def _sample(img, uv):
    """Bilinear colour lookup; glTF UV origin is top-left."""
    h, w = img.shape[:2]
    x = np.mod(uv[:, 0], 1.0) * w - 0.5
    y = np.mod(uv[:, 1], 1.0) * h - 0.5
    x0 = np.floor(x).astype(np.int64)
    y0 = np.floor(y).astype(np.int64)
    fx, fy = (x - x0)[:, None], (y - y0)[:, None]
    x0, y0 = np.mod(x0, w), np.mod(y0, h)
    x1, y1 = np.mod(x0 + 1, w), np.mod(y0 + 1, h)
    c = (img[y0, x0] * (1 - fx) * (1 - fy) + img[y0, x1] * fx * (1 - fy)
         + img[y1, x0] * (1 - fx) * fy + img[y1, x1] * fx * fy)
    return c


def bake(low_v, low_f, low_uv, hi_v, hi_uv, hi_tex, images, size, colour, progress=None):
    """Base-colour texture for the low-poly atlas from the original."""
    from scipy.spatial import cKDTree
    pr = ensure(progress)
    out = np.zeros((size, size, 4), np.float64)
    filled = np.zeros((size, size), bool)
    if not images:
        out[...] = np.array(colour) * 255
        return out.astype(np.uint8)
    pr(0.0, "Indexing the original surface")
    has = hi_tex >= 0
    tree = cKDTree(hi_v[has])
    imgs = [im.astype(np.float32) for im in images]
    hi_uv_t, hi_tex_t = hi_uv[has], hi_tex[has]
    # rasterize the low-poly triangles in UV space, a batch at a time
    pr(0.15, "Baking the texture")
    uvp = low_uv * size - 0.5
    T = len(low_f)
    batch = 4000
    for s0 in range(0, T, batch):
        f = low_f[s0:s0 + batch]
        a, b, c = uvp[f[:, 0]], uvp[f[:, 1]], uvp[f[:, 2]]
        lo = np.floor(np.minimum(np.minimum(a, b), c)).astype(np.int64)
        hi = np.ceil(np.maximum(np.maximum(a, b), c)).astype(np.int64)
        lo = np.clip(lo, 0, size - 1)
        hi = np.clip(hi, 0, size - 1)
        wx, wy = hi[:, 0] - lo[:, 0] + 1, hi[:, 1] - lo[:, 1] + 1
        cnt = wx * wy
        tid = np.repeat(np.arange(len(f)), cnt)
        start = np.repeat(np.cumsum(cnt) - cnt, cnt)
        k = np.arange(cnt.sum()) - start
        px = lo[tid, 0] + k % wx[tid]
        py = lo[tid, 1] + k // wx[tid]
        # barycentric coordinates of the texel centre
        p = np.stack([px, py], 1).astype(float)
        v0, v1 = b[tid] - a[tid], c[tid] - a[tid]
        v2 = p - a[tid]
        den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
        den = np.where(np.abs(den) < 1e-12, 1e-12, den)
        l1 = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
        l2 = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
        l0 = 1 - l1 - l2
        eps = -0.02   # a little past the edge, so seams don't show gaps
        inside = (l0 >= eps) & (l1 >= eps) & (l2 >= eps)
        tid, px, py = tid[inside], px[inside], py[inside]
        l0, l1, l2 = l0[inside], l1[inside], l2[inside]
        ff = f[tid]
        pos = (low_v[ff[:, 0]] * l0[:, None] + low_v[ff[:, 1]] * l1[:, None] + low_v[ff[:, 2]] * l2[:, None])
        _, near = tree.query(pos, k=1)
        col = np.zeros((len(near), 4))
        for ii, img in enumerate(imgs):
            m = hi_tex_t[near] == ii
            if m.any():
                col[m] = _sample(img, hi_uv_t[near[m]])
        out[py, px] = col
        filled[py, px] = True
        pr(0.15 + 0.75 * min(1.0, (s0 + batch) / T))
    # grow the edges of each UV island a few texels, so mip-maps don't bleed background in
    pr(0.92, "Padding the texture")
    for _ in range(8):
        if filled.all():
            break
        acc = np.zeros_like(out)
        n = np.zeros(filled.shape)
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            sf = np.roll(np.roll(filled, dy, 0), dx, 1)
            so = np.roll(np.roll(out, dy, 0), dx, 1)
            acc += so * sf[..., None]
            n += sf
        grow = ~filled & (n > 0)
        out[grow] = acc[grow] / n[grow][:, None]
        filled |= grow
    out[~filled] = out[filled].mean(0) if filled.any() else 128
    out[..., 3] = 255
    pr(1.0)
    return np.clip(out, 0, 255).astype(np.uint8)


# ------------------------------------------------------------ writers
def write_glb(path, v, n, uv, f, png, colour=(1, 1, 1, 1), name="lowpoly"):
    v = v.astype(np.float32)
    n = n.astype(np.float32)
    uv = uv.astype(np.float32)
    idx = f.astype(np.uint32 if len(v) > 65535 else np.uint16).ravel()
    blobs, views, accs = [], [], []
    off = 0

    def add(data, target=None):
        nonlocal off
        b = data.tobytes()
        pad = (-len(b)) % 4
        blobs.append(b + b"\x00" * pad)
        view = {"buffer": 0, "byteOffset": off, "byteLength": len(b)}
        if target:
            view["target"] = target
        views.append(view)
        off += len(b) + pad
        return len(views) - 1

    def acc(view, ctype, count, typ, mn=None, mx=None):
        a = {"bufferView": view, "componentType": ctype, "count": count, "type": typ}
        if mn is not None:
            a["min"], a["max"] = mn, mx
        accs.append(a)
        return len(accs) - 1

    p_acc = acc(add(v, 34962), 5126, len(v), "VEC3", v.min(0).tolist(), v.max(0).tolist())
    n_acc = acc(add(n, 34962), 5126, len(n), "VEC3")
    t_acc = acc(add(uv, 34962), 5126, len(uv), "VEC2")
    i_acc = acc(add(idx, 34963), 5125 if idx.dtype == np.uint32 else 5123, len(idx), "SCALAR")
    img_view = add(np.frombuffer(png, np.uint8))
    gltf = {
        "asset": {"version": "2.0", "generator": "Body Shape Editor"},
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "name": name}],
        "meshes": [{"name": name, "primitives": [{"attributes": {"POSITION": p_acc, "NORMAL": n_acc,
                                                                 "TEXCOORD_0": t_acc},
                                                  "indices": i_acc, "material": 0}]}],
        "materials": [{"name": name, "pbrMetallicRoughness": {"baseColorTexture": {"index": 0},
                                                              "baseColorFactor": [1, 1, 1, float(colour[3])],
                                                              "metallicFactor": 0.0, "roughnessFactor": 0.8}}],
        "textures": [{"sampler": 0, "source": 0}],
        "samplers": [{"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071}],
        "images": [{"bufferView": img_view, "mimeType": "image/png"}],
        "accessors": accs, "bufferViews": views, "buffers": [{"byteLength": off}],
    }
    js = json.dumps(gltf, separators=(",", ":")).encode()
    js += b" " * ((-len(js)) % 4)
    binb = b"".join(blobs)
    total = 12 + 8 + len(js) + 8 + len(binb)
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(struct.pack("<III", 0x46546C67, 2, total))
        fh.write(struct.pack("<II", len(js), 0x4E4F534A) + js)
        fh.write(struct.pack("<II", len(binb), 0x004E4942) + binb)
    os.replace(tmp, path)
    return path


def write_mixamo_zip(path, v, n, uv, f, png):
    import tempfile
    import zipfile
    base = os.path.splitext(os.path.basename(path))[0]
    lines = [f"mtllib {base}.mtl", "o body"]
    lines += ["v %.6f %.6f %.6f" % tuple(p) for p in v]
    lines += ["vt %.6f %.6f" % (t[0], 1.0 - t[1]) for t in uv]
    lines += ["vn %.5f %.5f %.5f" % tuple(q) for q in n]
    lines.append("usemtl body")
    lines += ["f %d/%d/%d %d/%d/%d %d/%d/%d" % (a + 1, a + 1, a + 1, b + 1, b + 1, b + 1, c + 1, c + 1, c + 1)
              for a, b, c in f]
    mtl = f"newmtl body\nKd 1 1 1\nmap_Kd {base}.png\n"
    tmp = path + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(base + ".obj", "\n".join(lines) + "\n")
        z.writestr(base + ".mtl", mtl)
        z.writestr(base + ".png", png)
    os.replace(tmp, path)
    return path


# ------------------------------------------------------------ all together
def make_lowpoly(session, path, target=DEFAULT_TRIANGLES, tex_size=2048, progress=None):
    """Write a low-poly copy of the model's current shape to path (.glb, or
    .zip for Mixamo). Returns a dict with what was made."""
    pr = ensure(progress)
    with logs.step("low-poly", target=target, tex=tex_size, out=os.path.basename(path)):
        pr(0.0, "Reading the model and its texture")
        hv, ht, huv, htex, images = source_surface(session)
        colour = base_colour_factor(session)
        log.info("Low-poly from %d vertices, %d triangles, %d texture(s)", len(hv), len(ht), len(images))
        v, f = simplify(hv, ht, int(target), progress=pr.sub(0.05, 0.45))
        log.info("Simplified to %d vertices, %d triangles", len(v), len(f))
        vmap, f2, uv = unwrap(v, f, progress=pr.sub(0.45, 0.55))
        nrm = vertex_normals(v, f)
        v2, n2 = v[vmap], nrm[vmap]
        img = bake(v2, f2, uv, hv, huv, htex, images, tex_size, colour, progress=pr.sub(0.55, 0.92))
        pr(0.93, "Saving")
        png = encode_png(img[..., :3])
        if path.lower().endswith(".zip"):
            write_mixamo_zip(path, v2, n2, uv, f2, png)
        else:
            write_glb(path, v2, n2, uv, f2, png, colour)
        pr(1.0, "Saved")
        res = {"path": path, "triangles": int(len(f2)), "vertices": int(len(v2)),
               "from_triangles": int(len(ht)), "textured": bool(images)}
        log.info("Low-poly written: %s", res)
        return res
