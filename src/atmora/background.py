"""Runs slow file work (extracting, copying, hashing archives) on a thread so
the UI stays responsive."""

import threading

from PySide6.QtCore import QObject, Signal


class Background(QObject):
    _done = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        # Queued to this object's (the main) thread, since it is emitted
        # from the worker thread.
        self._done.connect(lambda callback: callback())

    def run(self, work, done) -> None:
        """Calls work() on a thread, then done(result, error) on the main
        thread, where error is "" or the message of an OSError work raised."""

        def thread() -> None:
            try:
                result, error = work(), ""
            except OSError as exception:
                result, error = None, exception.strerror or str(exception)
            self._done.emit(lambda: done(result, error))

        threading.Thread(target=thread, daemon=True).start()
