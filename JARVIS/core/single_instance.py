"""Single-instance lock and local IPC activation channel."""
from __future__ import annotations

import socket
import sys
import threading
from pathlib import Path
from typing import Callable


class SingleInstanceGuard:
    """Prevents multiple JARVIS processes from running simultaneously for the active user."""

    def __init__(self, app_id: str = "JARVIS_DESKTOP_INSTANCE", ipc_port: int = 47632) -> None:
        self.app_id = app_id
        self.ipc_port = ipc_port
        self._mutex_handle: int | None = None
        self._lock_file_handle = None
        self._lock_file_path: Path | None = None
        self._server_socket: socket.socket | None = None
        self._stop_event = threading.Event()
        self._listener_thread: threading.Thread | None = None

    def acquire(self, lock_dir: Path | None = None) -> bool:
        if sys.platform == "win32":
            return self._acquire_windows_mutex()
        return self._acquire_posix_lock(lock_dir)

    def _acquire_windows_mutex(self) -> bool:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        ERROR_ALREADY_EXISTS = 183
        handle = kernel32.CreateMutexW(None, False, f"Local\\{self.app_id}")
        if not handle:
            return True
        if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return False
        self._mutex_handle = handle
        return True

    def _acquire_posix_lock(self, lock_dir: Path | None) -> bool:
        import fcntl

        target_dir = lock_dir or Path("/tmp")
        target_dir.mkdir(parents=True, exist_ok=True)
        self._lock_file_path = target_dir / f"{self.app_id}.lock"
        fh = open(self._lock_file_path, "w", encoding="utf-8")
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._lock_file_handle = fh
            return True
        except OSError:
            fh.close()
            return False

    def start_activation_listener(self, on_activate: Callable[[], None]) -> None:
        if self._listener_thread is not None:
            return
        try:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind(("127.0.0.1", self.ipc_port))
            srv.listen(4)
            srv.settimeout(0.5)
            self._server_socket = srv
        except OSError:
            return

        def _serve() -> None:
            while not self._stop_event.is_set():
                try:
                    conn, _ = srv.accept()
                    with conn:
                        data = conn.recv(64)
                        if data.strip() == b"ACTIVATE":
                            on_activate()
                except socket.timeout:
                    continue
                except OSError:
                    break

        self._listener_thread = threading.Thread(
            target=_serve, name="jarvis-ipc-listener", daemon=True
        )
        self._listener_thread.start()

    def signal_existing_instance(self) -> bool:
        try:
            with socket.create_connection(("127.0.0.1", self.ipc_port), timeout=1.0) as sock:
                sock.sendall(b"ACTIVATE")
            return True
        except OSError:
            return False

    def release(self) -> None:
        self._stop_event.set()
        if self._server_socket is not None:
            try:
                self._server_socket.close()
            except OSError:
                pass
            self._server_socket = None

        if sys.platform == "win32" and self._mutex_handle is not None:
            import ctypes

            ctypes.windll.kernel32.CloseHandle(self._mutex_handle)
            self._mutex_handle = None

        if self._lock_file_handle is not None:
            try:
                import fcntl

                fcntl.flock(self._lock_file_handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            self._lock_file_handle.close()
            self._lock_file_handle = None
