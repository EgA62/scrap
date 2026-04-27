"""Addons auxiliares para sesión REPL (último flujo interceptado)."""

from __future__ import annotations

import threading

from mitmproxy import http


class InterceptFocus:
    """Referencia al último flujo HTTP marcado como interceptado (para forward/drop)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._flow: http.HTTPFlow | None = None

    def set(self, flow: http.HTTPFlow) -> None:
        with self._lock:
            self._flow = flow

    def get(self) -> http.HTTPFlow | None:
        with self._lock:
            return self._flow

    def clear(self) -> None:
        with self._lock:
            self._flow = None


class InterceptFocusAddon:
    """Registra el flujo actual cuando mitmproxy lo deja en estado interceptado."""

    def __init__(self, focus: InterceptFocus) -> None:
        self._focus = focus

    def request(self, flow: http.HTTPFlow) -> None:
        if flow.intercepted:
            self._focus.set(flow)

    def response(self, flow: http.HTTPFlow) -> None:
        if flow.intercepted:
            self._focus.set(flow)
