"""Body Shape Editor: reshape a character's body widths, band by band.

    BodyShapeEditor.exe [model]                      open the editor
    BodyShapeEditor.exe --reshape IN OUT --preset NAME [--autorig]
    BodyShapeEditor.exe --selftest REPORT.json       quick check, no window
"""
import argparse
import json
import os
import sys
import traceback


def selftest(report):
    """Build a synthetic humanoid, measure, reshape, round-trip FBX/OBJ/GLB."""
    import tempfile
    from bodyedit import core
    from bodyedit.testmodel import write_humanoid_obj
    res = {"ok": False}
    try:
        with tempfile.TemporaryDirectory() as tmp:
            obj = write_humanoid_obj(os.path.join(tmp, "dummy.obj"))
            s = core.Session(obj)
            b = s.base.widths
            res["measured"] = {n: round(v, 1) for n, v in b.items()}
            tg = {10: b[10] * 1.1, 7: b[7] * 0.9, 13: b[13] * 1.05}
            m = s.solve(tg)
            res["fit"] = {n: [round(tg[n], 1), round(m.widths[n], 1)] for n in tg}
            s.autorig()
            fbx = os.path.join(tmp, "dummy_rig.fbx")
            s.export(fbx)
            s2 = core.Session(s.last_export_path)
            res["fbx_bones"] = len(s2.scene.bones)
            res["fbx_hip"] = round(s2.base.widths[10], 1)
            s.export_mixamo_zip(os.path.join(tmp, "dummy.zip"))
            # compress: simplify, new UVs, bake (checks the packaged libraries load)
            from bodyedit import lowpoly
            s3 = core.Session(obj)
            lp = lowpoly.make_lowpoly(s3, os.path.join(tmp, "dummy_lowpoly.glb"), target=1500, tex_size=256)
            res["lowpoly_triangles"] = lp["triangles"]
            res["lowpoly_reopened"] = len(core.Session(lp["path"]).tris)
            # the child process Compress uses for big meshes (must work in the frozen exe)
            import numpy as np
            from bodyedit.progress import Progress
            v2, f2 = lowpoly._simplify_in_child(s3.rest.astype(np.float32), s3.tris.astype(np.int32), 0.5,
                                                Progress())
            res["child_simplify_triangles"] = int(len(f2))
            ok = (all(abs(a - b_) <= 1.5 for a, b_ in res["fit"].values()) and res["fbx_bones"] > 20
                  and 0 < res["lowpoly_triangles"] <= 1600
                  and res.get("child_simplify_triangles", 0) > 0)
            res["ok"] = bool(ok)
        try:
            from PySide6 import QtWidgets  # noqa: F401
            res["qt"] = True
        except Exception as e:  # pragma: no cover
            res["qt"] = str(e)
    except Exception:
        res["error"] = traceback.format_exc()
    from bodyedit import logs
    res["log_file"] = logs.log_file()
    if res.get("error"):
        logs.log.error("selftest failed:\n%s", res["error"])
    with open(report, "w") as f:
        json.dump(res, f, indent=1)
    return 0 if res["ok"] else 1


def reshape_cli(a):
    from bodyedit import core
    from bodyedit.bands import PRESETS
    s = core.Session(a.reshape[0], up=a.up)
    if a.autorig and not s.scene.has_skin:
        s.autorig()
    targets = dict(PRESETS[a.preset]) if a.preset else {}
    m = s.solve(targets)
    for n in sorted(targets):
        print(f"{n:2d}  target {targets[n]:7.1f}  got {m.widths.get(n, 0):7.1f}")
    out = a.reshape[1]
    if out.lower().endswith(".zip"):
        s.export_mixamo_zip(out)
    else:
        s.export(out)
        out = s.last_export_path
    print("saved", out)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="Body Shape Editor")
    p.add_argument("model", nargs="?")
    p.add_argument("--selftest", metavar="REPORT")
    p.add_argument("--reshape", nargs=2, metavar=("IN", "OUT"))
    p.add_argument("--preset")
    p.add_argument("--autorig", action="store_true")
    p.add_argument("--up", default="auto")
    p.add_argument("--screenshot")
    p.add_argument("--software-gl", action="store_true", help="draw the 3D view without the graphics driver")
    p.add_argument("--verbose", action="store_true", help="debug detail in the log")
    a = p.parse_args(argv)
    from bodyedit import logs
    logs.setup(verbose=a.verbose, console=bool(a.reshape))
    logs.log.info("command line: %s", " ".join(sys.argv[1:]))
    if a.selftest:
        return selftest(a.selftest)
    if a.reshape:
        return reshape_cli(a)
    from bodyedit import gui
    return gui.run(a.model, a.screenshot)


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()   # Compress runs its simplifier in a child process
    sys.exit(main())
