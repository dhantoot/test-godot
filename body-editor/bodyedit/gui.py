"""Body Shape Editor window."""
from __future__ import annotations

import os
import re
import time
import traceback

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from . import __version__, logs, settings
from .bands import BANDS, PRESET_NAMES, PRESETS, REF_HEIGHT
from .core import Session
from .widgets import BannerArea, EmptyState, LogPanel, ProgressOverlay, Toast, Worker

GREEN = QtGui.QColor(60, 220, 140)
ORANGE = QtGui.QColor(240, 150, 60)
BODY = QtGui.QColor(132, 146, 178)
ARMS = QtGui.QColor(196, 104, 98)
BG = QtGui.QColor(24, 28, 36)

MODEL_OWN = "Model's own widths (undo the preset)"

SHORT = {1: "Head", 2: "Cheek", 3: "Neck", 4: "Shoulder", 5: "Bust", 6: "Underbust", 7: "Waist", 8: "Navel",
         9: "Mid-belt", 10: "Hip", 11: "Hip", 12: "Widest hip", 13: "Upper thigh", 14: "Thigh",
         15: "Above knee", 16: "Knee", 17: "Below knee", 18: "Calf", 19: "Lower calf", 20: "Ankle",
         21: "Foot", 22: "Feet apart"}


def dark_palette(app):
    app.setStyle("Fusion")
    p = QtGui.QPalette()
    p.setColor(QtGui.QPalette.Window, QtGui.QColor(30, 34, 42))
    p.setColor(QtGui.QPalette.WindowText, QtGui.QColor(225, 228, 235))
    p.setColor(QtGui.QPalette.Base, QtGui.QColor(22, 25, 32))
    p.setColor(QtGui.QPalette.AlternateBase, QtGui.QColor(34, 38, 47))
    p.setColor(QtGui.QPalette.Text, QtGui.QColor(225, 228, 235))
    p.setColor(QtGui.QPalette.Button, QtGui.QColor(42, 47, 58))
    p.setColor(QtGui.QPalette.ButtonText, QtGui.QColor(225, 228, 235))
    p.setColor(QtGui.QPalette.Highlight, QtGui.QColor(46, 160, 110))
    p.setColor(QtGui.QPalette.HighlightedText, QtGui.QColor(255, 255, 255))
    p.setColor(QtGui.QPalette.ToolTipBase, QtGui.QColor(42, 47, 58))
    p.setColor(QtGui.QPalette.ToolTipText, QtGui.QColor(225, 228, 235))
    app.setPalette(p)


# ------------------------------------------------------------- silhouette
def silhouette_image(meas, base=None):
    """The front silhouette with band lines, in the width map's style."""
    full, body = meas.full, meas.body
    h, w = full.shape
    img = np.zeros((h, w, 4), np.uint8)
    img[..., :3] = (BG.red(), BG.green(), BG.blue())
    img[..., 3] = 255
    img[full] = (ARMS.red(), ARMS.green(), ARMS.blue(), 255)
    img[body] = (BODY.red(), BODY.green(), BODY.blue(), 255)
    if base is not None and base.full.shape == full.shape:
        # outline of the original shape
        edge = base.full ^ np.roll(base.full, 1, axis=1)
        edge |= base.full ^ np.roll(base.full, 1, axis=0)
        ys, xs = np.nonzero(edge)
        for dy in (0, 1):
            for dx in (0, 1):
                img[np.clip(ys + dy, 0, h - 1), np.clip(xs + dx, 0, w - 1)] = (ORANGE.red(), ORANGE.green(),
                                                                                ORANGE.blue(), 255)
    qimg = QtGui.QImage(img.data, w, h, 4 * w, QtGui.QImage.Format_RGBA8888).copy()
    pad = 520
    out = QtGui.QImage(w + pad, h, QtGui.QImage.Format_RGBA8888)
    out.fill(BG)
    p = QtGui.QPainter(out)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.drawImage(0, 0, qimg)
    font = QtGui.QFont("Segoe UI", 26)
    font.setBold(True)
    p.setFont(font)
    for n, *_ in BANDS:
        y = meas.y_pct.get(n)
        if y is None:
            continue
        r = int(round(y / 100 * REF_HEIGHT))
        segs = meas.segments.get(n) or []
        pen = QtGui.QPen(GREEN, 4)
        p.setPen(pen)
        right = 0
        for a, b in segs:
            p.drawLine(int(a), r, int(b), r)
            right = max(right, int(b))
        label = f"{n}  {SHORT[n]} {meas.widths.get(n, 0):.0f}" + (" ea" if 13 <= n <= 21 else "")
        p.setPen(GREEN)
        if n == 22:
            p.drawText(int(meas.cx) - 160, min(r + 48, h - 6), label)
        else:
            p.drawText(max(right, int(meas.cx)) + 24, r + 10, label)
    if meas.crotch_pct:
        r = int(meas.crotch_pct / 100 * REF_HEIGHT)
        p.setPen(QtGui.QPen(ORANGE, 3))
        p.drawLine(int(meas.cx) - 260, r, int(meas.cx) + 260, r)
    if meas.arm_source:
        # what was taken as arms, so a wrong cut is easy to spot
        p.setPen(QtGui.QPen(ARMS))
        p.setFont(QtGui.QFont("Segoe UI", 24))
        src = {"shape": "shape", "rig": "rig"}.get(meas.arm_source, meas.arm_source)
        p.drawText(20, h - 60, f"Red: arms (found from the {src}) and loose parts like hair, left out of rows 5-21")
    p.end()
    return out


class ImageView(QtWidgets.QLabel):
    def __init__(self):
        super().__init__()
        self.setAlignment(QtCore.Qt.AlignCenter)
        self.setMinimumSize(300, 300)
        self._img = None
        self.setStyleSheet("background: rgb(24,28,36);")

    def set_image(self, img):
        self._img = img
        self._refresh()

    def resizeEvent(self, e):
        self._refresh()
        super().resizeEvent(e)

    def _refresh(self):
        if self._img is None:
            return
        pm = QtGui.QPixmap.fromImage(self._img).scaled(self.size(), QtCore.Qt.KeepAspectRatio,
                                                       QtCore.Qt.SmoothTransformation)
        self.setPixmap(pm)


# ------------------------------------------------------------------ 3D view
_SHADER = None


def view_normals(pts, faces):
    """Smooth vertex normals weighted by face area, with vertices at the same spot
    (texture seams) sharing one normal."""
    pts = np.asarray(pts, np.float64)
    f = np.asarray(faces, np.int64)
    if len(f) == 0:
        return np.zeros(pts.shape, np.float32)
    fn = np.cross(pts[f[:, 1]] - pts[f[:, 0]], pts[f[:, 2]] - pts[f[:, 0]])   # length = 2 x area
    from .measure import weld_index
    w = weld_index(pts)
    nw = int(w.max()) + 1
    acc = np.zeros((nw, 3))
    for k in range(3):
        for c in range(3):
            acc[:, c] += np.bincount(w[f[:, k]], weights=fn[:, c], minlength=nw)
    n = acc[w]
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-20)
    return n.astype(np.float32)


RIG_DENSE_ABOVE = 300_000   # triangles: suggest Compress before Auto-rig


def spread(ys, gap, height):
    """Move sorted label heights apart so none overlap, each as close to its own height as
    possible: overlapping labels merge into a group centred on their average, then the
    groups are kept on screen."""
    groups = []                 # [first index, count, top]
    for i, y in enumerate(ys):
        groups.append([i, 1, float(y)])
        while len(groups) > 1 and groups[-2][2] + groups[-2][1] * gap > groups[-1][2]:
            b2 = groups.pop()
            a2 = groups[-1]
            mean = (sum(ys[a2[0]:a2[0] + a2[1]]) + sum(ys[b2[0]:b2[0] + b2[1]])) / (a2[1] + b2[1])
            a2[1] += b2[1]
            a2[2] = mean - (a2[1] - 1) * gap / 2
    out = []
    for first, n, top in groups:
        out += [top + k * gap for k in range(n)]
    if out:
        lo, hi = gap / 2, height - gap / 2
        n = len(out)
        if (n - 1) * gap <= hi - lo:
            out = [min(max(o, lo + k * gap), hi - (n - 1 - k) * gap) for k, o in enumerate(out)]
    return out


def _studio_shader():
    """Two soft lights from the viewer's side, so the front reads clearly."""
    global _SHADER
    if _SHADER is None:
        from pyqtgraph.opengl import shaders
        _SHADER = shaders.ShaderProgram("bodyedit_studio", [
            shaders.VertexShader("""
                uniform mat4 u_mvp;
                uniform mat3 u_normal;
                attribute vec4 a_position;
                attribute vec3 a_normal;
                attribute vec4 a_color;
                varying vec4 v_color;
                varying vec3 v_normal;
                void main() {
                    v_normal = normalize(u_normal * a_normal);
                    v_color = a_color;
                    gl_Position = u_mvp * a_position;
                }
            """),
            shaders.FragmentShader("""
                #ifdef GL_ES
                precision mediump float;
                #endif
                varying vec4 v_color;
                varying vec3 v_normal;
                void main() {
                    vec3 n = normalize(v_normal);
                    float key = max(dot(n, normalize(vec3(0.4, 0.5, 1.0))), 0.0);
                    float fill = max(dot(n, normalize(vec3(-0.6, -0.2, 0.8))), 0.0);
                    float rim = pow(1.0 - abs(n.z), 3.0) * 0.25;
                    vec3 rgb = v_color.rgb * (0.22 + 0.7 * key + 0.3 * fill) + rim;
                    gl_FragColor = vec4(rgb, v_color.a);
                }
            """)])
    return _SHADER

class View3D(QtWidgets.QWidget):
    """pyqtgraph OpenGL view. Falls back to a note if OpenGL is missing."""

    def __init__(self):
        super().__init__()
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.ok = False
        try:
            import pyqtgraph.opengl as gl
            self.gl = gl
            outer = self

            class SafeView(gl.GLViewWidget):
                failed = False
                logged = False

                def initializeGL(self, *a, **k):
                    try:
                        from OpenGL import GL
                        info = {k_: GL.glGetString(v).decode("ascii", "replace") for k_, v in
                                (("version", GL.GL_VERSION), ("renderer", GL.GL_RENDERER), ("vendor", GL.GL_VENDOR))}
                        logs.log.info("OpenGL: %s | %s | %s", info["version"], info["renderer"], info["vendor"])
                    except Exception as e:
                        logs.log.warning("Could not read OpenGL info: %s", e)
                    super().initializeGL(*a, **k)

                def paintGL(self, *a, **k):
                    if self.failed:
                        return
                    try:
                        super().paintGL(*a, **k)
                    except Exception as e:  # old or missing OpenGL driver
                        self.failed = True
                        logs.log.error("3D view failed: %s\n%s", e, traceback.format_exc())
                        QtCore.QTimer.singleShot(0, outer.show_failure)

            class Labels(QtWidgets.QWidget):
                """Row labels drawn over the 3D view beside each green line.

                Each label goes on whichever end of its line is outermost on screen and is
                pushed clear of the body at that height, so it never covers the model from the
                back or the side. Labels on the same side are spread so they don't overlap."""

                def __init__(self, view):
                    super().__init__(view)
                    self.view = view
                    self.items = []          # (right end, left end, text, preferred side)
                    self.body = None         # a sample of the model's points
                    self.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
                    self.setAttribute(QtCore.Qt.WA_NoSystemBackground)

                def layout(self, m, w, h, fm):
                    """Screen boxes for the labels: list of (x0, y, text)."""
                    def project(pts):
                        pts = np.asarray(pts, float).reshape(-1, 3)
                        c = np.c_[pts, np.ones(len(pts))] @ m.T
                        ok = c[:, 3] > 1e-9
                        sx = np.where(ok, (c[:, 0] / np.where(ok, c[:, 3], 1) * 0.5 + 0.5) * w, np.nan)
                        sy = np.where(ok, (1 - (c[:, 1] / np.where(ok, c[:, 3], 1) * 0.5 + 0.5)) * h, np.nan)
                        return sx, sy
                    bx = by = None
                    if self.body is not None and len(self.body):
                        bx, by = project(self.body)
                        good = np.isfinite(bx)
                        bx, by = bx[good], by[good]
                    cx = float(np.median(bx)) if bx is not None and len(bx) else w / 2
                    band = max(4.0, fm.height() * 0.6)
                    sides = {"right": [], "left": []}
                    for rpos, lpos, text, prefer in self.items:
                        (xr, xl), (yr, yl) = project([rpos, lpos])
                        if not (np.isfinite(xr) and np.isfinite(xl)):
                            continue
                        ex, ey = (xr, yr) if prefer == "right" else (xl, yl)
                        ox, oy = (xl, yl) if prefer == "right" else (xr, yr)
                        # the preferred end, unless the view turned it to the inside
                        if prefer == "right":
                            side = "right" if ex >= ox else "left"
                        else:
                            side = "left" if ex <= ox else "right"
                        if side == "right":
                            x, y = (max(ex, ox), ey if ex >= ox else oy)
                        else:
                            x, y = (min(ex, ox), ey if ex <= ox else oy)
                        if bx is not None and len(bx):
                            near = np.abs(by - y) < band
                            if near.any():
                                x = max(x, float(bx[near].max())) if side == "right" else min(x, float(bx[near].min()))
                            elif side == "right" and x < cx:
                                x = cx
                            elif side == "left" and x > cx:
                                x = cx
                        sides[side].append([y, x, text, max(xr, xl) if side == "right" else min(xr, xl), y])
                    out = []
                    gap = fm.height() + 2
                    for side, rows in sides.items():
                        if not rows:
                            continue
                        rows.sort(key=lambda r: r[0])
                        for r, y in zip(rows, spread([r[0] for r in rows], gap, h)):
                            r[0] = y
                            if bx is not None and len(bx):      # clear of the body at the new height too
                                near = np.abs(by - y) < band
                                if near.any():
                                    r[1] = (max(r[1], float(bx[near].max())) if side == "right"
                                            else min(r[1], float(bx[near].min())))
                        for r in rows:
                            tw = fm.horizontalAdvance(r[2])
                            x0 = r[1] - tw - 8 if side == "left" else r[1] + 6
                            # a thin leader back to the line when the label had to move
                            lead = None
                            if abs(r[0] - r[4]) > 3 or abs(r[1] - r[3]) > 14:
                                lead = (r[3], r[4], r[1] + (3 if side == "right" else -3), r[0])
                            out.append((x0, r[0], r[2], tw, lead))
                    return out

                def paintEvent(self, ev):
                    if not self.items or self.view.failed:
                        return
                    try:
                        v = self.view
                        vp = v.getViewport()
                        m = (np.array(v.projectionMatrix(vp, vp).data(), float).reshape(4, 4).T
                             @ np.array(v.viewMatrix().data(), float).reshape(4, 4).T)
                        w, h = self.width(), self.height()
                        p = QtGui.QPainter(self)
                        p.setRenderHint(QtGui.QPainter.TextAntialiasing)
                        p.setFont(QtGui.QFont("Segoe UI", 9))
                        p.setPen(QtGui.QColor(92, 235, 158))
                        fm = p.fontMetrics()
                        lead_pen = QtGui.QPen(QtGui.QColor(92, 235, 158, 90), 1)
                        text_pen = QtGui.QPen(QtGui.QColor(92, 235, 158))
                        for x0, y, text, tw, lead in self.layout(m, w, h, fm):
                            if y < -fm.height() or y > h + fm.height():
                                continue
                            if lead is not None:
                                p.setPen(lead_pen)
                                p.drawLine(QtCore.QPointF(lead[0], lead[1]), QtCore.QPointF(lead[2], lead[3]))
                                p.setPen(text_pen)
                            # a dark backing so the label reads over the background
                            p.fillRect(QtCore.QRectF(x0 - 3, y - fm.ascent() / 2 - 3, tw + 6, fm.height() + 2),
                                       QtGui.QColor(16, 20, 28, 170))
                            p.drawText(QtCore.QPointF(x0, y + fm.ascent() / 2 - 1), text)
                        p.end()
                    except Exception as e:
                        logs.log.debug("3D labels skipped: %s", e)

            class LabelledView(SafeView):
                def __init__(self):
                    super().__init__()
                    self.labels = Labels(self)

                def resizeEvent(self, e):
                    super().resizeEvent(e)
                    self.labels.setGeometry(self.rect())

                def update(self, *a):
                    super().update(*a)
                    if hasattr(self, "labels"):
                        self.labels.update()

            self.view = LabelledView()
            self.view.setBackgroundColor((24, 28, 36))
            self.lay = lay
            lay.addWidget(self.view)
            self.mesh = None
            self.lines = []
            self.bones = None
            self.ok = True
        except Exception as e:  # pragma: no cover
            lab = QtWidgets.QLabel(f"3D view unavailable (OpenGL): {e}")
            lab.setWordWrap(True)
            lay.addWidget(lab)

    def show_failure(self):
        if not self.ok:
            return
        self.ok = False
        self.view.hide()
        import sys
        soft = "--software-gl" in sys.argv or bool(os.environ.get("BODYEDIT_SOFTWARE_GL"))
        box = QtWidgets.QWidget()
        bl = QtWidgets.QVBoxLayout(box)
        bl.addStretch(1)
        lab = QtWidgets.QLabel(
            "The 3D view could not start: this PC's OpenGL driver is too old or missing.\n"
            "Everything else works, including the front silhouette."
            + ("" if soft else "\n\nYou can restart with software drawing, which is slower but needs no driver."))
        lab.setAlignment(QtCore.Qt.AlignCenter)
        lab.setWordWrap(True)
        bl.addWidget(lab)
        if not soft:
            btn = QtWidgets.QPushButton("Restart with software 3D")
            btn.clicked.connect(self.restart_software)
            bl.addWidget(btn, 0, QtCore.Qt.AlignCenter)
        bl.addStretch(1)
        self.lay.addWidget(box)

    def restart_software(self):
        import sys
        win = self.window()
        args = [a for a in sys.argv[1:] if a != "--software-gl"]
        path = getattr(getattr(win, "session", None), "scene", None)
        if path is not None and path.path not in args:
            args = [path.path] + [a for a in args if not os.path.isfile(a)]
        exe = sys.executable
        if not getattr(sys, "frozen", False):
            args = [os.path.abspath(sys.argv[0])] + args
        QtCore.QProcess.startDetached(exe, args + ["--software-gl"])
        QtWidgets.QApplication.quit()

    def show_model(self, session, verts, meas, show_bands=True):
        if not self.ok:
            return
        gl = self.gl
        fr = session.frame
        verts, faces = session.view_mesh(verts) if hasattr(session, "view_mesh") else (verts, session.tris)
        faces = faces.astype(np.uint32)
        x, u, z = fr.split(verts)
        # display in X right, Y depth, Z up (pyqtgraph is Z-up)
        pts = np.stack([x, -z, u], 1).astype(np.float32)
        c = pts.mean(0)
        pts -= c
        md = gl.MeshData(vertexes=pts, faces=faces)
        # our own smooth normals, weighted by face area: tiny folded faces in the light preview
        # copy of a dense model no longer show as dark specks (and it's much faster than
        # pyqtgraph's per-vertex loop)
        md._vertexNormals = view_normals(pts, faces)
        if self.mesh is None:
            self.mesh = gl.GLMeshItem(meshdata=md, smooth=True,
                                      shader=_studio_shader(), color=(0.66, 0.72, 0.86, 1.0), drawEdges=False)
            self.view.addItem(self.mesh)
            hgt = float(np.ptp(u))
            self.view.setCameraPosition(distance=hgt * 1.5, elevation=8, azimuth=-90)
        else:
            self.mesh.setMeshData(meshdata=md)
        for it in self.lines:
            self.view.removeItem(it)
        self.lines = []
        labels = []
        if show_bands and meas is not None:
            front = float((-z).min()) - c[1] - 0.01 * meas.height
            for n, *_ in BANDS:
                yp = meas.y_pct.get(n)
                if yp is None:
                    continue
                uu = meas.top - yp / 100 * meas.height - c[2]
                right = left_end = None
                for a, b in meas.segments.get(n) or []:
                    xa, xb = meas.col_to_x(a) - c[0], meas.col_to_x(b) - c[0]
                    line = gl.GLLinePlotItem(pos=np.array([[xa, front, uu], [xb, front, uu]], np.float32),
                                             color=(0.24, 0.86, 0.55, 1), width=2, antialias=True)
                    self.view.addItem(line)
                    self.lines.append(line)
                    right = xb if right is None else max(right, xb)
                    left_end = xa if left_end is None else min(left_end, xa)
                if right is not None:
                    # the row's number, name and width at the end of its line; the feet line
                    # shares its height with row 21, so its label goes on the left end
                    label = f"{n} {SHORT.get(n, '')} {meas.widths.get(n, 0):.0f}" + (" ea" if 13 <= n <= 21 else "")
                    ends = ((float(right), front, float(uu)), (float(left_end), front, float(uu)))
                    labels.append((*ends, label, "left" if n == 22 else "right"))
        if hasattr(self.view, "labels"):
            step = max(1, len(pts) // 4000)
            self.view.labels.body = pts[::step].astype(float)
            self.view.labels.items = labels
            self.view.labels.update()
        if self.bones is not None:
            self.view.removeItem(self.bones)
            self.bones = None
        sc = session.scene
        if sc.bones and len(session.current_heads):
            seg = []
            hx, hu, hz = fr.split(np.asarray(session.current_heads))
            hp = np.stack([hx, -hz, hu], 1) - c
            for i, b in enumerate(sc.bones):
                if b.parent >= 0:
                    seg += [hp[b.parent], hp[i]]
            if seg:
                self.bones = gl.GLLinePlotItem(pos=np.array(seg, np.float32), mode="lines",
                                               color=(1.0, 0.62, 0.25, 1), width=2)
                self.bones.setGLOptions("additive")
                self.view.addItem(self.bones)


class TargetSpin(QtWidgets.QDoubleSpinBox):
    """A Target px box: the mouse wheel only changes it while it has focus,
    so scrolling the table never reshapes the model by accident."""

    def __init__(self):
        super().__init__()
        self.setFocusPolicy(QtCore.Qt.StrongFocus)

    def wheelEvent(self, e):
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


# -------------------------------------------------------------- the window
class Window(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Body Shape Editor {__version__}")
        self.resize(1500, 920)
        self.session: Session | None = None
        self.quiet = False  # screenshot/test mode: no dialogs
        self.targets = {}
        self._building = False
        self.timer = QtCore.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(350)
        self.timer.timeout.connect(self.remeasure)

        tb = self.addToolBar("Main")
        tb.setMovable(False)
        tb.setIconSize(QtCore.QSize(18, 18))
        self.act_open = tb.addAction("Open…", self.open_file)
        self.act_export = tb.addAction("Export…", self.export_file)
        self.act_zip = tb.addAction("Export Mixamo zip…", self.export_zip)
        self.act_compress = tb.addAction("Compress…", self.compress)
        tb.addSeparator()
        self.act_undo = tb.addAction("Undo", self.undo)
        self.act_undo.setShortcut(QtGui.QKeySequence.Undo)
        self.act_redo = tb.addAction("Redo", self.redo)
        self.act_redo.setShortcuts([QtGui.QKeySequence.Redo, QtGui.QKeySequence("Ctrl+Y")])
        self.act_undo.setEnabled(False)
        self.act_redo.setEnabled(False)
        tb.addSeparator()
        self.act_rig = tb.addAction("Auto-rig", self.autorig)
        tb.addSeparator()
        self.act_settings = tb.addAction("Settings…", self.open_settings)
        self.act_settings.setToolTip("Defaults kept between runs, like the Compress target")
        tb.addSeparator()
        tb.addWidget(QtWidgets.QLabel(" Up axis "))
        self.up_box = QtWidgets.QComboBox()
        self.up_box.addItems(["auto", "+Y", "+Z", "-Y", "-Z", "+X", "-X"])
        self.up_box.currentTextChanged.connect(self.reload_frame)
        tb.addWidget(self.up_box)
        self.apose_box = QtWidgets.QCheckBox("Measure raised arms in A-pose")
        self.apose_box.setChecked(True)
        self.apose_box.setToolTip("For a rigged model in T-pose, lower the arms to the angle below\n"
                                  "before measuring, like the width map. The file keeps its own pose.")
        self.apose_box.toggled.connect(self.reload_frame)
        tb.addWidget(self.apose_box)
        self.angle = QtWidgets.QSpinBox()
        self.angle.setRange(10, 80)
        self.angle.setValue(45)
        self.angle.setSuffix("°")
        self.angle.setKeyboardTracking(False)
        self.angle.valueChanged.connect(self.reload_frame)
        tb.addWidget(self.angle)

        # left: views
        self.tabs = QtWidgets.QTabWidget()
        self.sil = ImageView()
        self.v3d = View3D()
        self.tabs.addTab(self.sil, "Front silhouette")
        self.tabs.addTab(self.v3d, "3D")

        # right: controls
        right = QtWidgets.QWidget()
        rl = QtWidgets.QVBoxLayout(right)
        self.info = QtWidgets.QLabel("Open an OBJ, FBX or GLB model to start.")
        self.info.setWordWrap(True)
        rl.addWidget(self.info)
        # whether the model carries a skeleton: Mixamo's Auto-Rigger wants a plain mesh
        self.rig_badge = QtWidgets.QLabel()
        self.rig_badge.setVisible(False)
        rl.addWidget(self.rig_badge)
        self.warn_box = QtWidgets.QLabel()
        self.warn_box.setWordWrap(True)
        self.warn_box.setStyleSheet("QLabel { color: rgb(240,179,90); background: rgba(240,179,90,22);"
                                    " border: 1px solid rgba(240,179,90,70); border-radius: 6px; padding: 6px; }")
        self.warn_box.hide()
        rl.addWidget(self.warn_box)

        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Preset"))
        self.preset = QtWidgets.QComboBox()
        self.preset.addItem("Choose a preset to apply…")
        self.preset.addItem(MODEL_OWN)
        self.preset.addItems(PRESET_NAMES)
        self.preset.model().item(0).setEnabled(False)
        self.preset.setToolTip("Picking a preset sets all 22 target widths from the width map and reshapes "
                               "the model to them")
        self.preset.activated.connect(self.preset_picked)
        row.addWidget(self.preset, 1)
        rl.addLayout(row)

        self.table = QtWidgets.QTableWidget(len(BANDS), 6)
        self.table.setHorizontalHeaderLabels(["#", "Measurement", "Y %", "Now px", "Target px", "Scale"])
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        for c in (0, 2, 3, 4):
            hh.setSectionResizeMode(c, QtWidgets.QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(5, QtWidgets.QHeaderView.Fixed)
        self.table.setColumnWidth(5, 190)
        self.spins, self.sliders, self.now_items = {}, {}, {}
        for i, (n, name, pct, kind) in enumerate(BANDS):
            self.table.setItem(i, 0, QtWidgets.QTableWidgetItem(str(n)))
            self.table.setItem(i, 1, QtWidgets.QTableWidgetItem(name))
            self.table.setItem(i, 2, QtWidgets.QTableWidgetItem("" if pct is None else f"{pct:.1f}"))
            it = QtWidgets.QTableWidgetItem("–")
            self.now_items[n] = it
            self.table.setItem(i, 3, it)
            sp = TargetSpin()
            sp.setRange(0, 4000)
            sp.setDecimals(0)
            # typing doesn't apply anything; Enter or clicking elsewhere does (and the arrows)
            sp.setKeyboardTracking(False)
            sp.valueChanged.connect(lambda v, n=n: self.target_changed(n, v))
            sp.editingFinished.connect(lambda n=n, sp=sp: (sp.interpretText(), self.target_changed(n, sp.value())))
            self.spins[n] = sp
            self.table.setCellWidget(i, 4, sp)
            sl = QtWidgets.QSlider(QtCore.Qt.Horizontal)
            sl.setRange(50, 150)
            sl.setValue(100)
            sl.setToolTip("Width as a percent of the model's own")
            sl.valueChanged.connect(lambda v, n=n: self.slider_changed(n, v))
            self.sliders[n] = sl
            self.table.setCellWidget(i, 5, sl)
            for c in (0, 1, 2, 3):
                self.table.item(i, c).setFlags(QtCore.Qt.ItemIsEnabled)
        rl.addWidget(self.table, 1)

        opt = QtWidgets.QHBoxLayout()
        opt.addWidget(QtWidgets.QLabel("Depth follows width"))
        self.depth = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.depth.setRange(0, 100)
        self.depth.setValue(50)
        self.depth.setToolTip("How much front-to-back depth scales along with the width (0 = width only)")
        self.depth.valueChanged.connect(self.depth_changed)
        opt.addWidget(self.depth, 1)
        self.depth_lab = QtWidgets.QLabel("50%")
        opt.addWidget(self.depth_lab)
        rl.addLayout(opt)
        opt2 = QtWidgets.QHBoxLayout()
        self.keep_chest = QtWidgets.QCheckBox("Keep chest depth")
        self.keep_chest.setChecked(True)
        self.keep_chest.setToolTip("Never flatten the chest front to back when the bust or underbust gets "
                                   "narrower")
        self.keep_chest.toggled.connect(self.option_changed)
        opt2.addWidget(self.keep_chest)
        self.head_rows = QtWidgets.QCheckBox("Presets set head and neck (rows 1-3)")
        self.head_rows.setChecked(False)
        self.head_rows.setToolTip("The map's head, cheek and neck widths include each hero's hair.\n"
                                  "Leave this off to keep your model's own head and neck when loading a preset.")
        opt2.addWidget(self.head_rows)
        opt2.addStretch(1)
        opt2.addWidget(QtWidgets.QLabel("Max change per band"))
        self.max_change = QtWidgets.QSpinBox()
        self.max_change.setRange(5, 200)
        self.max_change.setValue(40)
        self.max_change.setSuffix(" %")
        self.max_change.setKeyboardTracking(False)
        self.max_change.setToolTip("Bands that would need a bigger change than this stop at the limit,\n"
                                   "so one odd number can't crush or blow up a part of the body")
        self.max_change.valueChanged.connect(self.option_changed)
        opt2.addWidget(self.max_change)
        rl.addLayout(opt2)
        self.move_joints = QtWidgets.QCheckBox("Move rig joints with the shape (keep the skeleton fitted)")
        self.move_joints.setChecked(True)
        rl.addWidget(self.move_joints)

        btns = QtWidgets.QHBoxLayout()
        self.fit_btn = QtWidgets.QPushButton("Fit exactly to targets")
        self.fit_btn.setToolTip("Re-measure and correct until every band hits its target")
        self.fit_btn.clicked.connect(self.fit)
        btns.addWidget(self.fit_btn)
        reset = QtWidgets.QPushButton("Reset")
        reset.setToolTip("Back to the model's own widths")
        reset.clicked.connect(self.reset)
        self.reset_btn = reset
        btns.addWidget(reset)
        rl.addLayout(btns)

        split = QtWidgets.QSplitter()
        self.empty = EmptyState()
        self.empty.open_clicked.connect(lambda: self.open_file())
        self.views = QtWidgets.QStackedWidget()
        self.views.addWidget(self.empty)
        self.views.addWidget(self.tabs)
        split.addWidget(self.views)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([880, 620])
        central = QtWidgets.QWidget()
        cl = QtWidgets.QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        # finished or failed long jobs stay here until dismissed, for when you step away
        self.banners = BannerArea()
        cl.addWidget(self.banners)
        cl.addWidget(split, 1)
        self.setCentralWidget(central)
        self.last_export_dir = None
        self.status = self.statusBar()
        self.sbar = QtWidgets.QProgressBar()
        self.sbar.setFixedWidth(180)
        self.sbar.setFixedHeight(12)
        self.sbar.setTextVisible(False)
        self.sbar.hide()
        self.status.addPermanentWidget(self.sbar)

        # diagnostics log, docked at the bottom
        self.log_panel = LogPanel(self.session_report)
        self.log_panel.name_fn = lambda: model_stem(self.session.scene.path) if self.session else None
        self.log_dock = QtWidgets.QDockWidget("Diagnostics log", self)
        self.log_dock.setObjectName("log")
        self.log_dock.setWidget(self.log_panel)
        self.addDockWidget(QtCore.Qt.BottomDockWidgetArea, self.log_dock)
        self.log_dock.hide()
        tb.addSeparator()
        act = self.log_dock.toggleViewAction()
        act.setText("Log")
        act.setToolTip("Show the diagnostics log")
        tb.addAction(act)

        self.overlay = ProgressOverlay(self)  # child of the window, not of the splitter
        self.toast = Toast(self)
        self.overlay.cancel_clicked.connect(self.cancel_job)
        self.job = None
        self.show_timer = QtCore.QTimer(self)
        self.show_timer.setSingleShot(True)
        self.show_timer.timeout.connect(self._show_overlay)
        self.pending_measure = False
        self.pending_preview = False
        self.history, self.hpos, self.dirty = [], 0, False
        self.setAcceptDrops(True)
        self.act_open.setShortcut(QtGui.QKeySequence.Open)
        self.act_open.setToolTip("Open an FBX, OBJ or GLB model (Ctrl+O), or drop one on the window")
        self.set_enabled(False)
        self.update_hints()

    # ------------------------------------------------------------ helpers
    def set_enabled(self, on):
        for w in (self.act_export, self.act_zip, self.act_compress, self.act_rig, self.fit_btn, self.table,
                  self.preset, self.depth, self.reset_btn):
            w.setEnabled(on)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.overlay.isVisible():
            self.overlay.setGeometry(self.centralWidget().geometry())

    def session_report(self):
        s = self.session
        if s is None:
            return {"model": None}
        return {
            "file": os.path.basename(s.scene.path), "summary": s.scene.summary(), "kind": s.scene.kind,
            "frame": {"up": "XYZ"[s.frame.up], "up_sign": s.frame.up_sign, "lat": "XYZ"[s.frame.lat]},
            "posed_for_measuring": s.posed, "arms_from": s.base.arm_source, "crotch_pct": s.base.crotch_pct,
            "measured": s.base.widths, "now": s.current_meas.widths, "targets": self.targets,
            "factors": s.factors, "auto_rig": getattr(s, "rig", None) is not None,
            "options": {"depth": self.depth.value(), "keep_chest": self.keep_chest.isChecked(),
                        "max_change": self.max_change.value(), "preset_head_rows": self.head_rows.isChecked()},
            "warnings": getattr(s, "warnings", []),
        }

    def run_job(self, title, fn, on_done=None, cancellable=True, on_cancel=None, overlay=True, on_fail=None,
                notify=False):
        """Run fn(progress) on a worker thread. The window stays responsive;
        the overlay appears if the work takes longer than a moment."""
        if self.job is not None:
            logs.log.debug("job %r skipped: %r still running", title, self.job.title)
            return False
        w = Worker(title, fn, self)
        self.job = w
        self._job_overlay = overlay
        self._job_cancellable = cancellable
        if overlay:
            self.menu_lock(True)
            self.show_timer.start(150)
        self.sbar.setRange(0, 0)
        self.sbar.show()
        self.status.showMessage(title + "…")

        def prog(f, t):
            if overlay:
                self.overlay.set_progress(f, t)
            if f >= 0:
                self.sbar.setRange(0, 1000)
                self.sbar.setValue(int(f * 1000))
            if t:
                self.status.showMessage(f"{title}: {t}")

        t_start = time.time()

        def end():
            if notify:
                self._job_took = time.time() - t_start
                # flash the taskbar button when the window is in the background
                QtWidgets.QApplication.alert(self, 0)
            self.show_timer.stop()
            self.overlay.finish()
            self.sbar.hide()
            if overlay:
                self.menu_lock(False)
            self.job = None
            w.deleteLater()
            self.update_undo()

        def ok(r):
            end()
            if on_done:
                try:
                    on_done(r)
                except Exception as e:
                    self.error(f"{title} failed", e, traceback.format_exc())
            self._after_job()

        def bad(msg, tb, user):
            end()
            if on_fail:
                on_fail()
            if notify:
                self.banners.add("error", f"{title} failed", f"{msg}  ·  {self._when()}",
                                 [("Show log", self.log_dock.show)])
            if user:
                self.notice(title, msg)
            else:
                self.error(f"{title} failed", msg, tb)
            self._after_job()

        def stopped():
            end()
            self.status.showMessage(f"{title}: cancelled", 6000)
            if notify:
                self.banners.add("warn", f"{title}: cancelled", self._when())
            if on_cancel:
                on_cancel()
            self._after_job()

        w.progressed.connect(prog)
        w.succeeded.connect(ok)
        w.failed.connect(bad)
        w.stopped.connect(stopped)
        logs.log.info("job started: %s", title)
        w.start()
        return True

    def _when(self):
        took = getattr(self, "_job_took", None)
        t = time.strftime("%H:%M")
        if took is None:
            return f"at {t}"
        m, sec = divmod(int(round(took)), 60)
        return f"finished at {t}, took " + (f"{m} min {sec} s" if m else f"{sec} s")

    def _saved_banner(self, title, path, extra=""):
        folder = os.path.dirname(os.path.abspath(path))
        detail = f"{os.path.basename(path)}  ·  {self._when()}\n{folder}" + (f"\n{extra}" if extra else "")
        self.banners.add("ok", title, detail, [
            ("Open folder", lambda: QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(folder)))])

    def _show_overlay(self):
        if self.job is not None and self._job_overlay:
            self.overlay.start(self.job.title, self._job_cancellable)
            self.overlay.setGeometry(self.centralWidget().geometry())
            # replay the latest step text
            self.overlay.set_progress(-1, self.status.currentMessage().split(": ", 1)[-1])

    def _after_job(self):
        if self.job is not None:
            return
        if self.pending_preview:
            self.pending_preview = self.pending_measure = False
            self.preview()
        elif self.pending_measure:
            self.pending_measure = False
            self.remeasure()

    def cancel_job(self):
        if self.job is not None:
            logs.log.info("cancel requested: %s", self.job.title)
            self.job.cancel()

    def menu_lock(self, on):
        """While a job runs, the toolbar is off and the overlay covers the rest."""
        tb = self.findChild(QtWidgets.QToolBar)
        if tb is not None:
            tb.setEnabled(not on)

    def wait_jobs(self, timeout=120):
        t0 = time.time()
        while (self.job is not None or self.show_timer.isActive()) and time.time() - t0 < timeout:
            QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 50)
            time.sleep(0.01)

    def error(self, title, exc, tb=None):
        msg = str(exc)
        if tb is None and isinstance(exc, BaseException):
            tb = logs.text_of(exc)
        logs.log.error("%s: %s%s", title, msg, ("\n" + tb) if tb else "")
        self.status.showMessage(f"{title}: {msg}", 10000)
        if self.quiet:
            return
        box = QtWidgets.QMessageBox(self)
        box.setIcon(QtWidgets.QMessageBox.Critical)
        box.setWindowTitle(title)
        box.setText(f"<b>{title}</b>")
        box.setInformativeText(msg + "\n\nThe full details are in the diagnostics log.")
        if tb:
            box.setDetailedText(tb)
        open_btn = box.addButton("Open log folder", QtWidgets.QMessageBox.ActionRole)
        show_btn = box.addButton("Show log", QtWidgets.QMessageBox.ActionRole)
        box.addButton(QtWidgets.QMessageBox.Close)
        box.exec()
        if box.clickedButton() is open_btn:
            self.log_panel.open_folder()
        elif box.clickedButton() is show_btn:
            self.log_dock.show()

    def notice(self, title, msg):
        """A problem the user can fix: plain words, no technical details."""
        logs.log.warning("%s: %s", title, msg)
        self.status.showMessage(msg, 12000)
        if not self.quiet:
            QtWidgets.QMessageBox.warning(self, title, msg)

    # -------------------------------------------------------- undo / redo
    def snapshot(self):
        return {"targets": dict(self.targets), "depth": self.depth.value()}

    def record(self, label="edit"):
        """Remember the current widths for undo, and autosave them for this model."""
        if not self.session:
            return
        snap = self.snapshot()
        if self.history and self.history[self.hpos] == snap:
            return
        del self.history[self.hpos + 1:]
        self.history.append(snap)
        if len(self.history) > 200:
            self.history.pop(0)
        self.hpos = len(self.history) - 1
        self.dirty = self.hpos > 0
        logs.log.debug("history: %s (%d steps)", label, len(self.history))
        self.update_undo()
        self.autosave()

    def update_undo(self):
        can_undo = self.session is not None and self.hpos > 0
        can_redo = self.session is not None and self.hpos < len(self.history) - 1
        self.act_undo.setEnabled(can_undo and self.job is None)
        self.act_redo.setEnabled(can_redo and self.job is None)
        self.act_undo.setToolTip("Undo the last width change (Ctrl+Z)" if can_undo else "Nothing to undo yet")
        self.act_redo.setToolTip("Redo (Ctrl+Y)" if can_redo else "Nothing to redo")

    def undo(self):
        if self.hpos > 0 and self.job is None:
            self.hpos -= 1
            self.restore(self.history[self.hpos])

    def redo(self):
        if self.hpos < len(self.history) - 1 and self.job is None:
            self.hpos += 1
            self.restore(self.history[self.hpos])

    def restore(self, snap):
        self.targets = dict(snap["targets"])
        self._building = True
        self.depth.setValue(snap["depth"])
        self._building = False
        self.session.depth_strength = snap["depth"] / 100
        self.fill_table()
        self.update_undo()
        self.preview(record=False)
        self.autosave()

    def autosave_path(self):
        import hashlib
        key = hashlib.sha1(os.path.abspath(self.session.scene.path).lower().encode()).hexdigest()[:16]
        d = os.path.join(os.path.dirname(logs.log_dir()), "autosave")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, key + ".json")

    def autosave(self):
        import json
        try:
            with open(self.autosave_path(), "w", encoding="utf-8") as f:
                json.dump({"file": self.session.scene.path, "saved": time.strftime("%Y-%m-%d %H:%M"),
                           **self.snapshot()}, f)
        except Exception as e:
            logs.log.warning("Autosave failed: %s", e)

    def offer_restore(self):
        import json
        try:
            p = self.autosave_path()
            if not os.path.exists(p):
                return
            data = json.load(open(p, encoding="utf-8"))
            tg = {int(k): float(v) for k, v in data.get("targets", {}).items()}
        except Exception as e:
            logs.log.warning("Couldn't read the autosave: %s", e)
            return
        base = self.session.base.widths
        if not tg or all(abs(tg.get(n, base.get(n, 0)) - base.get(n, 0)) < 0.5 for n in base):
            return
        if self.quiet:
            return
        r = QtWidgets.QMessageBox.question(
            self, "Restore your widths?",
            f"You changed the widths of this model before (saved {data.get('saved', 'earlier')}).\n"
            "Restore those changes?", QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No)
        if r == QtWidgets.QMessageBox.Yes:
            logs.log.info("Restoring autosaved widths")
            self.record("restore")
            self.targets.update(tg)
            self._building = True
            self.depth.setValue(int(data.get("depth", 100)))
            self._building = False
            self.session.depth_strength = self.depth.value() / 100
            self.fill_table()
            self.record("autosave restored")
            self.fit()

    # -------------------------------------------------------- safety nets
    def closeEvent(self, e):
        if self.job is not None:
            r = QtWidgets.QMessageBox.question(self, "Work still running",
                                               f"{self.job.title} is still running. Stop it and quit?")
            if r != QtWidgets.QMessageBox.Yes:
                e.ignore()
                return
            self.job.cancel()
            self.job.wait(5000)
        if self.dirty and not self.quiet:
            r = QtWidgets.QMessageBox.question(
                self, "Quit without exporting?",
                "Your width changes aren't exported yet. They're kept, and you'll be offered them the next "
                "time you open this model.\n\nQuit now?")
            if r != QtWidgets.QMessageBox.Yes:
                e.ignore()
                return
        logs.log.info("Window closed")
        e.accept()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if urls and self.job is None:
            self.open_file(urls[0])

    def update_hints(self):
        """Explain why a button is off, right on its tooltip."""
        s = self.session
        busy = self.job is not None
        if s is None:
            why = "Open a model first"
            for a in (self.act_export, self.act_zip, self.act_rig, self.act_compress):
                a.setToolTip(why)
            for wdg in (self.fit_btn, self.preset, self.reset_btn, self.table, self.depth):
                wdg.setToolTip(why)
            return
        self.preset.setToolTip("Picking a preset sets all 22 target widths from the width map and reshapes "
                               "the model to them")
        self.table.setToolTip("")
        self.depth.setToolTip("How much front-to-back depth scales along with the width (0 = width only)")
        self.reset_btn.setToolTip("Back to the model's own widths")
        self.act_export.setToolTip("Save the reshaped model" if not busy else "Wait for the current work")
        self.act_zip.setToolTip("A zip to upload on mixamo.com (reshape before rigging)")
        rigged = s.scene.has_skin or getattr(s, "rig", None) is not None
        self.act_compress.setEnabled(not rigged and not busy)
        if rigged:
            self.act_compress.setToolTip("Compress works on a model without a skeleton: simplifying would break "
                                         "its skin weights. Compress the Tripo model first, then rig it.")
        else:
            tris = len(s.tris)
            self.act_compress.setToolTip(f"Make a light copy (about {settings.get('compress_triangles'):,} triangles, "
                                         f"texture baked; change it in Settings) of this "
                                         f"{tris:,}-triangle model and open it. The original file stays as it is.")
        if s.scene.has_skin:
            self.act_rig.setEnabled(False)
            self.act_rig.setToolTip("This model already has a rig"
                                    + (" (auto-rig added)" if getattr(s, "rig", None) is not None else ""))
        else:
            self.act_rig.setToolTip("Add a basic Mixamo-named rig to a model that has none")
        self.fit_btn.setToolTip("Re-measure and correct until every band hits its target")

    # -------------------------------------------------------------- files
    def open_file(self, path=None):
        if not path:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open model", "",
                                                            "3D models (*.fbx *.obj *.glb);;All files (*)")
        if not path:
            return
        from .validate import UserError, check_file
        try:
            check_file(path)
        except UserError as e:
            self.notice("Can't open this file", str(e))
            return
        if self.dirty and not self.quiet:
            r = QtWidgets.QMessageBox.question(
                self, "Open another model?",
                "Your width changes to this model aren't exported yet. They're kept and offered again "
                "the next time you open it.\n\nOpen the other model?")
            if r != QtWidgets.QMessageBox.Yes:
                return
        opts = dict(up=self.up_box.currentText(), apose_angle=self.angle.value(),
                    use_apose=self.apose_box.isChecked(), depth_strength=self.depth.value() / 100,
                    keep_chest=self.keep_chest.isChecked(), max_change=self.max_change.value() / 100)

        def work(pr):
            return Session(path, progress=pr, **opts)

        def done(sess):
            self.session = sess
            self.after_load()
            self.history, self.hpos, self.dirty = [], 0, False
            self.record("opened")
            self.dirty = False
            self.status.showMessage(f"Loaded {os.path.basename(path)}", 8000)
            self.setWindowTitle(f"Body Shape Editor {__version__} - {os.path.basename(path)}")
            self.offer_restore()

        self.run_job(f"Opening {os.path.basename(path)}", work, done)

    def after_load(self):
        s = self.session
        self.views.setCurrentWidget(self.tabs)
        self.targets = {n: s.base.widths.get(n, 0.0) for n, *_ in BANDS}
        self.fill_table()
        self.set_enabled(True)
        self.act_rig.setEnabled(not s.scene.has_skin)
        self.update_info()
        self.update_hints()
        self.refresh_views(s.base)

    def update_info(self):
        s = self.session
        sc = s.scene
        lines = [sc.summary()]
        lines.append(f"Up axis {'XYZ'[s.frame.up]}{'' if s.frame.up_sign > 0 else ' (down)'}, "
                     f"height {s.base.height:.3g} units")
        if s.posed:
            lines.append(f"Arms lowered to {self.angle.value()}° for measuring (the file keeps its pose).")
        src = {"rig": "the rig's arm weights", "shape": "the silhouette"}.get(s.base.arm_source, "")
        if src:
            lines.append(f"Arms found from {src}.")
        if getattr(s, "rig", None) is not None:
            lines.append("Auto-rig added: export as FBX to keep it.")
        if s.base.crotch_pct:
            lines.append(f"Crotch at {s.base.crotch_pct:.1f} % of height.")
        self.info.setText("\n".join(lines))
        self.update_rig_badge()
        warns = getattr(s, "warnings", [])
        self.warn_box.setVisible(bool(warns))
        self.warn_box.setText("\n".join("⚠ " + w for w in warns))

    def update_rig_badge(self):
        s = self.session
        if not s:
            self.rig_badge.setVisible(False)
            return
        n, where = s.skeleton_info()
        style = ("QLabel {{ background: {bg}; color: #10141c; border-radius: 6px; padding: 5px 9px; "
                 "font-weight: 600; }}")
        if n:
            self.rig_badge.setText(f"Skeleton: {n} bones ({where}). Export keeps it; "
                                   "Export Mixamo zip leaves it out.")
            self.rig_badge.setStyleSheet(style.format(bg="#f0a35a"))
            self.rig_badge.setToolTip("Mixamo's Auto-Rigger can't use a file that already has a skeleton. "
                                      "Export Mixamo zip always writes the mesh only, so Mixamo can rig it.")
        else:
            self.rig_badge.setText("No skeleton: mesh only, ready for Mixamo's Auto-Rigger.")
            self.rig_badge.setStyleSheet(style.format(bg="#5cd69a"))
            self.rig_badge.setToolTip("Use Export Mixamo zip and upload the zip on mixamo.com.")
        self.rig_badge.setVisible(True)

    def reload_frame(self, *_):
        if not self.session or self.job is not None:
            return
        s = self.session
        s.up = self.up_box.currentText()
        s.use_apose = self.apose_box.isChecked()
        s.apose_angle = self.angle.value()
        # measuring again changes the session as it goes, so it always runs to the end
        self.run_job("Measuring", lambda pr: s.prepare(pr), lambda _: self.after_load(), cancellable=False)

    def export_file(self):
        if not self.session:
            return
        s = self.session
        rigged = s.scene.has_skin
        kind = "rigged" if getattr(s, "rig", None) is not None or rigged else "reshaped"
        base = os.path.splitext(export_name(s.scene.path, kind, "", self.last_export_dir))[0]
        filters = []
        if s.scene.kind == "fbx" or getattr(s, "rig", None) is not None:
            filters.append("FBX (*.fbx)")
        if s.scene.kind == "glb":
            filters.append("GLB (*.glb)")
            if getattr(s, "rig", None) is None:
                filters.append("FBX (*.fbx)")
        if s.scene.kind == "obj" and getattr(s, "rig", None) is None:
            filters.insert(0, "OBJ (*.obj)")
        filters.append("OBJ, shape only (*.obj)")
        path, flt = QtWidgets.QFileDialog.getSaveFileName(self, "Export model", base + _default_ext(s),
                                                          ";;".join(dict.fromkeys(filters)))
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += _default_ext(s)
        if os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(s.scene.path)):
            self.notice("Choose another name", "That is the file you opened. Save under a new name so the "
                                               "original stays safe.")
            return
        move = self.move_joints.isChecked()

        def done(_):
            self.dirty = False
            self.last_export_dir = os.path.dirname(os.path.abspath(path))
            out = getattr(s, "last_export_path", path) or path
            self.status.showMessage(f"Saved {out}", 10000)
            n_bones, where = s.skeleton_info()
            note = ""
            if n_bones and path.lower().endswith(".obj"):
                note = "OBJ files hold no rig. Export FBX to keep the skeleton."
            elif n_bones and path.lower().endswith(".fbx"):
                note = f"Has a skeleton ({n_bones} bones). For Mixamo, use Export Mixamo zip instead."
            if os.path.dirname(os.path.abspath(out)) != self.last_export_dir:
                n = len(os.listdir(os.path.dirname(out)))
                note = (f"{n} files (model, materials, textures) are together in the folder "
                        f"{os.path.basename(os.path.dirname(out))}. " + note).strip()
            self._saved_banner("Export finished", out, note)

        self.run_job("Exporting", lambda pr: s.export(path, move_joints=move, progress=pr), done, notify=True)

    def export_zip(self):
        if not self.session:
            return
        base = export_name(self.session.scene.path, "mixamo", ".zip", self.last_export_dir)
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export Mixamo zip", base, "Zip (*.zip)")
        if not path:
            return
        s = self.session

        n_bones, _ = s.skeleton_info()

        def done(_):
            self.dirty = False
            self.last_export_dir = os.path.dirname(os.path.abspath(path))
            self.status.showMessage(f"Saved {path}", 10000)
            extra = ("Mesh only, ready to upload on mixamo.com"
                     + (f"; the skeleton ({n_bones} bones) was left out." if n_bones else "."))
            self._saved_banner("Mixamo zip finished", path, extra)

        self.run_job("Writing the Mixamo zip", lambda pr: s.export_mixamo_zip(path, progress=pr), done,
                     notify=True)

    def compress(self):
        """Make a low-poly copy of the model's current shape, save it with a dated name and open it."""
        s = self.session
        if not s or self.job is not None:
            return
        if s.scene.has_skin or getattr(s, "rig", None) is not None:
            self.notice("Compress needs a model without a skeleton",
                        "Simplifying the mesh would break its skin weights. Compress the Tripo model first, "
                        "then rig it (Mixamo or Auto-rig).")
            return
        from . import lowpoly
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("Compress")
        form = QtWidgets.QFormLayout(dlg)
        tris = len(s.tris)
        form.addRow(QtWidgets.QLabel(f"Now: {tris:,} triangles. The copy keeps the shape you have now; the "
                                     "original file isn't changed."))
        target = QtWidgets.QSpinBox()
        target.setRange(1000, 1000000)
        target.setSingleStep(1000)
        target.setGroupSeparatorShown(True)
        target.setValue(min(settings.get("compress_triangles"), max(1000, tris)))
        form.addRow("Target triangles", target)
        tex = QtWidgets.QComboBox()
        tex.addItems([str(v) for v in settings.TEXTURE_SIZES])
        tex.setCurrentText(str(settings.get("compress_texture")))
        form.addRow("Texture size (px)", tex)
        form.addRow(QtWidgets.QLabel("Defaults come from Settings. Changes here apply to this copy only."))
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.button(QtWidgets.QDialogButtonBox.Ok).setText("Compress")
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if not self.quiet and dlg.exec() != QtWidgets.QDialog.Accepted:
            return
        n_target, size = target.value(), int(tex.currentText())
        path = export_name(s.scene.path, "lowpoly", ".glb")

        def done(res):
            note = ("Texture baked onto new UVs." if res.get("textured")
                    else "No texture carried over (only GLB textures are read).")
            self._saved_banner(f"Compressed: {res['from_triangles']:,} to {res['triangles']:,} triangles",
                               path, note + " Opening it now; the original file is unchanged.")
            self.dirty = False   # the copy keeps the current shape
            self.open_file(path)

        self.run_job("Compressing", lambda pr: lowpoly.make_lowpoly(s, path, n_target, size, progress=pr), done,
                     notify=True)

    def open_settings(self):
        """Defaults that last between runs (saved in the app's data folder)."""
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("Settings")
        form = QtWidgets.QFormLayout(dlg)
        form.addRow(QtWidgets.QLabel("<b>Compress</b>"))
        target = QtWidgets.QSpinBox()
        lo, hi = settings.RANGES["compress_triangles"]
        target.setRange(lo, hi)
        target.setSingleStep(500)
        target.setGroupSeparatorShown(True)
        target.setValue(settings.get("compress_triangles"))
        target.setToolTip(f"Triangles in the light copy. Default {settings.DEFAULTS['compress_triangles']:,}.")
        form.addRow("Target triangles", target)
        tex = QtWidgets.QComboBox()
        tex.addItems([str(v) for v in settings.TEXTURE_SIZES])
        tex.setCurrentText(str(settings.get("compress_texture")))
        form.addRow("Texture size (px)", tex)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Save | QtWidgets.QDialogButtonBox.Cancel
                                        | QtWidgets.QDialogButtonBox.RestoreDefaults)

        def restore():
            target.setValue(settings.DEFAULTS["compress_triangles"])
            tex.setCurrentText(str(settings.DEFAULTS["compress_texture"]))
        bb.button(QtWidgets.QDialogButtonBox.RestoreDefaults).clicked.connect(restore)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        self._settings_dialog = dlg     # for tests
        self._settings_fields = (target, tex)
        if not self.quiet and dlg.exec() != QtWidgets.QDialog.Accepted:
            return
        ok = settings.save({"compress_triangles": target.value(), "compress_texture": int(tex.currentText())})
        if ok:
            self.status.showMessage(f"Settings saved: Compress target {settings.get('compress_triangles'):,} "
                                    f"triangles, {settings.get('compress_texture')} px texture", 6000)
        else:
            self.banners.add("warn", "Settings couldn't be saved",
                             "They apply until you close the app. The log has the reason.")
        if self.session:
            self.update_hints()

    def autorig(self):
        s = self.session
        if not s or s.scene.has_skin:
            return
        if len(s.tris) > RIG_DENSE_ABOVE and not self.quiet:
            # very dense meshes rig worse (arm finding) and slowly: offer Compress first
            box = QtWidgets.QMessageBox(self)
            box.setIcon(QtWidgets.QMessageBox.Question)
            box.setWindowTitle("Auto-rig a dense model?")
            box.setText(f"This model has {len(s.tris):,} triangles.")
            box.setInformativeText(
                f"Rigging works best on a compressed copy (about {settings.get('compress_triangles'):,} "
                "triangles): the arms and hands are found more reliably and the rig is ready much faster. "
                "Compress first, then press Auto-rig on the copy it opens.")
            comp = box.addButton("Compress first", QtWidgets.QMessageBox.AcceptRole)
            anyway = box.addButton("Rig anyway", QtWidgets.QMessageBox.DestructiveRole)
            box.addButton(QtWidgets.QMessageBox.Cancel)
            box.setDefaultButton(comp)
            box.exec()
            if box.clickedButton() is comp:
                self.compress()
                return
            if box.clickedButton() is not anyway:
                return
            logs.log.info("Auto-rig on a dense model (%d triangles) at the user's choice", len(s.tris))
        keep = dict(self.targets)

        def done(rig):
            self.after_load()
            self.targets = keep
            self.fill_table()
            fi = getattr(rig, "finger_info", {}) or {}
            modes = sorted({v.get("mode", "") for v in fi.values()} - {""})
            fingers = ("fingers placed from Mixamo's standard hand" if modes == ["template"]
                       else "fingers found in the mesh" if modes == ["detected"] else "fingers placed")
            self.banners.add("ok", f"Auto-rig finished: {len(rig.names)} Mixamo bones",
                             f"{fingers}  ·  {self._when()}\nNot saved yet: Export as FBX to keep the rig "
                             "(the file name gets _rigged_ and the date).")
            self.fit()

        self.run_job("Building a rig", lambda pr: s.autorig(progress=pr), done, notify=True)

    # -------------------------------------------------------------- table
    def fill_table(self):
        self._building = True
        s = self.session
        for i, (n, name, pct, kind) in enumerate(BANDS):
            cur = s.base.widths.get(n, 0.0)
            self.now_items[n].setText(f"{s.current_meas.widths.get(n, 0):.0f}")
            yp = s.base.y_pct.get(n)
            if n in (7, 21, 22) and yp is not None:
                self.table.item(i, 2).setText(f"{yp:.1f}")
            self.spins[n].setValue(self.targets.get(n, cur))
            ratio = (self.targets.get(n, cur) / cur) if cur else 1.0
            if n == 22:
                ratio = 1 + (self.targets.get(n, cur) - cur) / max(cur, 1)
            self.sliders[n].setValue(int(round(100 * ratio)))
            self.spins[n].setEnabled(cur > 0)
            self.sliders[n].setEnabled(cur > 0)
        self._building = False

    def target_changed(self, n, v):
        if self._building or not self.session:
            return
        if abs(self.targets.get(n, -1.0) - float(v)) < 0.5:
            return   # nothing changed (e.g. Enter pressed again)
        self.targets[n] = float(v)
        cur = self.session.base.widths.get(n, 0)
        self._building = True
        if cur:
            self.sliders[n].setValue(int(round(100 * v / cur)))
        self._building = False
        self.preview()

    def slider_changed(self, n, v):
        if self._building or not self.session:
            return
        cur = self.session.base.widths.get(n, 0)
        self.targets[n] = cur * v / 100.0
        self._building = True
        self.spins[n].setValue(self.targets[n])
        self._building = False
        self.preview()

    def option_changed(self, *_):
        if self.session and not self._building:
            self.session.keep_chest = self.keep_chest.isChecked()
            self.session.max_change = self.max_change.value() / 100
            self.preview()

    def depth_changed(self, v):
        self.depth_lab.setText(f"{v}%")
        if self.session and not self._building:
            self.session.depth_strength = v / 100
            self.preview()

    def preset_picked(self, index):
        name = self.preset.itemText(index)
        if index <= 0:
            return
        if not self.session:
            self.notice("Open a model first", "Open a model first, then pick a preset to reshape it.")
            self.preset.setCurrentIndex(0)
            return
        self.apply_preset(name)

    def apply_preset(self, name):
        """Set every target from a column of the width map and fit to it."""
        if not self.session or self.job is not None:
            return
        logs.log.info("Preset: %s", name)
        if name == MODEL_OWN:
            self.targets = {n: self.session.base.widths.get(n, 0.0) for n, *_ in BANDS}
        else:
            self.targets = {n: float(v) for n, v in PRESETS[name].items()}
            if not self.head_rows.isChecked():
                for n in (1, 2, 3):
                    self.targets[n] = self.session.base.widths.get(n, 0.0)
        idx = self.preset.findText(name)
        if idx >= 0:
            self.preset.setCurrentIndex(idx)
        self.fill_table()
        self._applied_name = name
        self.fit()

    def load_preset(self):  # kept for older scripts
        self.apply_preset(self.preset.currentText())

    def factors(self):
        s = self.session
        f = {}
        for n, *_ in BANDS:
            if n == 22:
                continue
            cur = s.base.widths.get(n, 0)
            f[n] = (self.targets.get(n, cur) / cur) if cur else 1.0
            mc = getattr(s, "max_change", None)
            if mc:
                f[n] = min(max(f[n], 1 - mc), 1 + mc)
        st = self.targets.get(22, 0) - s.base.widths.get(22, 0) if s.base.widths.get(22) else 0.0
        return f, st

    def preview(self, record=True):
        s = self.session
        if self.job is not None:  # the shape is being worked on; update again when it's done
            self.pending_preview = True
            return
        f, st = self.factors()
        v = s.preview_fast(f, st) if hasattr(s, "preview_fast") else s.preview(f, st)
        self.v3d.show_model(s, v, None, show_bands=False)
        self._record_next = record
        self.timer.start()

    def remeasure(self):
        s = self.session
        if not s:
            return
        if getattr(self, "_record_next", False):
            self._record_next = False
            self.record("width change")
        if self.job is not None:
            self.pending_measure = True
            return

        def done(m):
            for n, *_ in BANDS:
                self.now_items[n].setText(f"{m.widths.get(n, 0):.0f}")
            self.refresh_views(m)

        # quick: shown in the status bar only, so dragging a slider never flashes the overlay
        self.run_job("Measuring", lambda pr: s.remeasure(progress=pr), done, overlay=False)

    def fit(self):
        s = self.session
        if not s:
            return
        keep_f, keep_st = dict(s.factors), s.stance_px
        targets = {n: v for n, v in self.targets.items() if v}

        def done(m):
            for n, *_ in BANDS:
                self.now_items[n].setText(f"{m.widths.get(n, 0):.0f}")
            self.refresh_views(m)
            off = [n for n, *_ in BANDS if self.targets.get(n) and abs(m.widths.get(n, 0) - self.targets[n]) > 2]
            self.record("fit")
            msg = ("All 22 bands are within 2 px of their targets" if not off else
                   "Close: band" + ("s " if len(off) > 1 else " ") + ", ".join(map(str, off))
                   + " couldn't reach the target within 2 px")
            self.status.showMessage(msg, 10000)
            name = getattr(self, "_applied_name", None)
            self._applied_name = None
            head = ("Back to the model's own widths" if name == MODEL_OWN else f"Applied {name}") if name \
                else "Fitted to your targets"
            clamped = getattr(s, "clamped", {})
            if clamped:
                msg += ("\nLimited to the max change: band" + ("s " if len(clamped) > 1 else " ")
                        + ", ".join(map(str, sorted(clamped))))
            self.toast.show_text(f"{head}\n{msg}", warn=bool(off), ms=5000 if clamped else 3500)

        def undo():
            # back to the shape before the fit; on a dense model only the light copy is
            # reshaped here (the full mesh follows when it's needed), so the window never stalls
            s.preview_fast(keep_f, keep_st)
            self.v3d.show_model(s, s.view_verts(), None, show_bands=False)
            self.pending_measure = True

        self.run_job("Fitting to the targets", lambda pr: s.solve(targets, progress=pr), done,
                     on_cancel=undo, on_fail=undo)

    def reset(self):
        if not self.session or self.job is not None:
            return
        self.session.reset()
        self.preset.setCurrentIndex(0)
        self.targets = {n: self.session.base.widths.get(n, 0.0) for n, *_ in BANDS}
        self.fill_table()
        self.refresh_views(self.session.base)
        self.record("reset")

    def refresh_views(self, meas):
        s = self.session
        changed = meas is not s.base
        self.sil.set_image(silhouette_image(meas, s.base if changed else None))
        self.v3d.show_model(s, s.view_verts(), meas)


_STAMP_RE = re.compile(r"_(reshaped|rigged|mixamo|diagnostics|lowpoly)_\d{4}-\d{2}-\d{2}_\d{4,6}(_\d+)?$")


def model_stem(path):
    """The model's own name, without an earlier export's suffix and date."""
    stem = os.path.splitext(os.path.basename(path))[0]
    stem = _STAMP_RE.sub("", stem)
    stem = re.sub(r"[^\w.-]+", "_", stem).strip("_") or "model"
    return stem


def export_name(model_path, kind, ext, folder=None):
    """<model>_<kind>_<YYYY-MM-DD_HHMM><ext>, e.g. hero_reshaped_2026-12-22_1930.glb.
    A second export in the same minute gets _2, _3 and so on."""
    folder = folder or os.path.dirname(os.path.abspath(model_path))
    base = f"{model_stem(model_path)}_{kind}_{time.strftime('%Y-%m-%d_%H%M')}"
    path = os.path.join(folder, base + ext)
    k = 2
    while os.path.exists(path):
        path = os.path.join(folder, f"{base}_{k}{ext}")
        k += 1
    return path


def _default_ext(s):
    if s.scene.kind == "fbx" or getattr(s, "rig", None) is not None:
        return ".fbx"
    return ".glb" if s.scene.kind == "glb" else ".obj"


def _install_crash_guard(win):
    """Any error that escapes is logged and shown; the window stays open."""
    import sys
    state = {"showing": False}

    def hook(et, ev, tb):
        logs._excepthook(et, ev, tb)
        if issubclass(et, KeyboardInterrupt):
            return
        if state["showing"]:
            return
        state["showing"] = True
        try:
            text = "".join(traceback.format_exception(et, ev, tb))
            QtCore.QTimer.singleShot(0, lambda: (win.error("Something went wrong", ev, text),
                                                 state.update(showing=False)))
        except Exception:
            state["showing"] = False
    sys.excepthook = hook


def _crash_notice(win):
    box = QtWidgets.QMessageBox(win)
    box.setIcon(QtWidgets.QMessageBox.Warning)
    box.setWindowTitle("The editor closed unexpectedly last time")
    box.setText("The editor closed unexpectedly last time.")
    box.setInformativeText("Your width changes were autosaved and will be offered when you open the model. "
                           "If it happens again, use Log, then Save diagnostics, and send the zip.")
    box.setDetailedText(logs.previous_crash or "")
    box.exec()


def run(path=None, screenshot=None):
    import sys
    logs.setup()
    logs.install_qt_handler()
    if os.environ.get("BODYEDIT_SOFTWARE_GL") or "--software-gl" in sys.argv:
        logs.log.info("Using software OpenGL")
        QtCore.QCoreApplication.setAttribute(QtCore.Qt.AA_UseSoftwareOpenGL)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    dark_palette(app)
    w = Window()
    w.quiet = bool(screenshot)
    _install_crash_guard(w)
    w.show()
    if logs.previous_crash and not screenshot:
        QtCore.QTimer.singleShot(300, lambda: _crash_notice(w))
    if screenshot:
        steps = []

        def note(msg):
            steps.append(msg)
            with open(screenshot.replace(".png", "_log.txt"), "w", encoding="utf-8") as f:
                f.write("\n".join(steps) + "\n")

        def shot():
            try:
                note("window shown")
                w.grab().save(screenshot.replace(".png", "_empty.png"))
                if path:
                    w.open_file(path)
                    w.wait_jobs()
                    note("opened: " + (w.session.scene.summary() if w.session else "FAILED"))
                    if w.session:
                        w.apply_preset("VESPRA TUNED")
                        # catch the progress overlay part way through
                        t0 = time.time()
                        while time.time() - t0 < 0.6:
                            app.processEvents()
                            time.sleep(0.01)
                        w.grab().save(screenshot.replace(".png", "_progress.png"))
                        note("progress overlay shown: %s" % w.overlay.isVisible())
                        w.wait_jobs()
                        note("preset fitted: " + w.status.currentMessage())
                w.log_dock.show()
                for _ in range(20):
                    app.processEvents()
                    time.sleep(0.01)
                for i in range(w.tabs.count()):
                    w.tabs.setCurrentIndex(i)
                    for _ in range(5):
                        app.processEvents()
                    w.grab().save(screenshot.replace(".png", f"_{i}.png"))
                    note(f"saved tab {i}")
            except Exception:
                note(traceback.format_exc())
            os._exit(0)
        QtCore.QTimer.singleShot(1000, shot)
        QtCore.QTimer.singleShot(90000, lambda: (note("watchdog"), os._exit(3)))
    elif path:
        w.open_file(path)
    return app.exec()
