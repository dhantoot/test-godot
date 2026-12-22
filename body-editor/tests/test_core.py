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
    src = _dummy(tmp_path)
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
