"""Diagnostic logging for Body Shape Editor.

- Rotating log files: %LOCALAPPDATA%\\BodyShapeEditor\\logs\\bodyedit.log (5 x 5 MB)
- Every run starts with a header: version, OS, Python, library versions
- `step("...")` logs how long each piece of work took
- Uncaught errors (any thread), Qt warnings and hard crashes all land in the log
- `diagnostics_zip()` bundles the logs and a system report for bug reports
"""
from __future__ import annotations

import contextlib
import faulthandler
import io
import json
import logging
import logging.handlers
import os
import platform
import sys
import threading
import time
import traceback
import uuid
import zipfile

from . import __version__

APP = "BodyShapeEditor"
log = logging.getLogger("bodyedit")
RUN_ID = uuid.uuid4().hex[:8]
_started = False
_crash_file = None
previous_crash = None  # text of a hard crash in the last run, if any


def log_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    d = os.path.join(base, APP, "logs")
    try:
        os.makedirs(d, exist_ok=True)
        return d
    except OSError:
        d = os.path.join(os.path.expanduser("~"), f".{APP}-logs")
        os.makedirs(d, exist_ok=True)
        return d


def log_file():
    return os.path.join(log_dir(), "bodyedit.log")


class _Fmt(logging.Formatter):
    def format(self, record):
        record.run = RUN_ID
        record.thread_name = threading.current_thread().name
        return super().format(record)


FMT = "%(asctime)s.%(msecs)03d %(levelname)-7s [%(run)s %(thread_name)s] %(name)s: %(message)s"
DATEFMT = "%Y-%m-%d %H:%M:%S"


def setup(verbose=False, console=None):
    """Start logging once per process. Safe to call again (changes level)."""
    global _started, _crash_file
    level = logging.DEBUG if verbose else logging.INFO
    if _started:
        log.setLevel(level)
        return log
    _started = True
    log.setLevel(level)
    log.propagate = False
    fh = logging.handlers.RotatingFileHandler(log_file(), maxBytes=5 * 1024 * 1024, backupCount=5,
                                              encoding="utf-8", delay=False)
    fh.setFormatter(_Fmt(FMT, DATEFMT))
    fh.setLevel(logging.DEBUG)
    log.addHandler(fh)
    if console is None:
        console = sys.stderr is not None and getattr(sys.stderr, "isatty", lambda: False)()
    if console and sys.stderr is not None:
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(_Fmt(FMT, DATEFMT))
        log.addHandler(sh)
    # hard crashes (access violations in native code) go to their own file
    global previous_crash
    try:
        cp = os.path.join(log_dir(), "crash.log")
        if os.path.exists(cp):
            with open(cp, encoding="utf-8", errors="replace") as f:
                last = f.read().split("=== run ")[-1]
            if "Fatal Python error" in last or "fatal exception" in last.lower():
                previous_crash = last[-4000:]
        if os.path.exists(cp) and os.path.getsize(cp) > 2_000_000:
            os.replace(cp, cp + ".old")
        _crash_file = open(cp, "a", encoding="utf-8")
        _crash_file.write(f"\n=== run {RUN_ID} started {time.strftime(DATEFMT)} ===\n")
        _crash_file.flush()
        faulthandler.enable(_crash_file, all_threads=True)
    except Exception:
        pass
    sys.excepthook = _excepthook
    threading.excepthook = lambda a: _excepthook(a.exc_type, a.exc_value, a.exc_traceback, a.thread)
    log.info("=" * 70)
    if previous_crash:
        log.warning("The last run ended in a crash:\n%s", previous_crash)
    log.info("Body Shape Editor %s, run %s", __version__, RUN_ID)
    for k, v in system_info().items():
        log.info("  %-14s %s", k, v)
    return log


def _excepthook(et, ev, tb, thread=None):
    where = f" in thread {thread.name}" if thread is not None else ""
    log.critical("Uncaught error%s:\n%s", where, "".join(traceback.format_exception(et, ev, tb)))
    for h in log.handlers:
        h.flush()


def install_qt_handler():
    """Send Qt's own warnings into the log."""
    try:
        from PySide6 import QtCore
    except Exception:
        return
    levels = {QtCore.QtMsgType.QtDebugMsg: logging.DEBUG, QtCore.QtMsgType.QtInfoMsg: logging.INFO,
              QtCore.QtMsgType.QtWarningMsg: logging.WARNING, QtCore.QtMsgType.QtCriticalMsg: logging.ERROR,
              QtCore.QtMsgType.QtFatalMsg: logging.CRITICAL}
    qlog = logging.getLogger("bodyedit.qt")

    def handler(mode, ctx, msg):
        qlog.log(levels.get(mode, logging.INFO), "%s", msg)
    QtCore.qInstallMessageHandler(handler)


def system_info():
    info = {
        "os": f"{platform.system()} {platform.release()} ({platform.version()})",
        "machine": platform.machine(),
        "python": sys.version.split()[0],
        "frozen": str(getattr(sys, "frozen", False)),
        "executable": sys.executable,
        "cwd": os.getcwd(),
        "cpus": str(os.cpu_count()),
        "log file": log_file(),
    }
    for mod in ("numpy", "PySide6", "pyqtgraph", "OpenGL"):
        try:
            m = __import__(mod)
            info[mod] = getattr(m, "__version__", "?")
        except Exception as e:
            info[mod] = f"missing ({e.__class__.__name__})"
    try:
        import ctypes
        if sys.platform == "win32":
            class MEM(ctypes.Structure):
                _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("avail", ctypes.c_ulonglong), ("a", ctypes.c_ulonglong), ("b", ctypes.c_ulonglong),
                            ("c", ctypes.c_ulonglong), ("d", ctypes.c_ulonglong), ("e", ctypes.c_ulonglong)]
            m = MEM()
            m.len = ctypes.sizeof(MEM)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            info["memory"] = f"{m.total / 2**30:.1f} GB total, {m.avail / 2**30:.1f} GB free"
        elif hasattr(os, "sysconf"):
            tot = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
            info["memory"] = f"{tot / 2**30:.1f} GB total"
    except Exception:
        pass
    return info


@contextlib.contextmanager
def step(name, **fields):
    """Log the start, end and duration of a piece of work."""
    t0 = time.perf_counter()
    extra = (" " + " ".join(f"{k}={v}" for k, v in fields.items())) if fields else ""
    log.info("> %s%s", name, extra)
    try:
        yield
    except BaseException as e:
        if e.__class__.__name__ == "UserError":
            log.warning("x %s stopped after %.2f s: %s", name, time.perf_counter() - t0, e)
        elif e.__class__.__name__ == "Cancelled":
            log.warning("x %s cancelled after %.2f s", name, time.perf_counter() - t0)
        else:
            log.error("x %s failed after %.2f s: %s\n%s", name, time.perf_counter() - t0, e,
                      traceback.format_exc())
        raise
    log.info("< %s done in %.2f s", name, time.perf_counter() - t0)


def read_tail(max_bytes=400_000):
    try:
        with open(log_file(), "rb") as f:
            f.seek(0, 2)
            n = f.tell()
            f.seek(max(0, n - max_bytes))
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def diagnostics_zip(path, session_report=None):
    """Zip the logs, crash log and a JSON system report."""
    for h in log.handlers:
        h.flush()
    d = log_dir()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(os.listdir(d)):
            fp = os.path.join(d, name)
            if os.path.isfile(fp) and (name.startswith("bodyedit.log") or name == "crash.log"):
                z.write(fp, name)
        rep = {"version": __version__, "run": RUN_ID, "time": time.strftime(DATEFMT), "system": system_info()}
        if session_report:
            rep["session"] = session_report
        z.writestr("report.json", json.dumps(rep, indent=1, default=str))
    log.info("Diagnostics saved to %s", path)
    return path


class QtLogBridge(logging.Handler):
    """Forwards formatted records to a callback (the log panel)."""

    def __init__(self, emit_fn):
        super().__init__(logging.DEBUG)
        self.emit_fn = emit_fn
        self.setFormatter(_Fmt(FMT, DATEFMT))

    def emit(self, record):
        try:
            self.emit_fn(record.levelno, self.format(record))
        except Exception:
            pass


def text_of(exc):
    buf = io.StringIO()
    traceback.print_exception(type(exc), exc, exc.__traceback__, file=buf)
    return buf.getvalue()
