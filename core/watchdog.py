"""
DS2-SaveEditor - Watchdog de sesión del navegador.
Licencia: GPL-3.0-or-later
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from typing import Callable, Dict, Iterator, Optional


class BrowserWatchdog:
    def __init__(
        self,
        on_shutdown: Callable[[], None],
        startup_grace: float = 60.0,
        close_grace: float = 3.0,
        visible_timeout: float = 45.0,
        hidden_timeout: float = 1800.0,  # 0 = no expirar pestañas en segundo plano
        check_interval: float = 1.0,
    ) -> None:
        self._on_shutdown = on_shutdown
        self.startup_grace = startup_grace
        self.close_grace = close_grace
        self.visible_timeout = visible_timeout
        self.hidden_timeout = hidden_timeout
        self.check_interval = check_interval

        self._lock = threading.Lock()
        self._tabs: Dict[str, Dict[str, object]] = {}
        self._closed_tabs: set[str] = set()
        self._ever_connected = False
        self._empty_since: Optional[float] = None
        self._started_at = time.monotonic()
        self._busy_count = 0
        self._triggered = False
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._started_at = time.monotonic()
        self._thread = threading.Thread(
            target=self._loop, name="ds2-watchdog", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    def heartbeat(self, tab_id: str, visible: bool = True) -> None:
        if not tab_id:
            return
        now = time.monotonic()
        with self._lock:
            if tab_id in self._closed_tabs:
                return
            self._ever_connected = True
            self._empty_since = None
            self._tabs[tab_id] = {"last_seen": now, "visible": bool(visible)}


    def bye(self, tab_id: str) -> None:
        if not tab_id:
            return
        now = time.monotonic()
        with self._lock:
          self._closed_tabs.add(tab_id)
          self._tabs.pop(tab_id, None)
          if self._ever_connected and not self._tabs and self._empty_since is None:
              self._empty_since = now


    @contextmanager
    def busy(self) -> Iterator[None]:
        """Evita apagar el servidor durante exportaciones o transferencias con PS5."""
        with self._lock:
            self._busy_count += 1
        try:
            yield
        finally:
            with self._lock:
                self._busy_count = max(0, self._busy_count - 1)
                if (
                    self._ever_connected
                    and not self._tabs
                    and self._empty_since is None
                ):
                    self._empty_since = time.monotonic()

    def _should_shutdown(self, now: float) -> Optional[str]:
        with self._lock:
            if self._triggered or self._busy_count > 0:
                return None

            stale = []
            for tid, info in self._tabs.items():
                last_seen = float(info["last_seen"])  # type: ignore[arg-type]
                visible = bool(info["visible"])
                timeout = self.visible_timeout if visible else self.hidden_timeout
                if timeout > 0 and (now - last_seen) > timeout:
                    stale.append(tid)
            for tid in stale:
                self._tabs.pop(tid, None)

            if self._ever_connected and not self._tabs and self._empty_since is None:
                self._empty_since = now

            if not self._ever_connected:
                if (now - self._started_at) > self.startup_grace:
                    self._triggered = True
                    return "sin conexión inicial del navegador"
                return None

            if not self._tabs and self._empty_since is not None:
                if (now - self._empty_since) >= self.close_grace:
                    self._triggered = True
                    return "todas las pestañas se cerraron"

            return None

    def _loop(self) -> None:
        while not self._stop_event.wait(self.check_interval):
            reason = self._should_shutdown(time.monotonic())
            if reason:
                print(f"[Watchdog] Cerrando servidor ({reason})...", flush=True)
                self._on_shutdown()
                return
