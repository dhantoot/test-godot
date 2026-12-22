"""Minimal GLB (binary glTF 2.0) support: read meshes, write positions back.

Positions and normals are changed in place inside the binary chunk, so
everything else in the file (materials, textures, any rig) stays as it was.
"""
from __future__ import annotations

import json
import os
import struct

import numpy as np

from . import xform

_COMP = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
_NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


class GLB:
    def __init__(self, path):
        data = open(path, "rb").read()
        magic, ver, length = struct.unpack_from("<4sII", data, 0)
        if magic != b"glTF":
            raise ValueError("Not a binary glTF (.glb) file")
        pos = 12
        self.json = None
        self.bin = b""
        self.extra_chunks = []
        while pos < length:
            clen, ctype = struct.unpack_from("<II", data, pos)
            chunk = data[pos + 8:pos + 8 + clen]
            if ctype == 0x4E4F534A:
                self.json = json.loads(chunk.decode("utf-8"))
            elif ctype == 0x004E4942:
                self.bin = bytearray(chunk)
            else:
                self.extra_chunks.append((ctype, chunk))
            pos += 8 + clen
        self.path = path

    # ------------------------------------------------------------ access
    def _view(self, acc_i):
        acc = self.json["accessors"][acc_i]
        bv = self.json["bufferViews"][acc["bufferView"]]
        dtype = np.dtype(_COMP[acc["componentType"]])
        nc = _NCOMP[acc["type"]]
        stride = bv.get("byteStride") or dtype.itemsize * nc
        start = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
        return acc, dtype, nc, stride, start

    def read(self, acc_i):
        acc, dtype, nc, stride, start = self._view(acc_i)
        n = acc["count"]
        if "bufferView" not in acc:
            return np.zeros((n, nc))
        raw = np.frombuffer(self.bin, dtype=np.uint8, count=stride * (n - 1) + dtype.itemsize * nc, offset=start)
        out = np.lib.stride_tricks.as_strided(raw, shape=(n, nc * dtype.itemsize), strides=(stride, 1))
        vals = np.ascontiguousarray(out).view(dtype).reshape(n, nc).astype(np.float64)
        if acc.get("normalized"):
            info = np.iinfo(dtype) if dtype.kind in "iu" else None
            if info:
                vals = vals / info.max
        return vals

    def write(self, acc_i, values):
        acc, dtype, nc, stride, start = self._view(acc_i)
        if dtype != np.float32:
            raise ValueError("Only float positions can be edited")
        vals = np.ascontiguousarray(np.asarray(values, dtype=np.float32).reshape(-1, nc))
        n = len(vals)
        if n:
            if not isinstance(self.bin, bytearray):
                self.bin = bytearray(self.bin)
            buf = np.frombuffer(self.bin, dtype=np.uint8)
            rows = np.lib.stride_tricks.as_strided(buf[start:], shape=(n, 4 * nc), strides=(stride, 1),
                                                   writeable=True)
            rows[:] = vals.view(np.uint8).reshape(n, 4 * nc)
        if acc["type"] == "VEC3" and len(vals):
            acc["min"] = [float(v) for v in vals.min(0)]
            acc["max"] = [float(v) for v in vals.max(0)]

    def node_worlds(self):
        nodes = self.json.get("nodes", [])
        parent = {}
        for i, n in enumerate(nodes):
            for c in n.get("children", []):
                parent[c] = i
        cache = {}

        def local(n):
            if "matrix" in n:
                return np.array(n["matrix"], float).reshape(4, 4).T
            t = xform.translate(n.get("translation", [0, 0, 0]))
            q = n.get("rotation", [0, 0, 0, 1])
            x, y, z, w = q
            r = np.eye(4)
            r[:3, :3] = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                         [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                         [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
            return t @ r @ xform.scale(n.get("scale", [1, 1, 1]))

        def world(i):
            if i in cache:
                return cache[i]
            m = local(nodes[i])
            if i in parent:
                m = world(parent[i]) @ m
            cache[i] = m
            return m

        return [world(i) for i in range(len(nodes))]

    def save(self, path):
        js = json.dumps(self.json, separators=(",", ":")).encode("utf-8")
        js += b" " * ((4 - len(js) % 4) % 4)
        b = bytes(self.bin)
        b += b"\x00" * ((4 - len(b) % 4) % 4)
        chunks = [struct.pack("<II", len(js), 0x4E4F534A) + js]
        if b:
            chunks.append(struct.pack("<II", len(b), 0x004E4942) + b)
        for ctype, c in self.extra_chunks:
            chunks.append(struct.pack("<II", len(c), ctype) + c)
        body = b"".join(chunks)
        with open(path, "wb") as f:
            f.write(struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body)

    def image_bytes(self, tex_index):
        tex = self.json["textures"][tex_index]
        img = self.json["images"][tex["source"]]
        if "bufferView" in img:
            bv = self.json["bufferViews"][img["bufferView"]]
            o = bv.get("byteOffset", 0)
            return bytes(self.bin[o:o + bv["byteLength"]]), img.get("mimeType", "image/png")
        uri = img.get("uri", "")
        p = os.path.join(os.path.dirname(self.path), uri)
        if os.path.isfile(p):
            return open(p, "rb").read(), "image/png" if uri.lower().endswith("png") else "image/jpeg"
        return None, None


def load_into(sc, path):
    from .scene import Part
    g = GLB(path)
    sc.glb = g
    worlds = g.node_worlds()
    seen = set()
    for ni, node in enumerate(g.json.get("nodes", [])):
        if "mesh" not in node or node["mesh"] in seen:
            continue
        seen.add(node["mesh"])
        mesh = g.json["meshes"][node["mesh"]]
        for pi, prim in enumerate(mesh.get("primitives", [])):
            if prim.get("mode", 4) != 4 or "POSITION" not in prim.get("attributes", {}):
                continue
            pos = g.read(prim["attributes"]["POSITION"])
            if "indices" in prim:
                idx = g.read(prim["indices"]).astype(np.int64).reshape(-1, 3)
            else:
                idx = np.arange(len(pos)).reshape(-1, 3)
            part = Part(mesh.get("name", f"mesh{node['mesh']}") + (f"_{pi}" if pi else ""), pos, worlds[ni], idx)
            part.glb_prim = prim
            sc.parts.append(part)
    sc.up_hint, sc.up_sign = 1, 1   # glTF is always +Y up
    sc.glb_skinned = any("skin" in n for n in g.json.get("nodes", []))


def set_part(sc, part, local, jac_local=None):
    g = sc.glb
    g.write(part.glb_prim["attributes"]["POSITION"], local)
    nacc = part.glb_prim["attributes"].get("NORMAL")
    if nacc is not None and jac_local is not None:
        n = g.read(nacc)
        jt = np.linalg.inv(jac_local).transpose(0, 2, 1)
        new = np.einsum("kij,kj->ki", jt, n)
        new /= np.maximum(np.linalg.norm(new, axis=1, keepdims=True), 1e-12)
        g.write(nacc, new)


def _write_rows(f, fmt, arr, chunk=40000):
    """Write rows of numbers with one format line each, in chunks (fast, and Cancel can stop it)."""
    from .progress import checkpoint
    arr = np.asarray(arr)
    for i in range(0, len(arr), chunk):
        part = arr[i:i + chunk]
        f.write((fmt * len(part)) % tuple(part.ravel().tolist()))
        checkpoint()


def write_obj(sc, path):
    """OBJ (+ .mtl and base-colour textures) from a GLB, e.g. for Mixamo."""
    from .progress import checkpoint
    g = sc.glb
    base = os.path.splitext(path)[0]
    folder = os.path.dirname(os.path.abspath(path))
    mtl_name = os.path.basename(base) + ".mtl"
    mtl = []
    vbase, tbase = 1, 1
    written = {}
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"mtllib {mtl_name}\n")
        for k, p in enumerate(sc.parts):
            checkpoint()
            prim = p.glb_prim
            w = np.asarray(p.world, float)
            f.write(f"o part{k}\n")
            _write_rows(f, "v %.6f %.6f %.6f\n", w)
            uv = None
            if "TEXCOORD_0" in prim["attributes"]:
                uv = np.asarray(g.read(prim["attributes"]["TEXCOORD_0"]), float)
                _write_rows(f, "vt %.6f %.6f\n", np.stack([uv[:, 0], 1.0 - uv[:, 1]], 1))
            mi = prim.get("material")
            mname = f"mat{mi if mi is not None else 'default'}"
            if mname not in written:
                written[mname] = True
                mtl.append(f"newmtl {mname}")
                mtl.append("Kd 0.8 0.8 0.8")
                if mi is not None:
                    pbr = g.json["materials"][mi].get("pbrMetallicRoughness", {})
                    bct = pbr.get("baseColorTexture")
                    if bct is not None:
                        data, mime = g.image_bytes(bct["index"])
                        if data:
                            ext = ".jpg" if mime and "jpeg" in mime else ".png"
                            tname = f"{os.path.basename(base)}_{mname}{ext}"
                            with open(os.path.join(folder, tname), "wb") as tf:
                                tf.write(data)
                            mtl.append(f"map_Kd {tname}")
            f.write(f"usemtl {mname}\n")
            a = np.asarray(p.tris, np.int64) + vbase
            if uv is not None:
                b = np.asarray(p.tris, np.int64) + tbase
                _write_rows(f, "f %d/%d %d/%d %d/%d\n", np.stack([a[:, 0], b[:, 0], a[:, 1], b[:, 1],
                                                                    a[:, 2], b[:, 2]], 1))
            else:
                _write_rows(f, "f %d %d %d\n", a)
            vbase += len(w)
            if uv is not None:
                tbase += len(uv)
    with open(os.path.join(folder, mtl_name), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(mtl) + "\n")
    return path
