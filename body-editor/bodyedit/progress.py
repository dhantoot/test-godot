"""Progress reporting and safe cancelling for long work."""
from __future__ import annotations

import threading
import time


class Cancelled(BaseException):
    """Raised at a progress checkpoint after Cancel. A BaseException, so code that
    guards against ordinary errors with `except Exception` can't swallow it."""


class Progress:
    """Call with (fraction 0..1, step text). Raises Cancelled when asked to stop.

    `sub(a, b)` gives a child that maps its own 0..1 into a..b of this one."""

    def __init__(self, callback=None, cancelled=None, lo=0.0, hi=1.0, parent=None, prefix=None):
        self.prefix = prefix
        self.callback = callback
        self.cancelled = cancelled
        self.lo, self.hi = lo, hi
        self.parent = parent
        self.text = ""
        self.cancellable = True

    def __call__(self, frac=None, text=None):
        root = self.root()
        if root.cancelled is not None and root.cancelled() and root.cancellable:
            raise Cancelled()
        if text:
            node = self
            while node is not None:
                if node.prefix and not text.startswith(node.prefix):
                    text = f"{node.prefix} · {text}"
                node = node.parent
            root.text = text
        if frac is None:
            g = None
        else:
            g = self.lo + (self.hi - self.lo) * min(max(float(frac), 0.0), 1.0)
            p = self.parent
            while p is not None:
                g = p.lo + (p.hi - p.lo) * g
                p = p.parent
        if root.callback is not None:
            root.callback(g, root.text)

    def root(self):
        r = self
        while r.parent is not None:
            r = r.parent
        return r

    def sub(self, a, b, prefix=None):
        return Progress(lo=a, hi=b, parent=self, prefix=prefix)

    def no_cancel(self):
        """From here on the work must finish (e.g. while a file is written)."""
        self.root().cancellable = False


NULL = Progress()

_local = threading.local()


def set_current(p):
    """The job's progress for this thread, so deep code can check for Cancel."""
    _local.p = p


def checkpoint():
    """Stop here if Cancel was pressed. Cheap: call it inside long loops and between
    heavy steps, even in code that gets no progress object."""
    p = getattr(_local, "p", None)
    if p is None:
        return
    root = p.root()
    if root.cancellable and root.cancelled is not None and root.cancelled():
        raise Cancelled()


def ensure(p):
    return p if p is not None else Progress()


class Ticker:
    """Calls progress at most every `dt` seconds inside tight loops."""

    def __init__(self, progress, total, text=None, dt=0.05):
        self.p, self.total, self.text, self.dt = progress, max(total, 1), text, dt
        self.last = 0.0

    def __call__(self, i):
        now = time.perf_counter()
        if now - self.last >= self.dt:
            self.last = now
            self.p(i / self.total, self.text)
