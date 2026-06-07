import sys
import threading
from io import StringIO


class LogCapture:
    """Redirect stdout/stderr to a callback while preserving original streams."""

    def __init__(self, callback):
        self._callback = callback
        self._orig_stdout = sys.stdout
        self._orig_stderr = sys.stderr
        self._buffer = StringIO()
        self._active = False

    def start(self):
        self._active = True
        sys.stdout = self
        sys.stderr = self

    def stop(self):
        self._active = False
        sys.stdout = self._orig_stdout
        sys.stderr = self._orig_stderr

    def write(self, text):
        if text:
            self._buffer.write(text)
            self._callback(text)

    def flush(self):
        self._orig_stdout.flush()

    def getvalue(self):
        return self._buffer.getvalue()

    def clear(self):
        self._buffer = StringIO()
