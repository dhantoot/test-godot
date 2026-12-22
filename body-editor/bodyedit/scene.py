"""A loaded model: mesh parts in world space, optional skeleton and skin.

FBX and OBJ files are read into the same Scene. Edits go back into the
original file structure, so everything this tool does not touch (UVs,
materials, rig, blendshapes, animation) is written out unchanged.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

import numpy as np

from . import fbx_io
from . import xform
from .fbx_io import Node

ARM_WORDS = ("arm", "hand", "elbow", "wrist", "finger", "thumb", "index", "middle", "ring", "pinky", "palm")


@dataclass
class Part:
    name: str
    local: np.ndarray          # (N,3) vertex positions as stored in the file
    matrix: np.ndarray         # 4x4, local -> world
    tris: np.ndarray           # (M,3) indices into this part
    geom: Node | None = None   # FBX Geometry node
    model: Node | None = None  # FBX Model node
    obj_lines: list | None = None  # OBJ: line numbers of this part's v lines
    node_matrix: np.ndarray | None = None  # FBX: the mesh node's world matrix (no geometric offset)

    @property
    def world(self):
        return xform.apply(self.matrix, self.local)


@dataclass
class Bone:
    name: str
    parent: int
    bind: np.ndarray           # 4x4 global bind matrix
    model: Node | None = None
    clusters: list = field(default_factory=list)  # [(cluster node, part index)]

    @property
    def head(self):
        return self.bind[:3, 3].copy()

    @property
    def is_arm(self):
        n = self.name.lower().split(":")[-1]
        return any(w in n for w in ARM_WORDS) and "armor" not in n


class Scene:
    def __init__(self):
        self.path = ""
        self.kind = ""            # "fbx" or "obj"
        self.doc: fbx_io.FBXDocument | None = None
        self.obj_text: list[str] | None = None
        self.parts: list[Part] = []
        self.bones: list[Bone] = []
        self.skin_idx: np.ndarray | None = None   # (N,4) bone index, -1 if none
        self.skin_w: np.ndarray | None = None     # (N,4)
        self.up_hint: int | None = None           # file's up axis 0/1/2 if known
        self.up_sign: int = 1
        self.unit_scale: float = 1.0

    # ------------------------------------------------------------------ info
    @property
    def has_skin(self):
        return self.skin_idx is not None and len(self.bones) > 0

    def offsets(self):
        out, n = [], 0
        for p in self.parts:
            out.append(n)
            n += len(p.local)
        return out, n

    def world_vertices(self):
        if not self.parts:
            return np.zeros((0, 3))
        return np.concatenate([p.world for p in self.parts])

    def triangles(self):
        offs, _ = self.offsets()
        if not self.parts:
            return np.zeros((0, 3), dtype=np.int64)
        return np.concatenate([p.tris + o for p, o in zip(self.parts, offs)])

    def summary(self):
        _, n = self.offsets()
        t = sum(len(p.tris) for p in self.parts)
        s = f"{os.path.basename(self.path)}: {len(self.parts)} mesh(es), {n:,} vertices, {t:,} triangles"
        limbs = 0
        if self.kind == "fbx" and getattr(self, "ix", None) is not None:
            limbs = sum(1 for o in self.ix.objs.values() if o.name == "Model" and obj_class(o) in RIG_MODEL_CLASSES)
        if self.has_skin:
            s += f", rig with {max(limbs, len(self.bones))} bones ({len(self.bones)} move the skin)"
        elif limbs:
            s += f", skeleton with {limbs} bones (no skin)"
        else:
            s += ", no rig"
        return s

    def arm_weight(self):
        """Per vertex 0..1: how much the skin binds it to arm bones."""
        _, n = self.offsets()
        if not self.has_skin:
            return None
        arm = np.array([b.is_arm for b in self.bones] + [False])
        idx = np.where(self.skin_idx < 0, len(self.bones), self.skin_idx)
        return (self.skin_w * arm[idx]).sum(1)

    # ---------------------------------------------------------- write back
    def set_world_vertices(self, world, normal_mats=None):
        """Store new world positions. normal_mats: optional (N,3,3) world
        Jacobians used to keep the stored normals pointing the right way."""
        from .progress import checkpoint
        offs, _ = self.offsets()
        for p, o in zip(self.parts, offs):
            checkpoint()
            n = len(p.local)
            inv = np.linalg.inv(p.matrix)
            p.local = xform.apply(inv, world[o:o + n])
            jac = None if normal_mats is None else normal_mats[o:o + n]
            if self.kind == "fbx" and p.geom is not None:
                p.geom.set_array("Vertices", p.local.reshape(-1))
                if jac is not None:
                    _fbx_update_normals(p, jac)
            elif self.kind == "glb":
                from . import gltf_io
                jl = None
                if jac is not None:
                    a = p.matrix[:3, :3]
                    jl = np.linalg.inv(a)[None] @ jac @ a[None]
                gltf_io.set_part(self, p, p.local, jl)
            elif self.kind == "obj":
                for k, (li, v) in enumerate(zip(p.obj_lines, p.local)):
                    self.obj_text[li] = "v %.6f %.6f %.6f" % tuple(v) + _obj_tail(self.obj_text[li])
                    if k % 50000 == 0:
                        checkpoint()

    def move_bones(self, new_heads):
        """Move skinned joints to new world positions (rotations kept) and
        update everything that stores them: the joints' local translation,
        the clusters' bind matrices, the bind pose and translation keys."""
        if self.kind != "fbx" or not self.bones:
            return
        ix = self.ix
        old = {b.model.props[0].get(): b.bind for b in self.bones}
        new = {}
        for b, h in zip(self.bones, new_heads):
            g = b.bind.copy()
            g[:3, 3] = h
            new[b.model.props[0].get()] = g
        cache = {}

        def anc_bone(model):
            p = ix.model_parent(model)
            while p is not None and p.props[0].get() not in old:
                p = ix.model_parent(p)
            return p

        def new_world(model):
            mid = model.props[0].get()
            if mid in new:
                return new[mid]
            a = anc_bone(model)
            w = ix.world(model, cache)
            if a is None:
                return w
            aid = a.props[0].get()
            return new[aid] @ np.linalg.inv(old[aid]) @ w

        def old_world(model):
            mid = model.props[0].get()
            return old[mid] if mid in old else ix.world(model, cache)

        for b in self.bones:
            mid = b.model.props[0].get()
            parent = ix.model_parent(b.model)
            g_old, g_new = old[mid], new[mid]
            if parent is not None:
                l_old = np.linalg.inv(old_world(parent)) @ g_old
                l_new = np.linalg.inv(new_world(parent)) @ g_new
            else:
                l_old, l_new = g_old, g_new
            delta = l_new[:3, 3] - l_old[:3, 3]
            if np.abs(delta).max() > 1e-9:
                _p70_add(b.model, "Lcl Translation", delta)
                _anim_translation_add(ix, b.model, delta)
            for clus, _ in b.clusters:
                t_old = clus.array("Transform")
                if t_old is not None:
                    tm = xform.from_fbx_array(t_old)
                    clus.set_array("Transform", xform.to_fbx_array(np.linalg.inv(g_new) @ g_old @ tm))
                if clus.find("TransformLink") is not None:
                    clus.set_array("TransformLink", xform.to_fbx_array(g_new))
            b.bind = g_new
        # bind poses
        for node in self.doc.objects().children:
            if node.name != "Pose":
                continue
            for pn in node.find_all("PoseNode"):
                nid = pn.find("Node").props[0].get()
                if nid in new and pn.find("Matrix") is not None:
                    pn.set_array("Matrix", xform.to_fbx_array(new[nid]))

    def save(self, path):
        ext = os.path.splitext(path)[1].lower()
        if self.kind == "glb":
            from . import gltf_io
            if ext == ".glb":
                self.glb.save(path)
                return
            if ext == ".obj":
                gltf_io.write_obj(self, path)
                return
        if ext == ".fbx":
            if self.doc is None:
                raise ValueError("No FBX data. Add a rig first, or export as OBJ.")
            fbx_io.save(self.doc, path)
        elif ext == ".obj":
            if self.kind == "obj":
                with open(path, "w", encoding="utf-8", newline="\n") as f:
                    f.write("\n".join(self.obj_text) + "\n")
                _copy_mtl(self.path, path, self.obj_text)
            else:
                _write_obj_from_fbx(self, path)
        else:
            raise ValueError("Save as .fbx or .obj")


def _p70_add(model, key, delta):
    p70 = model.find("Properties70")
    if p70 is None:
        p70 = fbx_io.add(model, "Properties70")
    node = model.p70().get(key)
    if node is None:
        fbx_io.add(p70, "P", key, key, "", "A", *[float(v) for v in delta])
        return
    for k in range(3):
        pr = node.props[4 + k]
        pr.value = float(pr.value) + float(delta[k])
        if pr.code in ("I", "L"):
            pr.code = "D"


def _anim_translation_add(ix, model, delta):
    mid = model.props[0].get()
    for cn, prop in ix.children(mid, "AnimationCurveNode"):
        if prop != "Lcl Translation":
            continue
        for k, axis in enumerate("XYZ"):
            dn = cn.p70().get("d|" + axis)
            if dn is not None and len(dn.props) > 4:
                dn.props[4].value = float(dn.props[4].value) + float(delta[k])
                dn.props[4].code = "D"
        for curve, cprop in ix.children(cn.props[0].get(), "AnimationCurve"):
            if not cprop or not cprop.startswith("d|"):
                continue
            k = "XYZ".index(cprop[2])
            kv = curve.find("KeyValueFloat")
            if kv is not None:
                curve.set_array("KeyValueFloat", curve.array("KeyValueFloat") + np.float32(delta[k]))
            dflt = curve.find("Default")
            if dflt is not None and dflt.props:
                dflt.props[0].value = float(dflt.props[0].value) + float(delta[k])


def _obj_tail(line):
    # keep vertex colours written after x y z
    parts = line.split()
    return (" " + " ".join(parts[4:])) if len(parts) > 4 else ""


def _copy_mtl(src, dst, lines):
    """Copy the .mtl files and the textures they name next to the new OBJ, keeping
    relative paths, so the exported OBJ shows its textures wherever it is."""
    import shutil
    sd, dd = os.path.dirname(os.path.abspath(src)), os.path.dirname(os.path.abspath(dst))
    if sd == dd:
        return
    for ln in lines:
        if not ln.startswith("mtllib "):
            continue
        name = ln[7:].strip()
        s = os.path.join(sd, name)
        if not os.path.isfile(s):
            continue
        d = os.path.join(dd, name)
        if not os.path.exists(d):
            os.makedirs(os.path.dirname(d) or dd, exist_ok=True)
            shutil.copy(s, d)
        md = os.path.dirname(s)
        for ml in open(s, encoding="utf-8", errors="replace").read().splitlines():
            bits = ml.strip().split(None, 1)
            if len(bits) == 2 and bits[0].lower().startswith(("map_", "bump", "disp", "norm")):
                tex = bits[1].split()[-1]
                if os.path.isabs(tex):
                    continue
                ts = os.path.join(md, tex)
                td = os.path.join(os.path.dirname(d), tex)
                if os.path.isfile(ts) and not os.path.exists(td):
                    os.makedirs(os.path.dirname(td), exist_ok=True)
                    shutil.copy(ts, td)


# ======================================================================= FBX
def _model_local(model: Node):
    g = model.p70_value
    return xform.fbx_local(
        t=g("Lcl Translation", [0, 0, 0]), r=g("Lcl Rotation", [0, 0, 0]),
        s=g("Lcl Scaling", [1, 1, 1]), order=g("RotationOrder", 0) or 0,
        pre=g("PreRotation", [0, 0, 0]), post=g("PostRotation", [0, 0, 0]),
        roff=g("RotationOffset", [0, 0, 0]), rpiv=g("RotationPivot", [0, 0, 0]),
        soff=g("ScalingOffset", [0, 0, 0]), spiv=g("ScalingPivot", [0, 0, 0]))


def _geometric(model: Node):
    g = model.p70_value
    return (xform.translate(g("GeometricTranslation", [0, 0, 0])) @ xform.euler(g("GeometricRotation", [0, 0, 0]))
            @ xform.scale(g("GeometricScaling", [1, 1, 1])))


def _triangulate(pvi):
    pvi = np.asarray(pvi, dtype=np.int64)
    ends = pvi < 0
    idx = np.where(ends, ~pvi, pvi)
    end_pos = np.nonzero(ends)[0]
    starts = np.concatenate([[0], end_pos[:-1] + 1])
    sizes = end_pos - starts + 1
    tris = []
    for k in range(3, int(sizes.max()) + 1 if len(sizes) else 3):
        sel = starts[sizes == k]
        if not len(sel):
            continue
        for j in range(1, k - 1):
            tris.append(np.stack([idx[sel], idx[sel + j], idx[sel + j + 1]], 1))
    return np.concatenate(tris) if tris else np.zeros((0, 3), dtype=np.int64)


class FBXIndex:
    """Lookup tables for objects and connections of an FBX document."""

    def __init__(self, doc):
        self.doc = doc
        self.objs = {}
        for c in doc.objects().children:
            if c.props:
                self.objs[c.props[0].get()] = c
        self.parent_of = {}     # child id -> [(parent id, kind, prop)]
        self.children_of = {}   # parent id -> [(child id, kind, prop)]
        conns = doc.connections()
        for c in (conns.children if conns else []):
            v = c.prop_values()
            if len(v) < 3:
                continue
            kind, child, parent = v[0], v[1], v[2]
            prop = v[3] if len(v) > 3 else None
            self.parent_of.setdefault(child, []).append((parent, kind, prop))
            self.children_of.setdefault(parent, []).append((child, kind, prop))

    def parents(self, oid, name=None):
        out = []
        for pid, kind, prop in self.parent_of.get(oid, []):
            n = self.objs.get(pid)
            if n is not None and (name is None or n.name == name):
                out.append(n)
        return out

    def children(self, oid, name=None):
        out = []
        for cid, kind, prop in self.children_of.get(oid, []):
            n = self.objs.get(cid)
            if n is not None and (name is None or n.name == name):
                out.append((n, prop))
        return out

    def model_parent(self, model):
        ps = self.parents(model.props[0].get(), "Model")
        return ps[0] if ps else None

    def world(self, model, cache):
        mid = model.props[0].get()
        if mid in cache:
            return cache[mid]
        m = _model_local(model)
        p = self.model_parent(model)
        if p is not None:
            m = self.world(p, cache) @ m
        cache[mid] = m
        return m


def obj_class(node):
    return node.props[2].get() if len(node.props) > 2 else ""


def load_fbx(path) -> Scene:
    doc = fbx_io.load(path)
    sc = Scene()
    sc.path, sc.kind, sc.doc = path, "fbx", doc
    gs = doc.root.find("GlobalSettings")
    if gs is not None:
        up = gs.p70_value("UpAxis")
        if up is not None:
            sc.up_hint = int(up)
            sc.up_sign = int(gs.p70_value("UpAxisSign", 1) or 1)
        sc.unit_scale = float(gs.p70_value("UnitScaleFactor", 1.0) or 1.0)
    ix = FBXIndex(doc)
    sc.ix = ix
    cache = {}
    for oid, node in ix.objs.items():
        if node.name != "Geometry" or obj_class(node) != "Mesh":
            continue
        verts = node.array("Vertices")
        pvi = node.array("PolygonVertexIndex")
        if verts is None or pvi is None or len(verts) < 9:
            continue
        models = ix.parents(oid, "Model")
        if not models:
            continue
        model = models[0]
        nm = ix.world(model, cache)
        mat = nm @ _geometric(model)
        sc.parts.append(Part(fbx_io.object_name(model) or fbx_io.object_name(node),
                             verts.reshape(-1, 3).astype(np.float64), mat, _triangulate(pvi), node, model,
                             node_matrix=nm))
    _load_fbx_skin(sc, ix, cache)
    return sc


def _load_fbx_skin(sc: Scene, ix: FBXIndex, cache):
    bone_index = {}
    per_vertex = [[] for _ in range(sum(len(p.local) for p in sc.parts))]
    offs, _ = sc.offsets()
    found = False
    for pi, part in enumerate(sc.parts):
        gid = part.geom.props[0].get()
        for skin, _ in ix.children(gid, "Deformer"):
            if obj_class(skin) != "Skin":
                continue
            for clus, _ in ix.children(skin.props[0].get(), "Deformer"):
                if obj_class(clus) != "Cluster":
                    continue
                links = [n for n, _ in ix.children(clus.props[0].get(), "Model")]
                if not links:
                    continue
                bone_model = links[0]
                bid = bone_model.props[0].get()
                if bid not in bone_index:
                    tl = clus.array("TransformLink")
                    bind = xform.from_fbx_array(tl) if tl is not None else ix.world(bone_model, cache)
                    bone_index[bid] = len(sc.bones)
                    sc.bones.append(Bone(fbx_io.object_name(bone_model), -1, bind, bone_model))
                b = bone_index[bid]
                sc.bones[b].clusters.append((clus, pi))
                ids = clus.array("Indexes")
                ws = clus.array("Weights")
                if ids is None or ws is None:
                    continue
                found = True
                o = offs[pi]
                for i, w in zip(ids.tolist(), ws.tolist()):
                    if w > 0 and i < len(part.local):
                        per_vertex[o + i].append((w, b))
    if not found:
        sc.bones = []
        return
    # add bones in the hierarchy that have no cluster (e.g. end joints) only
    # as parents: resolve parents among skinned bones by walking up.
    id_of = {b.model.props[0].get(): i for i, b in enumerate(sc.bones)}
    for b in sc.bones:
        p = ix.model_parent(b.model)
        while p is not None and p.props[0].get() not in id_of:
            p = ix.model_parent(p)
        b.parent = id_of[p.props[0].get()] if p is not None else -1
    n = len(per_vertex)
    idx = -np.ones((n, 4), dtype=np.int64)
    wts = np.zeros((n, 4))
    for v, lst in enumerate(per_vertex):
        if not lst:
            continue
        lst.sort(reverse=True)
        lst = lst[:4]
        tot = sum(w for w, _ in lst)
        for k, (w, b) in enumerate(lst):
            idx[v, k] = b
            wts[v, k] = w / tot
    sc.skin_idx, sc.skin_w = idx, wts


def _fbx_update_normals(part: Part, jac):
    """Turn stored normals by the inverse transpose of the local Jacobian."""
    geom = part.geom
    a = part.matrix[:3, :3]
    try:
        a_inv = np.linalg.inv(a)
    except np.linalg.LinAlgError:
        return
    pvi = geom.array("PolygonVertexIndex")
    cp = np.where(pvi < 0, ~pvi, pvi)
    for layer in geom.find_all("LayerElementNormal"):
        nn = layer.find("Normals")
        if nn is None:
            continue
        normals = layer.array("Normals").reshape(-1, 3)
        mapping = (layer.find("MappingInformationType").props[0].get() if layer.find("MappingInformationType") else "")
        ref = (layer.find("ReferenceInformationType").props[0].get() if layer.find("ReferenceInformationType") else "")
        if mapping in ("ByPolygonVertex",):
            owner = cp
            if ref == "IndexToDirect" and layer.find("NormalsIndex") is not None:
                ni = layer.array("NormalsIndex")
                owner_n = np.zeros(len(normals), dtype=np.int64)
                owner_n[ni] = cp[: len(ni)]
                owner = owner_n
        elif mapping in ("ByVertice", "ByVertex", "ByControlPoint"):
            owner = np.arange(len(normals))
        else:
            continue
        owner = owner[: len(normals)]
        if len(owner) < len(normals):
            continue
        j = jac[owner]                      # (K,3,3) world Jacobian
        # world normal transform = inv(J)^T ; in local space: A^T inv(J)^T A^-T
        jt = np.linalg.inv(j).transpose(0, 2, 1)
        m = a.T[None] @ jt @ a_inv.T[None]
        new = np.einsum("kij,kj->ki", m, normals)
        new /= np.maximum(np.linalg.norm(new, axis=1, keepdims=True), 1e-12)
        layer.set_array("Normals", new.reshape(-1))


# ======================================================================= OBJ
def load_obj(path) -> Scene:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        text = f.read().splitlines()
    sc = Scene()
    sc.path, sc.kind, sc.obj_text = path, "obj", text
    from .progress import checkpoint
    verts, vlines = [], []
    faces = []
    for li, line in enumerate(text):
        if li % 100000 == 0:
            checkpoint()
        if line.startswith("v "):
            p = line.split()
            verts.append([float(p[1]), float(p[2]), float(p[3])])
            vlines.append(li)
        elif line.startswith("f "):
            ids = []
            for tok in line.split()[1:]:
                v = int(tok.split("/")[0])
                ids.append(v - 1 if v > 0 else len(verts) + v)
            for j in range(1, len(ids) - 1):
                faces.append((ids[0], ids[j], ids[j + 1]))
    v = np.array(verts, dtype=np.float64).reshape(-1, 3)
    t = np.array(faces, dtype=np.int64).reshape(-1, 3)
    sc.parts.append(Part(os.path.splitext(os.path.basename(path))[0], v, np.eye(4), t, obj_lines=vlines))
    sc.up_hint = None
    return sc


def obj_details(sc: Scene):
    """UVs, normals and polygons of an OBJ, for converting it to FBX."""
    uvs, normals, polys, mats, mat_names = [], [], [], [], []
    from .progress import checkpoint
    current = 0
    for li, line in enumerate(sc.obj_text):
        if li % 100000 == 0:
            checkpoint()
        if line.startswith("vt "):
            p = line.split()
            uvs.append([float(p[1]), float(p[2]) if len(p) > 2 else 0.0])
        elif line.startswith("vn "):
            p = line.split()
            normals.append([float(p[1]), float(p[2]), float(p[3])])
        elif line.startswith("usemtl "):
            name = line[7:].strip()
            if name not in mat_names:
                mat_names.append(name)
            current = mat_names.index(name)
        elif line.startswith("f "):
            poly = []
            nv = len(sc.parts[0].local)
            for tok in line.split()[1:]:
                bits = tok.split("/")
                v = int(bits[0])
                vt = int(bits[1]) if len(bits) > 1 and bits[1] else 0
                vn = int(bits[2]) if len(bits) > 2 and bits[2] else 0
                poly.append((v - 1 if v > 0 else nv + v,
                             (vt - 1 if vt > 0 else len(uvs) + vt) if vt else -1,
                             (vn - 1 if vn > 0 else len(normals) + vn) if vn else -1))
            polys.append(poly)
            mats.append(current)
    mtl = None
    for line in sc.obj_text:
        if line.startswith("mtllib "):
            mtl = os.path.join(os.path.dirname(os.path.abspath(sc.path)), line[7:].strip())
            break
    textures = {}
    if mtl and os.path.isfile(mtl):
        cur = None
        for line in open(mtl, encoding="utf-8", errors="replace").read().splitlines():
            line = line.strip()
            if line.startswith("newmtl "):
                cur = line[7:].strip()
            elif cur and line.lower().startswith("map_kd "):
                textures[cur] = line.split(None, 1)[1].strip()
    return dict(uvs=np.array(uvs).reshape(-1, 2), normals=np.array(normals).reshape(-1, 3), polys=polys,
                mats=mats, mat_names=mat_names or ["Material"], textures=textures)


def _write_obj_from_fbx(sc: Scene, path):
    from .progress import checkpoint
    lines = ["# Written by Body Shape Editor"]
    base = 1
    for p in sc.parts:
        lines.append(f"o {re.sub(r'[^A-Za-z0-9_.-]', '_', p.name) or 'mesh'}")
        checkpoint()
        for v in p.world:
            lines.append("v %.6f %.6f %.6f" % tuple(v))
        checkpoint()
        for t in p.tris:
            lines.append("f %d %d %d" % tuple(t + base))
        base += len(p.local)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")


def load(path) -> Scene:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".fbx":
        return load_fbx(path)
    if ext == ".obj":
        return load_obj(path)
    if ext == ".glb":
        from . import gltf_io
        sc = Scene()
        sc.path, sc.kind = path, "glb"
        gltf_io.load_into(sc, path)
        return sc
    raise ValueError("Open an .obj, .fbx or .glb file")


RIG_MODEL_CLASSES = ("LimbNode", "Limb", "Root")
RIG_OBJECTS = ("Deformer", "Pose", "AnimationStack", "AnimationLayer", "AnimationCurveNode", "AnimationCurve")


def strip_rig(doc) -> dict:
    """Take the skeleton, skin, bind poses and animation out of an FBX
    document, leaving the mesh, its materials and textures. Mixamo's
    Auto-Rigger refuses a file that already has a skeleton it can't map.
    Returns counts of what was removed."""
    ix = FBXIndex(doc)
    remove = set()
    for oid, n in ix.objs.items():
        cls = obj_class(n)
        if n.name in RIG_OBJECTS:
            if n.name == "Deformer" and cls not in ("Skin", "Cluster"):
                continue   # blend shapes stay
            remove.add(oid)
        elif n.name == "Model" and cls in RIG_MODEL_CLASSES:
            remove.add(oid)
        elif n.name == "NodeAttribute" and cls in RIG_MODEL_CLASSES:
            remove.add(oid)
    # empty helpers (Null) that only hold the skeleton go too; ones above a mesh stay
    has_mesh = {}

    def holds_mesh(oid):
        if oid in has_mesh:
            return has_mesh[oid]
        has_mesh[oid] = False
        n = ix.objs.get(oid)
        res = n is not None and n.name == "Model" and obj_class(n) == "Mesh"
        if not res:
            for cid, kind, prop in ix.children_of.get(oid, []):
                c = ix.objs.get(cid)
                if c is not None and c.name == "Model" and holds_mesh(cid):
                    res = True
                    break
        has_mesh[oid] = res
        return res

    for oid, n in ix.objs.items():
        if n.name == "Model" and obj_class(n) == "Null" and not holds_mesh(oid):
            kids = [cid for cid, *_ in ix.children_of.get(oid, []) if ix.objs.get(cid) is not None
                    and ix.objs[cid].name == "Model"]
            if kids and all(k in remove for k in kids):
                remove.add(oid)
                for cid, *_ in ix.children_of.get(oid, []):
                    c = ix.objs.get(cid)
                    if c is not None and c.name == "NodeAttribute":
                        remove.add(cid)
    # attributes of removed models
    for oid in list(remove):
        n = ix.objs.get(oid)
        if n is not None and n.name == "Model":
            for cid, *_ in ix.children_of.get(oid, []):
                c = ix.objs.get(cid)
                if c is not None and c.name == "NodeAttribute":
                    remove.add(cid)
    counts = {}
    objs = doc.objects()
    keep = []
    for c in objs.children:
        if c.props and c.props[0].get() in remove:
            counts[c.name] = counts.get(c.name, 0) + 1
        else:
            keep.append(c)
    objs.children = keep
    conns = doc.connections()
    if conns is not None:
        kept = []
        for c in conns.children:
            v = c.prop_values()
            if len(v) >= 3 and (v[1] in remove or v[2] in remove):
                continue
            kept.append(c)
        conns.children = kept
    # take animation takes out too, and fix the object counts
    takes = doc.root.find("Takes")
    if takes is not None:
        takes.children = [c for c in takes.children if c.name != "Take"]
    d = doc.root.find("Definitions")
    if d is not None:
        total = 0
        for ot in d.find_all("ObjectType"):
            name = ot.props[0].get()
            cnt = ot.find("Count")
            if cnt is not None and name in counts:
                cnt.props[0].value = max(0, int(cnt.props[0].value) - counts[name])
            if cnt is not None:
                total += int(cnt.props[0].value)
        c = d.find("Count")
        if c is not None:
            c.props[0].value = total
    return counts
