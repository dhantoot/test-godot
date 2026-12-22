"""The editing session the GUI and the command line both drive."""
from __future__ import annotations

import os
import time

import numpy as np

from . import logs
from . import measure as M
from . import validate as V
from . import pose
from . import scene as S
from .bands import REF_HEIGHT, BANDS
from .deform import Deformer
from .progress import ensure

log = logs.log


class Session:
    def __init__(self, path, up="auto", apose_angle=45.0, use_apose=True, depth_strength=0.5, progress=None,
                 keep_chest=True, max_change=0.4):
        pr = ensure(progress)
        size = os.path.getsize(path) if os.path.exists(path) else 0
        with logs.step("load", file=os.path.basename(path), bytes=size):
            pr.sub(0, 0.45)(0, f"Checking {os.path.basename(path)}")
            V.check_file(path)
            pr.sub(0, 0.45)(0.05, f"Reading {os.path.basename(path)}")
            t0 = time.perf_counter()
            try:
                self.scene = S.load(path)
            except (V.UserError, MemoryError):
                raise
            except Exception as e:
                log.error("Parser error: %s", logs.text_of(e))
                raise V.UserError(f"{os.path.basename(path)} couldn't be read. It may be damaged, or use a "
                                  "feature this tool doesn't support. The details are in the log.") from e
            self.file_warnings = V.check_scene(self.scene)
            log.info("Parsed %s in %.2f s: %s", self.scene.kind.upper(), time.perf_counter() - t0,
                     self.scene.summary())
            self._log_scene()
            self.up = up
            self.apose_angle = apose_angle
            self.use_apose = use_apose
            self.depth_strength = depth_strength
            self.keep_chest = keep_chest
            self.max_change = max_change  # largest scale change per band (0.4 = 40 %), None = no limit
            self.clamped = {}
            pr.sub(0, 0.45)(0.8, "Building the mesh")
            self.rest = self.scene.world_vertices()
            self.tris = self.scene.triangles()
            self.weld = M.weld_index(self.rest)
            log.info("Mesh: %d vertices (%d distinct positions), %d triangles", len(self.rest),
                     int(self.weld.max()) + 1 if len(self.weld) else 0, len(self.tris))
            self.proxy = None
            if len(self.tris) > M.PROXY_ABOVE:
                pr.sub(0, 0.45)(0.9, "Making a lighter copy for measuring")
                t1 = time.perf_counter()
                self.proxy = M.Proxy(self.rest, self.tris, progress=pr.sub(0.4, 0.45))
                if self.proxy.n > 0.8 * len(self.rest):
                    log.info("The lighter copy saves little here (%d of %d vertices); using the full mesh",
                             self.proxy.n, len(self.rest))
                    self.proxy = None
                if self.proxy is not None:
                    log.info("Dense mesh: measuring and showing a lighter copy (%d vertices, %d triangles, "
                             "grid %s) made in %.2f s; the reshape is still applied to every vertex",
                             self.proxy.n, len(self.proxy.tris),
                             "%.4g" % self.proxy.cell if self.proxy.cell else "none, edge collapses",
                             time.perf_counter() - t1)
            self.prepare(pr.sub(0.45, 1.0))

    def _log_scene(self):
        sc = self.scene
        for p in sc.parts:
            log.info("  mesh %r: %d vertices, %d triangles", p.name, len(p.local), len(p.tris))
        log.info("  file up axis hint: %s (sign %s), unit scale %s", sc.up_hint, sc.up_sign, sc.unit_scale)
        if sc.has_skin:
            arms = sum(b.is_arm for b in sc.bones)
            log.info("  rig: %d skinned bones (%d arm bones), e.g. %s", len(sc.bones), arms,
                     ", ".join(b.name for b in sc.bones[:6]))
            unweighted = int((sc.skin_idx[:, 0] < 0).sum())
            if unweighted:
                log.warning("  %d vertices have no skin weights", unweighted)
        else:
            log.info("  no rig")

    # --------------------------------------------------------------- setup
    def prepare(self, progress=None):
        pr = ensure(progress)
        sc = self.scene
        t0 = time.perf_counter()
        pr(0.0, "Choosing the up axis")
        self.frame = M.choose_frame(self.rest, sc.up_hint, sc.up_sign, self.up)
        self.posed = bool(self.use_apose and pose.needs_apose(sc, self.frame))
        log.info("Frame: up=%s%s lateral=%s depth=%s; arms lowered to A-pose for measuring: %s",
                 "+-"[self.frame.up_sign < 0], "XYZ"[self.frame.up], "XYZ"[self.frame.lat],
                 "XYZ"[self.frame.depth], self.posed)
        self.heads = np.array([b.head for b in sc.bones]) if sc.bones else np.zeros((0, 3))
        if self.posed:
            pr(0.05, "Lowering the arms to an A-pose")
        mverts = self.measure_pose(self.rest, self.heads)
        mp = pr.sub(0.1, 0.9)
        px = self.proxy
        mtris, mweld = (px.tris, px.weld) if px else (self.tris, self.weld)
        if sc.has_skin:
            arm = sc.arm_weight()
            self.base = M.measure(self._m(mverts), mtris, self.frame,
                                  arm_w=px.reduce_scalar(arm) if px else arm, arm_source="rig", progress=mp)
            self.measure_arm = self.base.arm_w
            self.base.arm_w = arm
            self.arm_soft = arm
        else:
            self.base = M.measure(self._m(mverts), mtris, self.frame, weld=mweld, progress=mp)
            pr(0.9, "Smoothing the arm boundary")
            self.measure_arm = self.base.arm_w
            self.measure_loose = self.base.loose_w
            soft = M.smooth_on_mesh(self.base.arm_w, mtris, len(mweld), iters=4, weld=mweld)
            if px:
                self.base.arm_w = px.expand(self.base.arm_w)
                soft = px.expand(soft)
            self.arm_soft = self._soft_shoulders(soft)
        b = self.base
        log.info("Measured in %.2f s: height %.4g units, %.4g px/unit, crotch %s%%, armpit rows %s, arms from %s",
                 time.perf_counter() - t0, b.height, b.k,
                 None if b.crotch_pct is None else round(b.crotch_pct, 1), b.armpit_row, b.arm_source)
        log.info("Widths (px at 2045): %s", ", ".join(f"{n}:{b.widths[n]:.0f}" for n in sorted(b.widths)))
        self.warnings = list(getattr(self, "file_warnings", [])) + V.check_measurement(self)
        for wmsg in self.warnings:
            log.warning("Check: %s", wmsg)
        pr(0.95, "Getting ready to reshape")
        roots = None
        if sc.has_skin:
            roots = {}
            for r, _, side, _ in pose.arm_chains(sc, self.frame):
                x, u, _ = self.frame.split(self.heads[r][None])
                roots[side] = (float(x[0]), float(u[0]))
        self._proxy_rest = None
        leg_side = self._leg_sides()
        self.deformer = Deformer(self.rest, self.frame, self.base, self.arm_soft, roots, self.depth_strength,
                                 getattr(self, "keep_chest", True), leg_side=leg_side)
        self.factors = {n: 1.0 for n, *_ in BANDS if n != 22}
        self.stance_px = 0.0
        self.current = self.rest
        self.current_heads = self.heads
        self.current_meas = self.base
        pr(1.0)

    def _soft_shoulders(self, soft):
        """Above the armpit the arm runs into the shoulder. A sharp edge there
        (arm moves, shoulder scales) leaves a flap, so the arm's share fades in
        over the top of the shoulder instead."""
        b = self.base
        if soft is None or not b.armpit_row or all(a is None for a in b.armpit_row):
            return soft
        x, u, _ = self.frame.split(self.rest)
        t = (b.top - u) * b.k / REF_HEIGHT
        cx = float(b.col_to_x(b.cx))
        out = np.asarray(soft, float).copy()
        from .deform import smoothstep
        for s_, sel in ((0, x < cx), (1, x >= cx)):
            ap = b.armpit_row[s_]
            if ap is None:
                continue
            ta = ap / REF_HEIGHT
            ramp = smoothstep(ta - 0.085, ta - 0.02, t)
            m = sel & (t < ta)
            out[m] *= ramp[m]
        return out

    def _leg_sides(self):
        """Left or right leg for each vertex below the crotch, along the surface."""
        b = self.base
        if not b.crotch_pct:
            return None
        try:
            from .deform import leg_sides
            px = self.proxy
            verts = px.reduce(self.rest) if px else self.rest
            tris = px.tris if px else self.tris
            x, u, _ = self.frame.split(verts)
            t = (b.top - u) * b.k / REF_HEIGHT
            # body only: hands by the thighs are arms and move with the arms
            arm = px.reduce_scalar(self.arm_soft) if px else self.arm_soft
            if arm is not None:
                tris = tris[(arm[tris] < 0.5).all(1)]
            side = leg_sides(x, t, tris, float(b.col_to_x(b.cx)), b.crotch_pct / 100.0, b.height)
            if px:
                side = px.expand(side)
            return side
        except Exception as e:   # never block loading for this
            log.warning("Couldn't sort the legs along the surface: %s", logs.text_of(e))
            return None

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
        self.deformer.keep_chest = getattr(self, "keep_chest", True)
        new, jac = self.deformer.apply(factors, stance_px)
        heads = self.heads
        if len(heads):
            arm = np.array([1.0 if b.is_arm else 0.0 for b in self.scene.bones])
            heads, _ = self.deformer.apply(factors, stance_px, pts=self.heads, pts_arm=arm)
        return new, jac, heads

    # The reshaped full mesh. For a dense mesh, edits only reshape the lighter
    # copy (preview_fast); the full mesh is worked out the first time it is
    # needed (export, auto-rig, a fit's last step).
    @property
    def current(self):
        pend = getattr(self, "_full_pending", None)
        if pend is not None:
            t0 = time.perf_counter()
            self.preview(*pend)
            log.debug("Full mesh reshaped in %.2f s", time.perf_counter() - t0)
        return self._current

    @current.setter
    def current(self, v):
        self._current = v
        self._full_pending = None
        self._view = None

    def preview(self, factors, stance_px=0.0):
        """One pass with these scale factors, on every vertex."""
        self.factors, self.stance_px = dict(factors), stance_px
        new, self.current_jac, self.current_heads = self.deform(factors, stance_px)
        self.current = new
        return new

    def preview_fast(self, factors, stance_px=0.0):
        """Like preview, but for a dense mesh only the lighter copy is
        reshaped, so a slider reacts at once. Returns the vertices to draw."""
        if self.proxy is None or self.posed:
            return self.preview(factors, stance_px)
        self.factors, self.stance_px = dict(factors), stance_px
        self.deformer.depth_strength = self.depth_strength
        self.deformer.keep_chest = getattr(self, "keep_chest", True)
        if getattr(self, "_proxy_rest", None) is None:
            self._proxy_rest = self.proxy.reduce(self.rest)
            self._proxy_arm = self.proxy.reduce_scalar(self.arm_soft)
        pv, _ = self.deformer.apply(factors, stance_px, pts=self._proxy_rest, pts_arm=self._proxy_arm)
        if len(self.heads):
            arm = np.array([1.0 if b.is_arm else 0.0 for b in self.scene.bones])
            self.current_heads, _ = self.deformer.apply(factors, stance_px, pts=self.heads, pts_arm=arm)
        self._full_pending = (dict(factors), stance_px)
        self._view = pv
        return pv

    def view_verts(self):
        """Vertices to draw now: the lighter copy while the full mesh is pending."""
        v = getattr(self, "_view", None)
        return v if v is not None else self._current

    def remeasure(self, verts=None, heads=None, progress=None):
        if verts is None and getattr(self, "_view", None) is not None and self.proxy is not None \
                and not self.posed:
            # measure the reshaped lighter copy directly
            self.current_meas = M.measure(self._view, self.proxy.tris, self.frame, arm_w=self.measure_arm,
                                          geometric_arms=False, progress=progress)
            return self.current_meas
        verts = self.current if verts is None else verts
        heads = self.current_heads if heads is None else heads
        mv = self.measure_pose(verts, heads)
        self.current_meas = M.measure(self._m(mv), self.proxy.tris if self.proxy else self.tris, self.frame,
                                      arm_w=self.measure_arm, loose_w=getattr(self, "measure_loose", None), geometric_arms=False, progress=progress)
        return self.current_meas

    def _m(self, verts):
        """Vertices to measure: the lighter copy's for a dense mesh."""
        return self.proxy.reduce(verts) if self.proxy else verts

    def view_mesh(self, verts):
        """(vertices, triangles) to draw: the lighter copy for a dense mesh."""
        if self.proxy:
            if len(verts) == self.proxy.n:
                return verts, self.proxy.tris
            return self.proxy.reduce(verts), self.proxy.tris
        return verts, self.tris

    def solve(self, targets, iterations=8, progress=None):
        """targets: {band: px}. Finds scale factors that hit the targets,
        re-measuring after each pass. Returns the final measurement."""
        pr = ensure(progress)
        with logs.step("fit", targets=len([t for t in targets.values() if t])):
            log.debug("Targets: %s", {n: round(v, 1) for n, v in targets.items() if v})
            return self._solve(targets, iterations, pr)

    def _solve(self, targets, iterations, pr):
        base = self.base.widths
        f = {}
        for n, *_ in BANDS:
            if n == 22:
                continue
            t = targets.get(n)
            f[n] = (t / base[n]) if (t and base.get(n)) else 1.0
        st = (targets[22] - base[22]) if targets.get(22) and base.get(22) else 0.0
        mc = getattr(self, "max_change", None)
        lo_f, hi_f = (1 - mc, 1 + mc) if mc else (0.25, 4.0)
        f = {n: float(np.clip(v, lo_f, hi_f)) for n, v in f.items()}
        meas = None
        for it in range(iterations):
            step = pr.sub(it / (iterations + 1), (it + 1) / (iterations + 1), prefix=f"Pass {it + 1}")
            step(0, "Reshaping")
            if self.proxy is not None and not self.posed:
                # dense mesh: try the shape on the lighter copy only; the full mesh is done once at the end
                self.deformer.depth_strength = self.depth_strength
                self.deformer.keep_chest = getattr(self, "keep_chest", True)
                if getattr(self, "_proxy_rest", None) is None:
                    self._proxy_rest = self.proxy.reduce(self.rest)
                    self._proxy_arm = self.proxy.reduce_scalar(self.arm_soft)
                pv, _ = self.deformer.apply(f, st, pts=self._proxy_rest, pts_arm=self._proxy_arm)
                meas = M.measure(pv, self.proxy.tris, self.frame, arm_w=self.measure_arm, loose_w=getattr(self, "measure_loose", None), geometric_arms=False,
                                 progress=step.sub(0.2, 1.0))
            else:
                self.preview(f, st)
                meas = self.remeasure(progress=step.sub(0.2, 1.0))
            done = True
            for n in f:
                t = targets.get(n)
                got = meas.widths.get(n, 0)
                if t and got > 0:
                    if abs(got - t) > 1.01:
                        done = False
                    f[n] = float(np.clip(f[n] * t / got, lo_f, hi_f))
            if targets.get(22) and meas.widths.get(22):
                if abs(meas.widths[22] - targets[22]) > 1.01:
                    done = False
                st += targets[22] - meas.widths[22]
            worst = max([abs(meas.widths.get(n, 0) - targets[n]) for n in targets if targets.get(n)] or [0])
            log.info("  pass %d: worst band %.1f px from its target", it + 1, worst)
            if done:
                break
        pr(iterations / (iterations + 1), "Final check")
        self.preview_fast(f, st)
        m = self.remeasure(progress=pr.sub(iterations / (iterations + 1), 1.0))
        off = {n: round(m.widths.get(n, 0) - targets[n], 1) for n in targets
               if targets.get(n) and abs(m.widths.get(n, 0) - targets[n]) > 2}
        # bands held back by the per-band limit
        self.clamped = {n: round(targets[n] / base[n], 2) for n in f
                        if targets.get(n) and base.get(n) and n in off
                        and (f[n] <= lo_f + 1e-6 or f[n] >= hi_f - 1e-6)}
        if self.clamped:
            log.warning("Bands limited to a %d %% change (they asked for x%s): %s", round(100 * (mc or 3)),
                        "/".join(str(v) for v in self.clamped.values()), sorted(self.clamped))
        log.info("Scale per band: %s", ", ".join(f"{n}:{v:.2f}" for n, v in sorted(f.items())))
        if off:
            log.warning("Bands more than 2 px from target (got - target): %s", off)
        log.debug("Scale factors: %s, stance %+.1f px", {n: round(v, 3) for n, v in f.items()}, st)
        return m

    def reset(self):
        self.preview_fast({n: 1.0 for n in self.factors}, 0.0)
        self.current_meas = self.base

    # -------------------------------------------------------------- export
    def export(self, path, move_joints=True, progress=None):
        """Write the reshaped model. The source file is read again so each
        export starts from the original and edits are never applied twice."""
        pr = ensure(progress)
        with logs.step("export", file=path):
            if os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(self.scene.path)):
                raise V.UserError("That is the file you opened. Save under a new name so the original stays safe.")
            folder = os.path.dirname(os.path.abspath(path))
            if not os.path.isdir(folder):
                raise V.UserError(f"The folder {folder} doesn't exist.")
            # written into a folder of its own; if the export turns out to be a single file it
            # moves up and the folder goes, so related files (textures, .mtl) never end up loose
            stem, ext = os.path.splitext(os.path.basename(path))
            work = os.path.join(folder, stem)
            k = 2
            while os.path.exists(work):
                work = os.path.join(folder, f"{stem}_{k}")
                k += 1
            os.makedirs(work)
            inner = os.path.join(work, os.path.basename(path))
            try:
                sc = self._export(inner, move_joints, pr)
            except BaseException:
                import shutil
                shutil.rmtree(work, ignore_errors=True)
                raise
            for f in os.listdir(work):     # the in-between OBJ of a GLB -> FBX conversion
                if f in (stem + "_mesh.obj", stem + "_mesh.mtl"):
                    os.remove(os.path.join(work, f))
            if os.listdir(work) == [os.path.basename(path)] and not os.path.exists(path):
                os.replace(inner, path)
                os.rmdir(work)
                out = path
            else:
                out = inner
                log.info("Export has %d files; they are together in %s", len(os.listdir(work)), work)
            self.last_export_path = out
            log.info("Wrote %s (%d bytes)", out, os.path.getsize(out) if os.path.exists(out) else -1)
            pr(1.0, "Saved")
            return sc

    def _export(self, path, move_joints, pr):
        if os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(self.scene.path)):
            raise V.UserError("That is the file you opened. Save under a new name so the original stays safe.")
        if not os.path.exists(self.scene.path):
            raise V.UserError("The original file was moved or deleted, so it can't be read again for export. "
                              "Put it back, or open it again from its new place.")
        folder = os.path.dirname(os.path.abspath(path))
        if not os.path.isdir(folder):
            raise V.UserError(f"The folder {folder} doesn't exist.")
        pr(0.0, "Reading the original file again")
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
            pr(0.3, "Adding the rig")
            autorig.attach(sc, self.rig, self.current, self.current_rig_joints())
        pr(0.5, "Writing the new vertex positions")
        sc.set_world_vertices(self.current, getattr(self, "current_jac", None))
        if (move_joints and getattr(self, "rig", None) is None and sc.has_skin and sc.kind == "fbx"
                and len(self.current_heads) == len(sc.bones)):
            pr(0.65, "Moving the rig joints")
            moved = np.linalg.norm(self.current_heads - self.heads, axis=1) if len(self.heads) else []
            log.info("Moving %d joints (largest move %.4g units)", int((np.asarray(moved) > 1e-6).sum()),
                     float(np.max(moved)) if len(moved) else 0.0)
            sc.move_bones(self.current_heads)
        pr(0.8, "Saving the file")
        pr.no_cancel()
        ext = os.path.splitext(path)[1].lower()
        if ext in (".fbx", ".glb"):
            # write next to the target, then swap in, so a failed save never leaves half a file
            tmp = os.path.join(os.path.dirname(os.path.abspath(path)),
                               f".{os.path.basename(path)}.{os.getpid()}.tmp{ext}")
            try:
                sc.save(tmp)
                os.replace(tmp, path)
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)
        else:
            sc.save(path)
        return sc

    def export_mixamo_zip(self, path, progress=None):
        """A zip Mixamo's uploader takes: the reshaped OBJ with its .mtl and
        textures (or the FBX when the source is FBX)."""
        pr = ensure(progress)
        with logs.step("export mixamo zip", file=path):
            pr(0.0, "Preparing the Mixamo zip")
            out = self._mixamo_zip(path, pr)
            log.info("Wrote %s (%d bytes)", path, os.path.getsize(path))
            return out

    def _mixamo_zip(self, path, pr):
        import shutil
        if os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(self.scene.path)):
            raise V.UserError("That is the file you opened. Save under a new name.")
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
                # mesh only: Mixamo's Auto-Rigger refuses a file that already has a skeleton
                out = os.path.join(tmp, base + ".fbx")
                pr(0.1, "Writing the mesh without its skeleton")
                sc = S.load(src)
                sc.set_world_vertices(self.current, getattr(self, "current_jac", None))
                removed = S.strip_rig(sc.doc)
                if removed:
                    log.info("Mixamo zip: took out the skeleton, skin and animation: %s", removed)
                sc.save(out)
                files = [out]
            pr(0.75, "Zipping")
            total = sum(os.path.getsize(fp) for fp in files) or 1
            for fp in files:
                log.info("  zip <- %s (%d bytes)", os.path.basename(fp), os.path.getsize(fp))
            # written next to the target first, so a cancel or a crash never leaves half a zip
            part = path + ".part"
            done = 0
            try:
                with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=5) as z:
                    for fp in files:
                        with open(fp, "rb") as src_f, z.open(os.path.basename(fp), "w", force_zip64=True) as dst:
                            while True:
                                chunk = src_f.read(4 << 20)
                                if not chunk:
                                    break
                                dst.write(chunk)
                                done += len(chunk)
                                pr(0.75 + 0.24 * done / total, "Zipping")
                pr.no_cancel()
                os.replace(part, path)
            finally:
                if os.path.exists(part):
                    try:
                        os.remove(part)
                    except OSError:
                        pass
        pr(1.0, "Saved")
        return path

    def skeleton_info(self):
        """(bone count, where it comes from) for the model as it stands; (0, '') for a plain mesh."""
        if getattr(self, "rig", None) is not None:
            return len(self.rig.names), "auto-rig"
        sc = self.scene
        n = 0
        if sc.kind == "fbx" and getattr(sc, "ix", None) is not None:
            n = sum(1 for o in sc.ix.objs.values()
                    if o.name == "Model" and S.obj_class(o) in S.RIG_MODEL_CLASSES)
        if not n and sc.has_skin:
            n = len(sc.bones)
        return n, ("in the file" if n else "")

    def current_rig_joints(self):
        return self.current_heads

    def autorig(self, progress=None):
        """Build a basic rig for an unrigged model and use it from now on."""
        from . import autorig
        pr = ensure(progress)
        if self.scene.has_skin:
            raise ValueError("This model already has a rig.")
        with logs.step("auto-rig"):
            keep_f, keep_st = dict(self.factors), self.stance_px
            pr(0.0, "Placing the joints")
            rig = autorig.build(self, progress=pr.sub(0.0, 0.5))
            for n, p, j in zip(rig.names, rig.parents, rig.joints):
                log.debug("  joint %-26s parent %-3d at %s", n, p, np.round(j, 4).tolist())
            unbound = int((rig.idx[:, 0] < 0).sum())
            log.info("Rig: %d joints, %d vertices weighted%s", len(rig.names), len(rig.idx) - unbound,
                     f", {unbound} without weights" if unbound else "")
            # the session only changes once the rig is complete, so a cancel above leaves it as it was
            self.rig = rig
            autorig.as_scene_rig(self.scene, rig)
            pr.no_cancel()
            self.prepare(pr.sub(0.5, 0.85))
            pr(0.85, "Re-applying your widths")
            self.preview(keep_f, keep_st)  # keep any reshaping done before rigging
            self.current_meas = self.remeasure(progress=pr.sub(0.85, 1.0))
            return rig
