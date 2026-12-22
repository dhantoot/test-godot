"""Background jobs, the progress overlay and the diagnostics log panel."""
from __future__ import annotations

import logging
import math
import os
import time
import traceback

from PySide6 import QtCore, QtGui, QtWidgets

from . import logs
from .progress import Cancelled, Progress

ACCENT = QtGui.QColor(60, 220, 140)
ACCENT2 = QtGui.QColor(46, 160, 110)


# ================================================================ workers
class Worker(QtCore.QThread):
    progressed = QtCore.Signal(float, str)
    succeeded = QtCore.Signal(object)
    failed = QtCore.Signal(str, str, bool)
    stopped = QtCore.Signal()

    def __init__(self, title, fn, parent=None):
        super().__init__(parent)
        self.title = title
        self.fn = fn
        self._cancel = False
        self._last_emit = 0.0
        self.setObjectName(title)

    def cancel(self):
        self._cancel = True

    def _emit(self, frac, text):
        now = time.perf_counter()
        # keep the UI thread from being flooded; always pass the final value
        if frac is not None and frac < 1.0 and now - self._last_emit < 0.03:
            return
        self._last_emit = now
        self.progressed.emit(-1.0 if frac is None else float(frac), text or "")

    def run(self):
        import threading
        threading.current_thread().name = f"job:{self.title}"
        pr = Progress(callback=self._emit, cancelled=lambda: self._cancel)
        from .progress import set_current
        set_current(pr)
        t0 = time.perf_counter()
        try:
            result = self.fn(pr)
            logs.log.debug("job %r finished in %.2f s", self.title, time.perf_counter() - t0)
            self.succeeded.emit(result)
        except Cancelled:
            logs.log.warning("job %r cancelled after %.2f s", self.title, time.perf_counter() - t0)
            self.stopped.emit()
        except MemoryError:
            logs.log.error("job %r ran out of memory\n%s", self.title, traceback.format_exc())
            self.failed.emit("There isn't enough free memory for this. Close other programs, or try a "
                             "lighter version of the model.", traceback.format_exc(), True)
        except BaseException as e:  # noqa: BLE001 - nothing may escape a worker thread
            from .validate import UserError
            tb = traceback.format_exc()
            user = isinstance(e, UserError)
            (logs.log.warning if user else logs.log.error)(
                "job %r stopped after %.2f s: %s\n%s", self.title, time.perf_counter() - t0, e, tb)
            self.failed.emit(str(e) or e.__class__.__name__, tb, user)
        finally:
            set_current(None)


# ========================================================= progress overlay
class Ring(QtWidgets.QWidget):
    """A ring that fills with the percent, or spins when the length is unknown."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(132, 132)
        self.value = -1.0
        self.shown = 0.0
        self.phase = 0.0
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(16)

    def set_value(self, v):
        self.value = v

    def _tick(self):
        self.phase = (self.phase + 0.045) % (2 * math.pi)
        if self.value >= 0:
            self.shown += (self.value - self.shown) * 0.18  # ease towards the real value
        self.update()

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        r = QtCore.QRectF(10, 10, self.width() - 20, self.height() - 20)
        track = QtGui.QPen(QtGui.QColor(255, 255, 255, 28), 9)
        p.setPen(track)
        p.drawEllipse(r)
        grad = QtGui.QConicalGradient(r.center(), 90 - math.degrees(self.phase))
        grad.setColorAt(0.0, ACCENT)
        grad.setColorAt(0.5, ACCENT2)
        grad.setColorAt(1.0, ACCENT)
        pen = QtGui.QPen(QtGui.QBrush(grad), 9)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        p.setPen(pen)
        if self.value < 0:
            start = -math.degrees(self.phase) * 2.2
            span = 70 + 50 * math.sin(self.phase * 1.7)
            p.drawArc(r, int(start * 16), int(-span * 16))
            txt = ""
        else:
            p.drawArc(r, 90 * 16, int(-360 * 16 * max(min(self.shown, 1.0), 0.0)))
            # a soft dot running round the track while waiting
            a = self.phase
            cx, cy = r.center().x(), r.center().y()
            rad = r.width() / 2
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(255, 255, 255, 60))
            p.drawEllipse(QtCore.QPointF(cx + rad * math.sin(a), cy - rad * math.cos(a)), 3, 3)
            txt = f"{int(round(self.shown * 100))}%"
        p.setPen(QtGui.QColor(235, 238, 245))
        f = QtGui.QFont(self.font())
        f.setPointSize(20)
        f.setBold(True)
        p.setFont(f)
        p.drawText(self.rect(), QtCore.Qt.AlignCenter, txt)
        p.end()


class ProgressOverlay(QtWidgets.QWidget):
    """Dims the window and shows the job, its step, percent and elapsed time."""
    cancel_clicked = QtCore.Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self.hide()
        self.card = QtWidgets.QFrame(self)
        self.card.setObjectName("card")
        self.card.setStyleSheet(
            "#card { background: rgba(30,34,44,235); border: 1px solid rgba(60,220,140,90); border-radius: 18px; }"
            "QLabel { background: transparent; }")
        shadow = QtWidgets.QGraphicsDropShadowEffect(self.card)
        shadow.setBlurRadius(40)
        shadow.setOffset(0, 8)
        shadow.setColor(QtGui.QColor(0, 0, 0, 160))
        self.card.setGraphicsEffect(shadow)
        lay = QtWidgets.QVBoxLayout(self.card)
        lay.setContentsMargins(36, 28, 36, 24)
        lay.setSpacing(10)
        self.ring = Ring()
        lay.addWidget(self.ring, 0, QtCore.Qt.AlignHCenter)
        self.title = QtWidgets.QLabel()
        tf = self.title.font()
        tf.setPointSize(14)
        tf.setBold(True)
        self.title.setFont(tf)
        self.title.setAlignment(QtCore.Qt.AlignCenter)
        lay.addWidget(self.title)
        self.step = QtWidgets.QLabel()
        self.step.setAlignment(QtCore.Qt.AlignCenter)
        self.step.setStyleSheet("color: rgb(170,178,192);")
        self.step.setMinimumWidth(340)
        self.step.setWordWrap(True)
        lay.addWidget(self.step)
        self.bar = QtWidgets.QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(5)
        self.bar.setStyleSheet("QProgressBar { background: rgba(255,255,255,25); border: none; border-radius: 2px; }"
                               "QProgressBar::chunk { background: qlineargradient(x1:0,y1:0,x2:1,y2:0,"
                               "stop:0 rgb(46,160,110), stop:1 rgb(60,220,140)); border-radius: 2px; }")
        lay.addWidget(self.bar)
        self.elapsed = QtWidgets.QLabel()
        self.elapsed.setAlignment(QtCore.Qt.AlignCenter)
        self.elapsed.setStyleSheet("color: rgb(120,128,142); font-size: 11px;")
        lay.addWidget(self.elapsed)
        self.cancel_btn = QtWidgets.QPushButton("Cancel")
        self.cancel_btn.setCursor(QtCore.Qt.PointingHandCursor)
        self.cancel_btn.setStyleSheet(
            "QPushButton { padding: 6px 22px; border-radius: 12px; border: 1px solid rgba(255,255,255,60);"
            " background: rgba(255,255,255,12);} QPushButton:hover { background: rgba(255,255,255,30);}")
        self.cancel_btn.clicked.connect(self._cancel)
        lay.addWidget(self.cancel_btn, 0, QtCore.Qt.AlignHCenter)
        self.t0 = 0.0
        self.cancel_at = None
        self.clock = QtCore.QTimer(self)
        self.clock.timeout.connect(self._tick)
        self.fade = 0.0

    def start(self, title, cancellable=True):
        self.title.setText(title)
        self.step.setText("Starting…")
        self.ring.value, self.ring.shown = -1.0, 0.0
        self.bar.setRange(0, 0)
        self.cancel_btn.setEnabled(cancellable)
        self.cancel_btn.setText("Cancel")
        self.cancel_btn.setVisible(cancellable)
        self.t0 = time.perf_counter()
        self.cancel_at = None
        self._tick()
        self.clock.start(250)
        self.raise_()
        self.show()

    def set_progress(self, frac, text):
        if text:
            self.step.setText(text)
        if frac >= 0:
            self.ring.set_value(frac)
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(frac * 1000))

    def finish(self):
        self.clock.stop()
        self.hide()

    def _cancel(self):
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.setText("Cancelling…")
        self.cancel_at = time.perf_counter()
        self.cancel_clicked.emit()

    def _tick(self):
        s = int(time.perf_counter() - self.t0)
        text = f"{s // 60}:{s % 60:02d} elapsed"
        if self.cancel_at is not None:
            w = time.perf_counter() - self.cancel_at
            if w > 3:
                text += f"  ·  stopping at the next safe point ({int(w)} s)"
        self.elapsed.setText(text)

    def resizeEvent(self, e):
        self.card.adjustSize()
        self.card.move((self.width() - self.card.width()) // 2, (self.height() - self.card.height()) // 2)

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), QtGui.QColor(10, 12, 16, 150))
        p.end()


# =============================================================== log panel
class LogPanel(QtWidgets.QWidget):
    line = QtCore.Signal(int, str)

    COLORS = {logging.DEBUG: "#7d8696", logging.INFO: "#d5d9e2", logging.WARNING: "#f0b35a",
              logging.ERROR: "#ff6b6b", logging.CRITICAL: "#ff4d6d"}

    def __init__(self, report_fn=None, parent=None):
        super().__init__(parent)
        self.report_fn = report_fn
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 6)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Show"))
        self.level = QtWidgets.QComboBox()
        self.level.addItems(["Debug", "Info", "Warnings", "Errors"])
        self.level.setCurrentIndex(1)
        self.level.currentIndexChanged.connect(self.rebuild)
        row.addWidget(self.level)
        self.verbose = QtWidgets.QCheckBox("Verbose logging")
        self.verbose.setToolTip("Write debug details to the log file too (joint positions, scale factors…)")
        self.verbose.toggled.connect(lambda on: logs.setup(verbose=on))
        row.addWidget(self.verbose)
        self.find = QtWidgets.QLineEdit()
        self.find.setPlaceholderText("Filter text…")
        self.find.textChanged.connect(self.rebuild)
        row.addWidget(self.find, 1)
        for text, fn in (("Copy", self.copy), ("Open log folder", self.open_folder),
                         ("Save diagnostics…", self.save_diag), ("Clear view", self.clear)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        self.view = QtWidgets.QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(6000)
        f = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont)
        f.setPointSize(9)
        self.view.setFont(f)
        self.view.setStyleSheet("QPlainTextEdit { background: rgb(16,18,24); }")
        lay.addWidget(self.view, 1)
        self.records = []
        self.line.connect(self._add)
        self.bridge = logs.QtLogBridge(lambda lv, txt: self.line.emit(lv, txt))
        logs.log.addHandler(self.bridge)
        # show what was logged before the window opened
        for ln in logs.read_tail(60_000).splitlines()[-300:]:
            lv = logging.INFO
            for name, val in (("DEBUG", 10), ("WARNING", 30), ("ERROR", 40), ("CRITICAL", 50)):
                if f" {name} " in ln[:40] or f" {name:<7} " in ln[:40]:
                    lv = val
            self.records.append((lv, ln))
        self.rebuild()

    def _min_level(self):
        return [logging.DEBUG, logging.INFO, logging.WARNING, logging.ERROR][self.level.currentIndex()]

    def _show(self, lv, txt):
        if lv < self._min_level():
            return
        q = self.find.text().strip().lower()
        if q and q not in txt.lower():
            return
        col = self.COLORS.get(lv, "#d5d9e2")
        esc = (txt.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
               .replace("\n", "<br>").replace("  ", "&nbsp;&nbsp;"))
        self.view.appendHtml(f'<span style="color:{col}; white-space:pre">{esc}</span>')

    def _add(self, lv, txt):
        self.records.append((lv, txt))
        if len(self.records) > 8000:
            del self.records[:2000]
        self._show(lv, txt)

    def rebuild(self, *_):
        self.view.clear()
        for lv, txt in self.records[-3000:]:
            self._show(lv, txt)

    def clear(self):
        self.records.clear()
        self.view.clear()

    def copy(self):
        QtWidgets.QApplication.clipboard().setText(self.view.toPlainText())

    def open_folder(self):
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(logs.log_dir()))

    def save_diag(self):
        model = self.name_fn() if getattr(self, "name_fn", None) else None
        name = f"{model or 'BodyShapeEditor'}_diagnostics_{time.strftime('%Y-%m-%d_%H%M')}.zip"
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save diagnostics",
                                                        os.path.join(os.path.expanduser("~"), "Desktop", name),
                                                        "Zip (*.zip)")
        if not path:
            return
        try:
            logs.diagnostics_zip(path, self.report_fn() if self.report_fn else None)
            QtWidgets.QMessageBox.information(self, "Diagnostics saved",
                                              f"Saved {path}\n\nIt holds the log files and a short report on "
                                              "your PC and the open model, with no model data.")
        except Exception as e:
            logs.log.error("Could not save diagnostics: %s", e)
            QtWidgets.QMessageBox.critical(self, "Could not save diagnostics", str(e))


# ================================================================== toast
class Toast(QtWidgets.QLabel):
    """A short notice that fades out at the bottom of the window."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAlignment(QtCore.Qt.AlignCenter)
        self.setWordWrap(True)
        self.setStyleSheet("QLabel { background: rgba(30,40,36,240); color: rgb(225,245,235);"
                           " border: 1px solid rgba(60,220,140,150); border-radius: 14px; padding: 10px 22px;"
                           " font-size: 13px; }")
        self.effect = QtWidgets.QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.effect)
        self.anim = QtCore.QPropertyAnimation(self.effect, b"opacity", self)
        self.anim.finished.connect(self._faded)
        self.timer = QtCore.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._fade_out)
        self.hide()

    def show_text(self, text, ms=3500, warn=False):
        col = "240,179,90" if warn else "60,220,140"
        self.setStyleSheet(self.styleSheet().split("border:")[0] +
                           f"border: 1px solid rgba({col},150); border-radius: 14px; padding: 10px 22px;"
                           " font-size: 13px; }")
        self.setText(text)
        self.setMaximumWidth(560)
        self.adjustSize()
        self._place()
        self.anim.stop()
        self.effect.setOpacity(1.0)
        self.show()
        self.raise_()
        self.timer.start(ms)

    def _place(self):
        p = self.parent()
        cw = p.centralWidget() if hasattr(p, "centralWidget") else p
        g = cw.geometry()
        self.move(g.x() + (g.width() - self.width()) // 2, g.y() + g.height() - self.height() - 24)

    def _fade_out(self):
        self.anim.setDuration(600)
        self.anim.setStartValue(1.0)
        self.anim.setEndValue(0.0)
        self.anim.start()

    def _faded(self):
        if self.effect.opacity() <= 0.01:
            self.hide()


# ============================================================ empty state
class EmptyState(QtWidgets.QWidget):
    """What the view shows before a model is open."""
    open_clicked = QtCore.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QtWidgets.QVBoxLayout(self)
        lay.addStretch(1)
        title = QtWidgets.QLabel("Open a model to start")
        f = title.font()
        f.setPointSize(18)
        f.setBold(True)
        title.setFont(f)
        title.setAlignment(QtCore.Qt.AlignCenter)
        lay.addWidget(title)
        sub = QtWidgets.QLabel("FBX, OBJ or GLB: a Tripo model before Mixamo, or a Mixamo-rigged FBX.\n"
                               "You can also drop the file on this window.")
        sub.setAlignment(QtCore.Qt.AlignCenter)
        sub.setStyleSheet("color: rgb(150,158,172);")
        lay.addWidget(sub)
        btn = QtWidgets.QPushButton("Open a model…")
        btn.setCursor(QtCore.Qt.PointingHandCursor)
        btn.setStyleSheet("QPushButton { padding: 10px 28px; border-radius: 16px; font-size: 14px;"
                          " background: rgb(46,160,110); color: white; border: none; }"
                          "QPushButton:hover { background: rgb(60,190,130); }")
        btn.clicked.connect(self.open_clicked)
        lay.addSpacing(14)
        lay.addWidget(btn, 0, QtCore.Qt.AlignHCenter)
        steps = QtWidgets.QLabel("Then: pick a preset (or set widths in the table), check the silhouette, "
                                 "and Export.")
        steps.setAlignment(QtCore.Qt.AlignCenter)
        steps.setStyleSheet("color: rgb(120,128,142);")
        lay.addSpacing(10)
        lay.addWidget(steps)
        lay.addStretch(2)


# ------------------------------------------------------------------ banners
class Banner(QtWidgets.QFrame):
    """One result that stays until it is closed: what finished (or failed),
    when, and the file it wrote."""
    closed = QtCore.Signal(object)

    COLOURS = {"ok": ("#5cd69a", "✓"), "error": ("#f06a6a", "✕"), "warn": ("#f0b35a", "!"), "info": ("#7fb3ff", "i")}

    def __init__(self, kind, title, detail="", actions=(), parent=None):
        super().__init__(parent)
        col, mark = self.COLOURS.get(kind, self.COLOURS["info"])
        self.setObjectName("banner")
        self.setStyleSheet(
            f"#banner {{ background: rgba(30, 36, 48, 245); border: 1px solid {col}; border-left: 5px solid {col};"
            " border-radius: 8px; }"
            " QLabel { background: transparent; }"
            " QPushButton { background: rgba(255,255,255,18); border: 1px solid rgba(255,255,255,40);"
            " border-radius: 5px; padding: 3px 10px; color: #e8ecf4; }"
            " QPushButton:hover { background: rgba(255,255,255,36); }"
            " QToolButton { background: transparent; border: none; color: #9aa4b6; font-size: 15px; }"
            " QToolButton:hover { color: #ffffff; }")
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 8, 8)
        lay.setSpacing(10)
        icon = QtWidgets.QLabel(mark)
        icon.setFixedSize(26, 26)
        icon.setAlignment(QtCore.Qt.AlignCenter)
        icon.setStyleSheet(f"background: {col}; color: #10141c; border-radius: 13px; font-weight: 700;")
        lay.addWidget(icon, 0, QtCore.Qt.AlignTop)
        text = QtWidgets.QVBoxLayout()
        text.setSpacing(2)
        t = QtWidgets.QLabel(title)
        t.setStyleSheet("color: #f2f5fa; font-weight: 600; font-size: 13px;")
        t.setWordWrap(True)
        text.addWidget(t)
        if detail:
            d = QtWidgets.QLabel(detail)
            d.setStyleSheet("color: #b8c0ce; font-size: 12px;")
            d.setWordWrap(True)
            d.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
            text.addWidget(d)
        lay.addLayout(text, 1)
        for label, fn in actions:
            b = QtWidgets.QPushButton(label)
            b.clicked.connect(fn)
            lay.addWidget(b, 0, QtCore.Qt.AlignVCenter)
        x = QtWidgets.QToolButton()
        x.setText("✕")
        x.setToolTip("Dismiss")
        x.clicked.connect(lambda: self.closed.emit(self))
        lay.addWidget(x, 0, QtCore.Qt.AlignTop)


class BannerArea(QtWidgets.QWidget):
    """Results stacked above the views, newest first; each stays until closed."""

    def __init__(self, parent=None, keep=4):
        super().__init__(parent)
        self.keep = keep
        self.lay = QtWidgets.QVBoxLayout(self)
        self.lay.setContentsMargins(8, 6, 8, 0)
        self.lay.setSpacing(6)
        self.items = []
        self.setVisible(False)

    def add(self, kind, title, detail="", actions=()):
        b = Banner(kind, title, detail, actions, self)
        b.closed.connect(self.remove)
        self.lay.insertWidget(0, b)
        self.items.insert(0, b)
        while len(self.items) > self.keep:
            self.remove(self.items[-1])
        self.setVisible(True)
        logs.log.info("Banner: %s%s", title, f" | {detail}" if detail else "")
        return b

    def remove(self, b):
        if b in self.items:
            self.items.remove(b)
            self.lay.removeWidget(b)
            b.deleteLater()
        self.setVisible(bool(self.items))

    def clear(self):
        for b in list(self.items):
            self.remove(b)
