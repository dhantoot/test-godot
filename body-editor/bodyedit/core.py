"""The editing session the GUI and the command line both drive."""
from __future__ import annotations

import numpy as np

from . import measure as M
from . import pose
from . import scene as S
from .bands import BANDS
from .deform import Deformer


class Session:
    def __init__(self, path, up="auto", apose_angle=45.0, use_apose=True, depth_strength=1.0):
        self.scene = S.load(path)
        if not self.scene.parts:
            raise ValueError("No mesh found in the file.")
        self.up = up
        self.apose_angle = apose_angle
        self.use_apose = use_apose
        self.depth_strength = depth_strength
        self.rest = self.scene.world_vertices()
        self.tris = self.scene.triangles()
        self.weld = M.weld_index(self.rest)
        self.prepare()

    # --------------------------------------------------------------- setup
    def prepare(self):
        sc = self.scene
        self.frame = M.choose_frame(self.rest, sc.up_hint, sc.up_sign, self.up)
        self.posed = bool(self.use_apose and pose.needs_apose(sc, self.frame))
        self.heads = np.array([b.head for b in sc.bones]) if sc.bones else np.zeros((0, 3))
        mverts = self.measure_pose(self.rest, self.heads)
        if sc.has_skin:
            arm = sc.arm_weight()
            self.base = M.measure(mverts, self.tris, self.frame, arm_w=arm, arm_source="rig")
            self.arm_soft = arm
        else:
            self.base = M.measure(mverts, self.tris, self.frame, weld=self.weld)
            self.arm_soft = M.smooth_on_mesh(self.base.arm_w, self.tris, len(self.rest), iters=4, weld=self.weld)
        roots = None
        if sc.has_skin:
            roots = {}
            for r, _, side, _ in pose.arm_chains(sc, self.frame):
                x, u, _ = self.frame.split(self.heads[r][None])
                roots[side] = (float(x[0]), float(u[0]))
        self.deformer = Deformer(self.rest, self.frame, self.base, self.arm_soft, roots, self.depth_strength)
        self.factors = {n: 1.0 for n, *_ in BANDS if n != 22}
        self.stance_px = 0.0
        self.current = self.rest
        self.current_heads = self.heads
        self.current_meas = self.base

    def measure_pose(self, verts, heads):
        if self.posed:
            return pose.apose(self.scene, verts, self.frame, self.apose_angle, heads=heads)
        return verts

    @property
    def widths(self):
        return self.base.widths

    # ------------------------------------------------------------- editing
    def deform(self, factors, stance_px):
        self.deformer.depth_strength = self.depth_strength
        new, jac = self.deformer.apply(factors, stance_px)
        heads = self.heads
        if len(heads):
            arm = np.array([1.0 if b.is_arm else 0.0 for b in self.scene.bones])
            heads, _ = self.deformer.apply(factors, stance_px, pts=self.heads, pts_arm=arm)
        return new, jac, heads

    def preview(self, factors, stance_px=0.0):
        """Fast: one pass with these scale factors."""
        self.factors, self.stance_px = dict(factors), stance_px
        self.current, self.current_jac, self.current_heads = self.deform(factors, stance_px)
        return self.current

    def remeasure(self, verts=None, heads=None):
        verts = self.current if verts is None else verts
        heads = self.current_heads if heads is None else heads
        mv = self.measure_pose(verts, heads)
        self.current_meas = M.measure(mv, self.tris, self.frame, arm_w=self.base.arm_w
                                      if self.base.arm_w is not None else None, geometric_arms=False)
        return self.current_meas

    def solve(self, targets, iterations=8):
        """targets: {band: px}. Finds scale factors that hit the targets,
        re-measuring after each pass. Returns the final measurement."""
        base = self.base.widths
        f = {}
        for n, *_ in BANDS:
            if n == 22:
                continue
            t = targets.get(n)
            f[n] = (t / base[n]) if (t and base.get(n)) else 1.0
        st = (targets[22] - base[22]) if targets.get(22) and base.get(22) else 0.0
        meas = None
        for _ in range(iterations):
            self.preview(f, st)
            meas = self.remeasure()
            done = True
            for n in f:
                t = targets.get(n)
                got = meas.widths.get(n, 0)
                if t and got > 0:
                    if abs(got - t) > 0.6:
                        done = False
                    f[n] = float(np.clip(f[n] * t / got, 0.25, 4.0))
            if targets.get(22) and meas.widths.get(22):
                if abs(meas.widths[22] - targets[22]) > 0.6:
                    done = False
                st += targets[22] - meas.widths[22]
            if done:
                break
        self.preview(f, st)
        return self.remeasure()

    def reset(self):
        self.preview({n: 1.0 for n in self.factors}, 0.0)
        self.current_meas = self.base

    # -------------------------------------------------------------- export
    def export(self, path, move_joints=True):
        """Write the reshaped model. The source file is read again so each
        export starts from the original and edits are never applied twice."""
        import os
        sc = S.load(self.scene.path)
        if sc.kind == "glb" and os.path.splitext(path)[1].lower() == ".fbx":
            # GLB -> FBX goes through a temporary OBJ (keeps UVs and base textures)
            from . import gltf_io
            sc.set_world_vertices(self.rest)
            tmp_obj = os.path.splitext(path)[0] + "_mesh.obj"
            gltf_io.write_obj(sc, tmp_obj)
            sc = S.load(tmp_obj)
            if getattr(self, "rig", None) is None:
                from . import autorig
                autorig.obj_to_fbx(sc, 1)
        if getattr(self, "rig", None) is not None:
            from . import autorig
            autorig.attach(sc, self.rig, self.current, self.current_rig_joints())
        sc.set_world_vertices(self.current, getattr(self, "current_jac", None))
        if (move_joints and getattr(self, "rig", None) is None and sc.has_skin and sc.kind == "fbx"
                and len(self.current_heads) == len(sc.bones)):
            sc.move_bones(self.current_heads)
        sc.save(path)
        return sc

    def export_mixamo_zip(self, path):
        """A zip Mixamo's uploader takes: the reshaped OBJ with its .mtl and
        textures (or the FBX when the source is FBX)."""
        import os
        import shutil
        import tempfile
        import zipfile
        src = self.scene.path
        base = os.path.splitext(os.path.basename(path))[0]
        with tempfile.TemporaryDirectory() as tmp:
            if self.scene.kind == "glb":
                from . import gltf_io
                out = os.path.join(tmp, base + ".obj")
                sc = S.load(src)
                sc.set_world_vertices(self.current)
                gltf_io.write_obj(sc, out)
                files = [os.path.join(tmp, f) for f in os.listdir(tmp)]
            elif self.scene.kind == "obj":
                out = os.path.join(tmp, base + ".obj")
                sc = S.load(src)
                sc.set_world_vertices(self.current, getattr(self, "current_jac", None))
                # flatten the .mtl and its textures next to the OBJ, as Mixamo expects
                sd = os.path.dirname(os.path.abspath(src))
                files = [out]
                for li, line in enumerate(sc.obj_text):
                    if not line.startswith("mtllib "):
                        continue
                    mtl = line[7:].strip()
                    mp = os.path.join(sd, mtl)
                    if not os.path.isfile(mp):
                        continue
                    sc.obj_text[li] = "mtllib " + os.path.basename(mtl)
                    md = os.path.dirname(mp)
                    lines = []
                    for ml in open(mp, encoding="utf-8", errors="replace").read().splitlines():
                        bits = ml.strip().split(None, 1)
                        if len(bits) == 2 and bits[0].lower().startswith(("map_", "bump", "disp", "norm")):
                            opts = bits[1].split()
                            tex = opts[-1]
                            tp = tex if os.path.isabs(tex) else os.path.join(md, tex)
                            name = os.path.basename(tex)
                            if os.path.isfile(tp) and not os.path.exists(os.path.join(tmp, name)):
                                shutil.copy(tp, os.path.join(tmp, name))
                                files.append(os.path.join(tmp, name))
                            ml = bits[0] + " " + " ".join(opts[:-1] + [name])
                        lines.append(ml)
                    mo = os.path.join(tmp, os.path.basename(mtl))
                    with open(mo, "w", encoding="utf-8", newline="\n") as f:
                        f.write("\n".join(lines) + "\n")
                    files.append(mo)
                with open(out, "w", encoding="utf-8", newline="\n") as f:
                    f.write("\n".join(sc.obj_text) + "\n")
            else:
                out = os.path.join(tmp, base + ".fbx")
                self.export(out)
                files = [out]
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
                for fp in files:
                    z.write(fp, os.path.basename(fp))
        return path

    def current_rig_joints(self):
        return self.current_heads

    def autorig(self):
        """Build a basic rig for an unrigged model and use it from now on."""
        from . import autorig
        if self.scene.has_skin:
            raise ValueError("This model already has a rig.")
        keep_f, keep_st = dict(self.factors), self.stance_px
        rig = autorig.build(self)
        self.rig = rig
        autorig.as_scene_rig(self.scene, rig)
        self.prepare()
        self.preview(keep_f, keep_st)  # keep any reshaping done before rigging
        self.current_meas = self.remeasure()
        return rig
