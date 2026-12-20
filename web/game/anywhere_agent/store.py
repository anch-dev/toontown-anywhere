"""Tiny persistent settings/knowledge store. In the game it is the browser's localStorage (survives restarts of the app); in tests a dict."""
import json


class Store:
    PREFIX = "ttbot."

    def __init__(self, backend=None):
        self._mem = backend if backend is not None else None
        self._js = None
        if backend is None:
            try:
                import platform
                self._js = platform.window.localStorage
            except Exception:
                self._js = None
                self._mem = {}

    def load(self, key, default=None):
        try:
            raw = self._js.getItem(self.PREFIX + key) if self._js is not None else self._mem.get(self.PREFIX + key)
            return json.loads(str(raw)) if raw not in (None, "null", "None", "") else default
        except Exception:
            return default

    def save(self, key, value):
        try:
            raw = json.dumps(value, separators=(",", ":"))
            if self._js is not None:
                self._js.setItem(self.PREFIX + key, raw)
            else:
                self._mem[self.PREFIX + key] = raw
            return True
        except Exception:
            return False
