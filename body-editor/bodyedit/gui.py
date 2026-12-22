"""Body Shape Editor window."""
from __future__ import annotations

import os
import traceback

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from . import __version__
from .bands import BANDS, PRESET_NAMES, PRESETS, REF_HEIGHT
from .core import Session

GREEN = QtGui.QColor(60, 220, 140)
ORANGE = QtGui.QColor(240, 150, 60)
BODY = QtGui.QColor(132, 146, 178)
ARMS = QtGui.QColor(95, 104, 128)
BG = QtGui.QColor(24, 28, 36)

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

                def paintGL(self, *a, **k):
                    if self.failed:
                        return
                    try:
                        super().paintGL(*a, **k)
                    except Exception as e:  # old or missing OpenGL driver
                        self.failed = True
                        log(f"3D view failed: {e}")
                        QtCore.QTimer.singleShot(0, outer.show_failure)

            self.view = SafeView()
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
        x, u, z = fr.split(verts)
        # display in X right, Y depth, Z up (pyqtgraph is Z-up)
        pts = np.stack([x, -z, u], 1).astype(np.float32)
        c = pts.mean(0)
        pts -= c
        if self.mesh is None:
            self.mesh = gl.GLMeshItem(vertexes=pts, faces=session.tris.astype(np.uint32), smooth=True,
                                      shader=_studio_shader(), color=(0.66, 0.72, 0.86, 1.0), drawEdges=False)
            self.view.addItem(self.mesh)
            hgt = float(np.ptp(u))
            self.view.setCameraPosition(distance=hgt * 1.5, elevation=8, azimuth=-90)
        else:
            self.mesh.setMeshData(vertexes=pts, faces=session.tris.astype(np.uint32))
        for it in self.lines:
            self.view.removeItem(it)
        self.lines = []
        if show_bands and meas is not None:
            front = float((-z).min()) - c[1] - 0.01 * meas.height
            for n, *_ in BANDS:
                yp = meas.y_pct.get(n)
                if yp is None:
                    continue
                uu = meas.top - yp / 100 * meas.height - c[2]
                for a, b in meas.segments.get(n) or []:
                    xa, xb = meas.col_to_x(a) - c[0], meas.col_to_x(b) - c[0]
                    line = gl.GLLinePlotItem(pos=np.array([[xa, front, uu], [xb, front, uu]], np.float32),
                                             color=(0.24, 0.86, 0.55, 1), width=2, antialias=True)
                    self.view.addItem(line)
                    self.lines.append(line)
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
        tb.addSeparator()
        self.act_rig = tb.addAction("Auto-rig", self.autorig)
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

        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Preset"))
        self.preset = QtWidgets.QComboBox()
        self.preset.addItems(["(current)"] + PRESET_NAMES)
        row.addWidget(self.preset, 1)
        b = QtWidgets.QPushButton("Load targets")
        b.clicked.connect(self.load_preset)
        row.addWidget(b)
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
            sp = QtWidgets.QDoubleSpinBox()
            sp.setRange(0, 4000)
            sp.setDecimals(0)
            sp.setKeyboardTracking(False)
            sp.valueChanged.connect(lambda v, n=n: self.target_changed(n, v))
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
        self.depth.setValue(100)
        self.depth.setToolTip("How much front-to-back depth scales along with the width (0 = width only)")
        self.depth.valueChanged.connect(self.depth_changed)
        opt.addWidget(self.depth, 1)
        self.depth_lab = QtWidgets.QLabel("100%")
        opt.addWidget(self.depth_lab)
        rl.addLayout(opt)
        self.move_joints = QtWidgets.QCheckBox("Move rig joints with the shape (keep the skeleton fitted)")
        self.move_joints.setChecked(True)
        rl.addWidget(self.move_joints)

        btns = QtWidgets.QHBoxLayout()
        self.fit_btn = QtWidgets.QPushButton("Fit exactly to targets")
        self.fit_btn.setToolTip("Re-measure and correct until every band hits its target")
        self.fit_btn.clicked.connect(self.fit)
        btns.addWidget(self.fit_btn)
        reset = QtWidgets.QPushButton("Reset")
        reset.clicked.connect(self.reset)
        btns.addWidget(reset)
        rl.addLayout(btns)

        split = QtWidgets.QSplitter()
        split.addWidget(self.tabs)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([880, 620])
        self.setCentralWidget(split)
        self.status = self.statusBar()
        self.set_enabled(False)

    # ------------------------------------------------------------ helpers
    def set_enabled(self, on):
        for w in (self.act_export, self.act_zip, self.act_rig, self.fit_btn, self.table):
            w.setEnabled(on)

    def busy(self, msg):
        self.status.showMessage(msg)
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        QtWidgets.QApplication.processEvents()

    def done(self, msg=""):
        QtWidgets.QApplication.restoreOverrideCursor()
        self.status.showMessage(msg, 8000)

    def error(self, title, exc):
        QtWidgets.QApplication.restoreOverrideCursor()
        log(f"{title}: {exc}\n{traceback.format_exc()}")
        if self.quiet:
            return
        QtWidgets.QMessageBox.critical(self, title, f"{exc}")

    # -------------------------------------------------------------- files
    def open_file(self, path=None):
        if not path:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open model", "",
                                                            "3D models (*.fbx *.obj *.glb);;All files (*)")
        if not path:
            return
        try:
            self.busy(f"Loading {os.path.basename(path)}…")
            self.session = Session(path, up=self.up_box.currentText(), apose_angle=self.angle.value(),
                                   use_apose=self.apose_box.isChecked(),
                                   depth_strength=self.depth.value() / 100)
            self.after_load()
            self.done("Loaded")
        except Exception as e:
            self.error("Could not open the model", e)

    def after_load(self):
        s = self.session
        self.targets = {n: s.base.widths.get(n, 0.0) for n, *_ in BANDS}
        self.fill_table()
        self.set_enabled(True)
        self.act_rig.setEnabled(not s.scene.has_skin)
        self.update_info()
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
        if sc.kind == "glb" and getattr(sc, "glb_skinned", False):
            lines.append("This GLB has a rig: the shape is saved, joints are not moved.")
        self.info.setText("\n".join(lines))

    def reload_frame(self, *_):
        if not self.session:
            return
        try:
            self.busy("Measuring…")
            s = self.session
            s.up = self.up_box.currentText()
            s.use_apose = self.apose_box.isChecked()
            s.apose_angle = self.angle.value()
            s.prepare()
            self.after_load()
            self.done("Measured")
        except Exception as e:
            self.error("Could not measure", e)

    def export_file(self):
        if not self.session:
            return
        s = self.session
        base = os.path.splitext(s.scene.path)[0] + "_reshaped"
        rigged = s.scene.has_skin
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
        try:
            self.busy("Exporting…")
            if not os.path.splitext(path)[1]:
                path += _default_ext(s)
            s.export(path, move_joints=self.move_joints.isChecked())
            self.done(f"Saved {path}")
            note = ""
            if rigged and path.lower().endswith(".obj"):
                note = "\n\nOBJ files hold no rig. Export FBX to keep the skeleton."
            QtWidgets.QMessageBox.information(self, "Exported", f"Saved {path}{note}")
        except Exception as e:
            self.error("Could not export", e)

    def export_zip(self):
        if not self.session:
            return
        base = os.path.splitext(self.session.scene.path)[0] + "_mixamo.zip"
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export Mixamo zip", base, "Zip (*.zip)")
        if not path:
            return
        try:
            self.busy("Writing the Mixamo zip…")
            self.session.export_mixamo_zip(path)
            self.done(f"Saved {path}")
            QtWidgets.QMessageBox.information(self, "Exported", f"Saved {path}\n\nUpload this zip on mixamo.com.")
        except Exception as e:
            self.error("Could not export", e)

    def autorig(self):
        s = self.session
        if not s or s.scene.has_skin:
            return
        try:
            self.busy("Building a rig…")
            keep = dict(self.targets)
            s.autorig()
            self.after_load()
            self.targets = keep
            self.fill_table()
            self.fit()
            self.done("Rig added. Export as FBX to keep it.")
            QtWidgets.QMessageBox.information(
                self, "Auto-rig",
                "A basic Mixamo-named rig was added (27 joints, no fingers).\n"
                "Export as FBX to keep it. For animation-quality weights, Mixamo's own rig is still better.")
        except Exception as e:
            self.error("Auto-rig failed", e)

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

    def depth_changed(self, v):
        self.depth_lab.setText(f"{v}%")
        if self.session:
            self.session.depth_strength = v / 100
            self.preview()

    def load_preset(self):
        if not self.session:
            return
        name = self.preset.currentText()
        if name == "(current)":
            self.targets = {n: self.session.base.widths.get(n, 0.0) for n, *_ in BANDS}
        else:
            self.targets = {n: float(v) for n, v in PRESETS[name].items()}
        self.fill_table()
        self.fit()

    def factors(self):
        s = self.session
        f = {}
        for n, *_ in BANDS:
            if n == 22:
                continue
            cur = s.base.widths.get(n, 0)
            f[n] = (self.targets.get(n, cur) / cur) if cur else 1.0
        st = self.targets.get(22, 0) - s.base.widths.get(22, 0) if s.base.widths.get(22) else 0.0
        return f, st

    def preview(self):
        s = self.session
        f, st = self.factors()
        s.preview(f, st)
        self.v3d.show_model(s, s.current, None, show_bands=False)
        self.timer.start()

    def remeasure(self):
        s = self.session
        if not s:
            return
        try:
            m = s.remeasure()
            for n, *_ in BANDS:
                self.now_items[n].setText(f"{m.widths.get(n, 0):.0f}")
            self.refresh_views(m)
        except Exception as e:
            self.error("Could not measure", e)

    def fit(self):
        s = self.session
        if not s:
            return
        try:
            self.busy("Fitting to the targets…")
            m = s.solve({n: v for n, v in self.targets.items() if v})
            for n, *_ in BANDS:
                self.now_items[n].setText(f"{m.widths.get(n, 0):.0f}")
            self.refresh_views(m)
            off = [n for n, *_ in BANDS if self.targets.get(n) and abs(m.widths.get(n, 0) - self.targets[n]) > 2]
            self.done("All bands within 2 px of their targets" if not off else
                      "Close, but bands " + ", ".join(map(str, off)) + " are more than 2 px off")
        except Exception as e:
            self.error("Could not fit", e)

    def reset(self):
        if not self.session:
            return
        self.session.reset()
        self.targets = {n: self.session.base.widths.get(n, 0.0) for n, *_ in BANDS}
        self.fill_table()
        self.refresh_views(self.session.base)

    def refresh_views(self, meas):
        s = self.session
        changed = meas is not s.base
        self.sil.set_image(silhouette_image(meas, s.base if changed else None))
        self.v3d.show_model(s, s.current, meas)


def _default_ext(s):
    if s.scene.kind == "fbx" or getattr(s, "rig", None) is not None:
        return ".fbx"
    return ".glb" if s.scene.kind == "glb" else ".obj"


LOG_PATH = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "BodyShapeEditor", "log.txt")


def log(text):
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(text.rstrip() + "\n")
    except OSError:
        pass


def run(path=None, screenshot=None):
    import sys
    if os.environ.get("BODYEDIT_SOFTWARE_GL") or "--software-gl" in sys.argv:
        QtCore.QCoreApplication.setAttribute(QtCore.Qt.AA_UseSoftwareOpenGL)

    def hook(et, ev, tb):
        log("".join(traceback.format_exception(et, ev, tb)))
    sys.excepthook = hook
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    dark_palette(app)
    w = Window()
    w.quiet = bool(screenshot)
    w.show()
    if screenshot:
        steps = []

        def note(msg):
            steps.append(msg)
            with open(screenshot.replace(".png", "_log.txt"), "w", encoding="utf-8") as f:
                f.write("\n".join(steps) + "\n")

        def shot():
            try:
                note("window shown")
                if path:
                    w.open_file(path)
                    note("opened: " + (w.session.scene.summary() if w.session else "FAILED"))
                    if w.session:
                        w.preset.setCurrentText("VESPRA TUNED")
                        w.load_preset()
                        note("preset fitted: " + w.status.currentMessage())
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
