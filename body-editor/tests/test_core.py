import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bodyedit import core, fbx_io, scene  # noqa: E402
from bodyedit.testmodel import write_humanoid_obj  # noqa: E402


def _dummy(tmp_path, **kw):
    return write_humanoid_obj(str(tmp_path / "dummy.obj"), **kw)


def test_measure_bands(tmp_path):
    s = core.Session(_dummy(tmp_path))
    w = s.base.widths
    assert len(w) == 22
    # torso widths follow the profile the dummy was built from (px at 2045)
    assert abs(w[10] - 370) < 25
    assert abs(w[12] - 410) < 25
    assert w[13] > 150 and w[22] > 150
    assert s.base.crotch_pct is not None


def test_fit_hits_targets(tmp_path):
    s = core.Session(_dummy(tmp_path))
    b = s.base.widths
    tg = {10: b[10] * 1.12, 7: b[7] * 0.9, 14: b[14] * 1.08, 22: b[22] + 20}
    m = s.solve(tg)
    for n, t in tg.items():
        assert abs(m.widths[n] - t) <= 1.5, (n, t, m.widths[n])
    # bands we did not touch stay put
    assert abs(m.widths[2] - b[2]) <= 1.5


def test_obj_roundtrip_keeps_lines(tmp_path):
    src = _dummy(tmp_path)
    s = core.Session(src)
    b = s.base.widths
    s.solve({10: b[10] * 1.1})
    out = str(tmp_path / "out.obj")
    s.export(out)
    a = open(src).read().splitlines()
    c = open(out).read().splitlines()
    assert len(a) == len(c)
    assert [x for x in a if not x.startswith("v ")] == [x for x in c if not x.startswith("v ")]
    s2 = core.Session(out)
    assert abs(s2.base.widths[10] - b[10] * 1.1) <= 1.5


def test_autorig_fbx(tmp_path):
    s = core.Session(_dummy(tmp_path))
    b = s.base.widths
    s.solve({12: b[12] * 1.05})
    s.autorig()
    out = str(tmp_path / "rig.fbx")
    s.export(out)
    s2 = core.Session(out)
    assert s2.scene.has_skin
    names = {bn.name for bn in s2.scene.bones}
    assert "mixamorig:Hips" in names and "mixamorig:LeftUpLeg" in names
    assert abs(s2.base.widths[12] - b[12] * 1.05) <= 1.5
    # the skin weights sum to one
    assert np.allclose(s2.scene.skin_w.sum(1), 1, atol=1e-4)
    # Mixamo's 65 bones, unrotated at rest except the arms (so Mixamo animations play)
    from bodyedit import scene as S, fbx_io
    limbs = {fbx_io.object_name(n): n for n in s2.scene.ix.objs.values()
             if n.name == "Model" and S.obj_class(n) == "LimbNode"}
    assert len(limbs) == 65
    for name, node in limbs.items():
        if not any(k in name for k in ("Arm", "Hand")):
            assert np.abs(np.asarray(node.p70_value("Lcl Rotation", [0, 0, 0]), float)).max() < 1e-3, name
    # finger joints past the knuckle move skin too, so fingers can curl (the test
    # model's hands are only a few vertices, so one joint past the knuckle is enough)
    sk = s2.scene
    bone_names = [bn.name for bn in sk.bones]

    def moves(nm):
        return nm in bone_names and (sk.skin_w[sk.skin_idx == bone_names.index(nm)] > 0.1).any()
    for side in ("Left", "Right"):
        for f in ("Index", "Middle", "Ring"):
            assert moves(f"mixamorig:{side}Hand{f}1"), (side, f)
            assert moves(f"mixamorig:{side}Hand{f}2") or moves(f"mixamorig:{side}Hand{f}3"), (side, f)
    # no leg bone moves skin on the other side of the body
    x = s2.rest[:, 0] - float(s2.base.col_to_x(s2.base.cx))
    for side, sign in (("Left", 1), ("Right", -1)):
        cols = [bone_names.index(f"mixamorig:{side}{b}") for b in ("UpLeg", "Leg", "Foot")]
        on = np.isin(sk.skin_idx, cols) & (sk.skin_w > 0.05)
        assert not (on.any(1) & (x * sign < -0.01 * s2.base.height)).any()


def test_rigged_reshape_moves_joints(tmp_path):
    s = core.Session(_dummy(tmp_path))
    s.autorig()
    rig_fbx = str(tmp_path / "rig.fbx")
    s.export(rig_fbx)
    r = core.Session(rig_fbx)
    b = r.base.widths
    hip = [i for i, bn in enumerate(r.scene.bones) if bn.name.endswith("LeftUpLeg")][0]
    before = r.scene.bones[hip].head.copy()
    r.solve({11: b[11] * 1.15, 12: b[12] * 1.15})
    out = str(tmp_path / "wide.fbx")
    r.export(out)
    r2 = core.Session(out)
    after = r2.scene.bones[hip].head
    lat = r.frame.lat
    assert abs(after[lat]) > abs(before[lat]) + 1e-3
    # bind matrices match the moved joints
    assert np.allclose(r2.scene.bones[hip].bind[:3, 3], after)


def test_fbx_binary_untouched_roundtrip(tmp_path):
    s = core.Session(_dummy(tmp_path))
    s.autorig()
    out = str(tmp_path / "rig.fbx")
    s.export(out)
    data = open(out, "rb").read()
    doc = fbx_io.load(out)
    assert fbx_io.dumps(doc) == data


def test_mixamo_zip(tmp_path):
    import zipfile
    s = core.Session(_dummy(tmp_path))
    z = str(tmp_path / "m.zip")
    s.export_mixamo_zip(z)
    assert zipfile.ZipFile(z).namelist() == ["m.obj"]


def test_ascii_fbx(tmp_path):
    s = core.Session(_dummy(tmp_path))
    s.autorig()
    out = str(tmp_path / "rig.fbx")
    s.export(out)
    doc = fbx_io.load(out)
    doc.binary = False
    asc = str(tmp_path / "ascii.fbx")
    fbx_io.save(doc, asc)
    sc = scene.load(asc)
    assert sc.has_skin and len(sc.parts) == 1
    s2 = core.Session(asc)
    b = s2.base.widths
    s2.solve({10: b[10] * 1.1})
    out2 = str(tmp_path / "ascii_out.fbx")
    s2.export(out2)
    s3 = core.Session(out2)
    assert abs(s3.base.widths[10] - b[10] * 1.1) <= 1.5


def test_bad_files_give_clear_errors(tmp_path):
    import pytest
    from bodyedit.validate import UserError
    (tmp_path / "empty.fbx").write_bytes(b"")
    (tmp_path / "junk.fbx").write_bytes(b"hello")
    (tmp_path / "x.stl").write_text("x")
    (tmp_path / "nov.obj").write_text("o a\nf 1 2 3\n")
    for name in ("empty.fbx", "junk.fbx", "x.stl", "nov.obj", "missing.obj"):
        with pytest.raises(UserError):
            core.Session(str(tmp_path / name))


def test_never_overwrites_the_source(tmp_path):
    import pytest
    from bodyedit.validate import UserError
    src = _dummy(tmp_path)
    before = open(src).read()
    s = core.Session(src)
    s.solve({10: s.base.widths[10] * 1.1})
    with pytest.raises(UserError):
        s.export(src)
    assert open(src).read() == before


def test_cancel_leaves_session_usable(tmp_path):
    from bodyedit.progress import Cancelled, Progress
    s = core.Session(_dummy(tmp_path))
    b = s.base.widths
    calls = {"n": 0}

    def stop():
        calls["n"] += 1
        return calls["n"] > 5
    try:
        s.solve({10: b[10] * 1.2}, progress=Progress(cancelled=stop))
        raise AssertionError("should have been cancelled")
    except Cancelled:
        pass
    m = s.solve({10: b[10] * 1.1})
    assert abs(m.widths[10] - b[10] * 1.1) <= 1.5


def test_dense_mesh_uses_light_copy(tmp_path, monkeypatch):
    from bodyedit import measure as M
    from bodyedit.testmodel import humanoid
    # a denser dummy: split each triangle into 16
    v, f = humanoid()
    v, f = np.asarray(v, float), np.asarray(f, np.int64)
    for _ in range(2):
        e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), 1)
        u, inv = np.unique(e, axis=0, return_inverse=True)
        inv = inv.ravel()
        mid = len(v) + np.arange(len(u))
        v = np.concatenate([v, (v[u[:, 0]] + v[u[:, 1]]) / 2])
        n = len(f)
        a, b, c = mid[inv[:n]], mid[inv[n:2 * n]], mid[inv[2 * n:]]
        f = np.concatenate([np.stack([f[:, 0], a, c], 1), np.stack([a, f[:, 1], b], 1),
                            np.stack([c, b, f[:, 2]], 1), np.stack([a, b, c], 1)])
    src = str(tmp_path / "dense.obj")
    with open(src, "w") as fh:
        fh.writelines(f"v {p[0]:.6f} {p[1]:.6f} {p[2]:.6f}\n" for p in v)
        fh.writelines(f"f {t[0] + 1} {t[1] + 1} {t[2] + 1}\n" for t in f)
    full = core.Session(src)
    monkeypatch.setattr(M, "PROXY_ABOVE", 1000)
    monkeypatch.setattr(M, "PROXY_TARGET", max(500, len(full.rest) // 3))
    s = core.Session(src)
    assert s.proxy is not None and s.proxy.n < len(s.rest)
    assert s.base.arm_w is None or len(s.base.arm_w) == len(s.rest)
    # the copy measures close to the full mesh
    for n in (5, 7, 10, 14):
        assert abs(s.base.widths[n] - full.base.widths[n]) <= 4, n
    b = s.base.widths
    tg = {10: b[10] * 1.1, 7: b[7] * 0.92}
    s.solve(tg)
    out = str(tmp_path / "dense_out.obj")
    s.export(out)
    monkeypatch.setattr(M, "PROXY_ABOVE", 10 ** 9)
    r = core.Session(out)
    for n, t in tg.items():
        assert abs(r.base.widths[n] - t) <= 4, (n, t, r.base.widths[n])


def test_touching_legs_stay_whole():
    """Two separate bars that touch at the centre line: each keeps its side."""
    from bodyedit.deform import leg_sides
    from bodyedit.measure import Proxy
    # two vertical strips of quads, left one at x in [-1, 0], right one at x in [0, 1]
    verts, tris = [], []
    for x0 in (-1.0, 0.002):
        base = len(verts)
        for j in range(11):
            for i in range(3):
                verts.append((x0 + i * 0.5, -j * 0.1, 0.0))
        for j in range(10):
            for i in range(2):
                a = base + j * 3 + i
                tris += [(a, a + 1, a + 4), (a, a + 4, a + 3)]
    verts, tris = np.array(verts), np.array(tris)
    t = -verts[:, 1]
    side = leg_sides(verts[:, 0], t, tris, 0.0, 0.0, 10.0)
    assert (side[:33] == 0).all() and (side[33:] == 1).all()
    # the light copy never merges the two strips, though they touch at x = 0
    p = Proxy(verts, tris, target=10)
    assert not np.intersect1d(p.idx[:33], p.idx[33:]).size


def test_mixamo_zip_leaves_skeleton_out(tmp_path):
    """Mixamo's Auto-Rigger refuses a file that already has a skeleton."""
    import zipfile
    from bodyedit import scene as S
    s = core.Session(_dummy(tmp_path))
    s.autorig()
    rig_fbx = str(tmp_path / "rig.fbx")
    s.export(rig_fbx)
    r = core.Session(rig_fbx)
    assert r.skeleton_info()[0] == 65
    z = str(tmp_path / "m.zip")
    r.export_mixamo_zip(z)
    names = zipfile.ZipFile(z).namelist()
    assert names == ["m.fbx"]
    zipfile.ZipFile(z).extractall(tmp_path / "x")
    m = core.Session(str(tmp_path / "x" / "m.fbx"))
    assert m.skeleton_info() == (0, "")
    assert not m.scene.has_skin
    assert len(m.rest) == len(r.rest)


def test_compress_keeps_shape(tmp_path):
    from bodyedit import lowpoly
    s = core.Session(_dummy(tmp_path))
    b = s.base.widths
    out = str(tmp_path / "low.glb")
    r = lowpoly.make_lowpoly(s, out, target=1500, tex_size=256)
    assert 1000 <= r["triangles"] <= 1600
    low = core.Session(out)
    assert len(low.tris) == r["triangles"]
    for n in (5, 7, 10, 14):
        assert abs(low.base.widths[n] - b[n]) <= 0.06 * b[n] + 3, n
    z = str(tmp_path / "low.zip")
    lowpoly.make_lowpoly(s, z, target=1500, tex_size=256)
    import zipfile
    assert sorted(zipfile.ZipFile(z).namelist()) == ["low.mtl", "low.obj", "low.png"]


def test_settings_default_and_kept(tmp_path, monkeypatch):
    from bodyedit import settings
    p = tmp_path / "settings.json"
    monkeypatch.setenv("BODYEDIT_SETTINGS", str(p))
    settings._cache = None
    assert settings.get("compress_triangles") == 26500
    assert settings.get("compress_texture") == 2048
    assert settings.save({"compress_triangles": 30000, "compress_texture": 4096})
    settings._cache = None
    assert settings.get("compress_triangles") == 30000 and settings.get("compress_texture") == 4096
    p.write_text('{"compress_triangles": 5, "compress_texture": 999}')
    settings._cache = None
    assert settings.get("compress_triangles") == 1000          # clamped
    assert settings.get("compress_texture") == 2048            # unknown size -> default
    p.write_text("not json")
    settings._cache = None
    assert settings.get("compress_triangles") == 26500         # broken file -> defaults
    settings._cache = None


def test_label_spread_keeps_order_and_gap():
    from bodyedit.gui import spread
    ys = [10, 12, 14, 100, 101, 400]
    out = spread(ys, 10, 500)
    assert all(b - a >= 10 - 1e-9 for a, b in zip(out, out[1:]))
    assert abs(out[-1] - 400) < 1e-9              # a lone label stays put
    assert all(5 - 1e-9 <= o <= 495 + 1e-9 for o in out)


def test_cancel_leaves_no_half_files(tmp_path):
    from bodyedit.progress import Cancelled, Progress, set_current
    s = core.Session(_dummy(tmp_path))
    s.solve({12: s.base.widths[12] * 1.05})
    flag = {"on": False}

    def cb(frac, text):
        if text and "Zipping" in text:
            flag["on"] = True          # press Cancel while zipping
    pr = Progress(callback=cb, cancelled=lambda: flag["on"])
    set_current(pr)
    out = tmp_path / "m.zip"
    try:
        s.export_mixamo_zip(str(out), progress=pr)
        assert False, "should have stopped"
    except Cancelled:
        pass
    finally:
        set_current(None)
    assert not out.exists() and not (tmp_path / "m.zip.part").exists()
    # a cancelled job is not an ordinary error, so `except Exception` can't swallow it
    assert not issubclass(Cancelled, Exception)
