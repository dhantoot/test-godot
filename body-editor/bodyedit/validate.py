"""Checks that turn bad input into clear messages instead of crashes."""
from __future__ import annotations

import os

import numpy as np

SUPPORTED = (".fbx", ".obj", ".glb")


class UserError(Exception):
    """A problem the user can fix; the message is shown as is."""


def check_file(path):
    if not path:
        raise UserError("No file was chosen.")
    if not os.path.exists(path):
        raise UserError(f"The file {os.path.basename(path)} doesn't exist any more.")
    if os.path.isdir(path):
        raise UserError("That is a folder. Choose an .fbx, .obj or .glb file.")
    ext = os.path.splitext(path)[1].lower()
    if ext == ".gltf":
        raise UserError("Text glTF (.gltf) isn't supported. Export the model as binary .glb instead.")
    if ext not in SUPPORTED:
        raise UserError(f"{ext or 'Files without an extension'} can't be opened. "
                        "Choose an .fbx, .obj or .glb file.")
    size = os.path.getsize(path)
    if size == 0:
        raise UserError(f"{os.path.basename(path)} is empty (0 bytes).")
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
    except PermissionError:
        raise UserError(f"Windows won't let the editor read {os.path.basename(path)}. "
                        "Close any program using it, or copy it somewhere else.")
    if ext == ".fbx":
        if not (head.startswith(b"Kaydara FBX Binary") or b"FBXHeaderExtension" in head or b"; FBX" in head):
            raise UserError(f"{os.path.basename(path)} doesn't look like an FBX file.")
        if head.startswith(b"Kaydara FBX Binary") and len(head) >= 27:
            ver = int.from_bytes(head[23:27], "little")
            if ver < 7000:
                raise UserError(f"This FBX is version {ver / 1000:.1f}. Re-export it as FBX 2014 or newer "
                                "(version 7.4 or later).")
    elif ext == ".glb":
        if not head.startswith(b"glTF"):
            raise UserError(f"{os.path.basename(path)} doesn't look like a GLB file.")
    elif ext == ".obj":
        if b"\nv " not in b"\n" + head and b"\nv\t" not in b"\n" + head:
            # vertex lines can come after a long header; look further before giving up
            with open(path, "rb") as f:
                chunk = f.read(16 * 1024 * 1024)
            if b"\nv " not in b"\n" + chunk and b"\nv\t" not in b"\n" + chunk:
                raise UserError(f"{os.path.basename(path)} has no vertices (no 'v' lines).")
    return size


def check_scene(scene):
    """Raise UserError when there is nothing usable; return warnings otherwise."""
    if not scene.parts:
        if scene.kind == "fbx":
            raise UserError("No mesh was found in this FBX. It may hold only a skeleton or an animation.")
        raise UserError("No mesh was found in this file.")
    if sum(len(p.local) for p in scene.parts) < 3:
        raise UserError("The mesh has fewer than 3 vertices, so there is nothing to measure.")
    tris = sum(len(p.tris) for p in scene.parts)
    if tris == 0:
        raise UserError("The mesh has no faces, so it can't be measured.")
    verts = scene.world_vertices()
    if not np.isfinite(verts).all():
        raise UserError("Some vertex positions are broken (not numbers). Re-export the model.")
    ext = np.ptp(verts, axis=0)
    if ext.max() <= 0:
        raise UserError("All vertices sit at one point, so there is nothing to measure.")
    warn = []
    if tris > 2_000_000:
        warn.append(f"Very dense mesh ({tris:,} triangles): measuring and reshaping will be slow.")
    if scene.kind == "obj" and not any(l.startswith("vt ") for l in scene.obj_text):
        warn.append("The OBJ has no UVs, so textures won't map. The shape still edits fine.")
    if scene.kind == "fbx":
        if not any(p.geom.find("LayerElementUV") is not None for p in scene.parts):
            warn.append("The FBX has no UVs, so textures won't map. The shape still edits fine.")
        if not any(p.geom.find("LayerElementNormal") is not None for p in scene.parts):
            warn.append("The FBX has no normals; most engines compute them on import.")
    if scene.kind == "glb":
        if not any("TEXCOORD_0" in p.glb_prim.get("attributes", {}) for p in scene.parts):
            warn.append("The GLB has no UVs, so textures won't map. The shape still edits fine.")
        if getattr(scene, "glb_skinned", False):
            warn.append("This GLB has a rig. The new shape is saved, but its joints are not moved.")
    if scene.has_skin and (scene.skin_idx[:, 0] < 0).mean() > 0.2:
        warn.append("Over a fifth of the vertices have no skin weights; arms may be found from the shape instead.")
    return warn


def check_measurement(session):
    """Warnings about the figure itself (pose, proportions)."""
    m = session.base
    w = m.widths
    warn = []
    x, u, z = session.frame.split(session.rest)
    lat, hgt = float(np.ptp(x)), float(np.ptp(u))
    if hgt < 0.5 * max(lat, float(np.ptp(z))) and not session.posed:
        warn.append("The model is wider than it is tall along the chosen up axis. If it's lying down, "
                    "pick the right Up axis at the top.")
    if m.crotch_pct is None:
        warn.append("No gap between the legs was found (a dress, long coat, or legs together). "
                    "Leg bands are split at the centre line.")
    elif not (35 <= m.crotch_pct <= 65):
        warn.append(f"The crotch sits at {m.crotch_pct:.0f} % of height, unusual for a standing figure. "
                    "Check that it's an upright humanoid in A-pose or T-pose.")
    from .measure import runs
    top_runs = len(runs(m.full[int(0.02 * m.full.shape[0])]))
    low_runs = len(runs(m.full[int(0.985 * m.full.shape[0])]))
    if top_runs >= 2 and low_runs <= 1:
        warn.append("The model may be upside down (two shapes at the top, one at the bottom). "
                    "Try another Up axis at the top, such as -Y.")
    empty = [n for n in range(1, 23) if w.get(n, 0) <= 0]
    if m.crotch_pct is None and len(empty) >= 3:
        warn.append("This doesn't measure like a standing figure. If the model isn't upright with its head "
                    "at the top, pick the right Up axis at the top.")
    if empty:
        warn.append("No width found for band(s) " + ", ".join(map(str, empty)) + "; those stay as they are. If the model isn't upright, check the Up axis.")
    if m.arm_source == "shape" and m.armpit_row == (None, None):
        warn.append("The arms couldn't be told apart from the body (arms close to the sides?). "
                    "Rows 5-21 may include them.")
    if m.arm_source == "shape" and w.get(4, 0) > 0 and w.get(5, 0) > 0.92 * w[4]:
        warn.append("The bust row is almost as wide as the shoulders, so the arms may be touching the body "
                    "there and counted in it. Narrowing the bust would then squeeze the chest; check the "
                    "Front silhouette tab (arms show in red).")
    if (m.arm_source == "shape" and w.get(6, 0) > 1.02 * w.get(5, 1e9) and w.get(7, 0) > 0
            and w[6] > 1.2 * w[7]):
        warn.append("The underbust row is wider than the bust, which usually means the arms are counted in it. "
                    "Narrowing it would squeeze the chest; check the Front silhouette tab, where the arms show in red.")
    if w.get(4, 0) > 900 and not session.posed:
        warn.append("Arms look raised (T-pose), so the shoulder band runs along them. Auto-rig the model, or use "
                    "Mixamo's rig, and the arms are lowered to an A-pose for measuring.")
    return warn
