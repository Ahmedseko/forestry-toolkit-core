"""Background work outside Processing."""
from qgis.PyQt.QtCore import QThread


class Worker(QThread):
    """
    Runs func at once in its own thread, then done on the thread that created the worker.

    Never use threading.Thread for work that goes online. QGIS keeps one network manager per thread, and with Qt 6 on
    Windows every plain Python thread that used one blocks the start of the next threads (measured in QGIS 4.4: five
    seconds for each, then for good).
    """
    _alive = set()  # Qt aborts the program when Python deletes the object of a running thread

    def __init__(self, func, done=None):
        super().__init__()
        self._func = func
        Worker._alive.add(self)
        if done:
            self.finished.connect(done)
        self.finished.connect(self._forget)
        self.start()

    def run(self):
        self._func()

    def _forget(self):
        self.wait()  # finished is emitted just before the end
        Worker._alive.discard(self)
