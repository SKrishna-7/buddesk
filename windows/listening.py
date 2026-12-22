"""Common state for hardware listening controls. Only confirmed values reach the UI."""
import queue
import threading

MODES = {
    "anc": "Noise cancellation",
    "transparency": "Transparency",
    "off": "Off",
    "adaptive": "Adaptive",
}
BASIC_MODES = ("anc", "transparency", "off")


class ListeningSession(threading.Thread):
    def __init__(self, address, notify):
        super().__init__(daemon=True)
        self.address = address
        self.notify = notify
        self.commands = queue.Queue()
        self.stopped = threading.Event()
        self.state = dict(
            completed=0,
            failed=False,
            mode=None,
            modes=(),
            game=None,
            dual=None,
            hosts=None,
            records=None,
            can_forget=False,
            parts={},
            ready=False,
            note="Reading headphone controls…",
        )

    def update(self, **fields):
        self.state.update(fields)
        if not self.stopped.is_set():
            self.notify(self, self.state.copy())

    def complete(self, note=""):
        self.update(completed=self.state["completed"] + 1, note=note)

    def unavailable(self, note):
        self.update(
            ready=False,
            failed=True,
            parts={},
            modes=(),
            mode=None,
            game=None,
            dual=None,
            hosts=None,
            records=None,
            note=note,
        )
