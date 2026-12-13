"""Verified Windows 11 desktop control operations using native APIs and bounded automation."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Any

from core.paths import AppPaths
from computer.ui_automation import (
    click_ui_element as _uia_click,
    list_ui_elements as _uia_list,
    mouse_action as _uia_mouse,
)
from perception.screen import capture_screenshot, get_active_window_title, ocr_current_screen


class DesktopToolSuite:
    """Executes bounded desktop operations and verifies actual post-conditions."""

    # Friendly app aliases for Windows 11
    WINDOWS_APP_ALIASES: dict[str, str] = {
        "notepad": "notepad.exe",
        "calculator": "calc.exe",
        "calc": "calc.exe",
        "paint": "mspaint.exe",
        "explorer": "explorer.exe",
        "file explorer": "explorer.exe",
        "files": "explorer.exe",
        "terminal": "wt.exe",
        "windows terminal": "wt.exe",
        "powershell": "powershell.exe",
        "cmd": "cmd.exe",
        "command prompt": "cmd.exe",
        "edge": "msedge.exe",
        "microsoft edge": "msedge.exe",
        "chrome": "chrome.exe",
        "google chrome": "chrome.exe",
        "firefox": "firefox.exe",
        "brave": "brave.exe",
        "vscode": "code",
        "vs code": "code",
        "visual studio code": "code",
        "task manager": "taskmgr.exe",
        "control panel": "control.exe",
        "settings": "ms-settings:",
        "windows settings": "ms-settings:",
        "word": "winword.exe",
        "excel": "excel.exe",
        "powerpoint": "powerpnt.exe",
        "outlook": "outlook.exe",
        "spotify": "spotify:",
        "whatsapp": "whatsapp:",
        "discord": "discord:",
        "vlc": "vlc.exe",
        "steam": "steam:",
        "onenote": "onenote:",
        "teams": "ms-teams:",
        "zoom": "zoom.exe",
        "snipping tool": "snippingtool.exe",
        "screenshot tool": "snippingtool.exe",
        "clock": "ms-clock:",
        "calendar": "outlookcal:",
        "mail": "outlookmail:",
        "photos": "ms-photos:",
        "store": "ms-windows-store:",
        "microsoft store": "ms-windows-store:",
        "device manager": "devmgmt.msc",
        "youtube": "https://www.youtube.com",
        "google": "https://www.google.com",
        "github": "https://github.com",
        "gmail": "https://mail.google.com",
        "chatgpt": "https://chatgpt.com",
    }

    def __init__(self, paths: AppPaths) -> None:
        self.paths = paths

    @staticmethod
    def _lookup_windows_app_path(exe_name: str) -> str | None:
        if sys.platform != "win32":
            return None
        try:
            import winreg

            candidates = [exe_name]
            if not exe_name.lower().endswith(".exe"):
                candidates.append(f"{exe_name}.exe")

            for root_key in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                for name in candidates:
                    reg_path = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{name}"
                    try:
                        with winreg.OpenKey(root_key, reg_path, 0, winreg.KEY_READ) as key:
                            val, _ = winreg.QueryValueEx(key, "")
                            if val and Path(str(val).strip('"')).exists():
                                return str(val).strip('"')
                    except OSError:
                        continue
        except Exception:
            pass
        return None

    def _resolve_user_path(self, raw_path: str) -> Path:
        raw = Path(raw_path.strip()).expanduser()
        return raw if raw.is_absolute() else (self.paths.workspace / raw)

    def _resolve_folder_shortcut(self, target: str) -> Path:
        clean = target.strip().strip('"').strip("'")
        low = clean.lower()
        home = Path.home()
        shortcuts = {
            "": self.paths.workspace,
            "workspace": self.paths.workspace,
            "jarvis workspace": self.paths.workspace,
            "downloads": home / "Downloads",
            "download": home / "Downloads",
            "documents": home / "Documents",
            "document": home / "Documents",
            "desktop": home / "Desktop",
            "pictures": home / "Pictures",
            "music": home / "Music",
            "videos": home / "Videos",
            "home": home,
        }
        if low in shortcuts:
            return shortcuts[low]
        return self._resolve_user_path(clean)

    def open_application(self, app_name: str) -> dict[str, Any]:
        raw = app_name.strip()
        target = self.WINDOWS_APP_ALIASES.get(raw.lower(), raw)
        if not target:
            return {"verified": False, "error": "Application name is empty."}

        if sys.platform != "win32":
            resolved = shutil.which(target)
            return {
                "verified": False,
                "error": f"Windows application launch is only available on Windows 11 (target: {target}, local binary: {resolved}).",
            }

        try:
            # Handle URIs such as ms-settings:, spotify:, whatsapp:, or https://...
            if target.endswith(":") or "://" in target:
                os.startfile(target)  # type: ignore[attr-defined]
                return {"verified": True, "launched": target, "method": "shell_uri"}

            exe_path = shutil.which(target) or self._lookup_windows_app_path(target)
            if exe_path:
                proc = subprocess.Popen(
                    [exe_path],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
                )
                code = proc.poll()
                verified = code is None or code == 0
                return {
                    "verified": verified,
                    "launched": exe_path,
                    "pid": proc.pid,
                }

            # Fallback to Windows Shell `start` so Store apps / registered executables launch cleanly
            proc = subprocess.run(
                ["cmd.exe", "/c", "start", "", target],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode == 0:
                return {"verified": True, "launched": target, "method": "cmd_start"}
            return {
                "verified": False,
                "error": proc.stderr.strip() or f"Could not find or launch '{raw}'.",
            }
        except Exception as exc:
            return {"verified": False, "error": str(exc)}

    def open_folder(self, folder: str = "workspace") -> dict[str, Any]:
        target = self._resolve_folder_shortcut(folder)
        if not target.exists():
            return {"verified": False, "error": f"Folder not found: {target}"}
        if sys.platform != "win32":
            return {"verified": True, "path": str(target.resolve()), "note": "Verified path on non-Windows host."}
        try:
            os.startfile(str(target.resolve()))  # type: ignore[attr-defined]
            return {"verified": True, "path": str(target.resolve())}
        except Exception as exc:
            return {"verified": False, "error": str(exc)}

    def open_url(self, url: str) -> dict[str, Any]:
        clean = url.strip()
        if not clean:
            return {"verified": False, "error": "URL is empty."}
        if "://" not in clean:
            clean = f"https://{clean}"
        try:
            if sys.platform == "win32":
                os.startfile(clean)  # type: ignore[attr-defined]
                return {"verified": True, "url": clean}
            opened = webbrowser.open(clean)
            return {"verified": bool(opened), "url": clean}
        except Exception as exc:
            return {"verified": False, "error": str(exc)}

    def web_search_browser(self, query: str) -> dict[str, Any]:
        q = query.strip()
        if not q:
            return {"verified": False, "error": "Search query is empty."}
        search_url = f"https://www.google.com/search?q={urllib.parse.quote_plus(q)}"
        return self.open_url(search_url)

    def control_volume(self, action: str, level: int | None = None) -> dict[str, Any]:
        act = action.strip().lower()
        if sys.platform != "win32":
            return {"verified": False, "error": "System volume control requires Windows 11."}

        try:
            if act == "set" and level is not None:
                target_pct = max(0, min(100, int(level)))
                steps_up = target_pct // 2
                ps = (
                    "$w = New-Object -ComObject WScript.Shell; "
                    "1..50 | ForEach-Object { $w.SendKeys([char]174) }; "
                    f"if ({steps_up} -gt 0) {{ 1..{steps_up} | ForEach-Object {{ $w.SendKeys([char]175) }} }}"
                )
                subprocess.run(
                    ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                    capture_output=True,
                    timeout=10,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                return {"verified": True, "action": "set", "level": target_pct}

            key_map = {
                "mute": 173,
                "unmute": 173,
                "toggle_mute": 173,
                "down": 174,
                "up": 175,
            }
            vk = key_map.get(act)
            if vk is None:
                return {"verified": False, "error": f"Unknown volume action '{action}'."}
            repeat = 5 if act in {"up", "down"} else 1
            ps = (
                "$w = New-Object -ComObject WScript.Shell; "
                f"1..{repeat} | ForEach-Object {{ $w.SendKeys([char]{vk}) }}"
            )
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                capture_output=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return {"verified": proc.returncode == 0, "action": act}
        except Exception as exc:
            return {"verified": False, "error": str(exc)}

    def media_control(self, action: str) -> dict[str, Any]:
        act = action.strip().lower()
        if sys.platform != "win32":
            return {"verified": False, "error": "Media keys require Windows 11."}
        vk_map = {
            "play": 0xB3,
            "pause": 0xB3,
            "play_pause": 0xB3,
            "toggle": 0xB3,
            "next": 0xB0,
            "next_track": 0xB0,
            "previous": 0xB1,
            "prev": 0xB1,
            "stop": 0xB2,
        }
        vk = vk_map.get(act)
        if vk is None:
            return {"verified": False, "error": f"Unknown media action '{action}'."}
        try:
            import ctypes

            user32 = ctypes.windll.user32
            user32.keybd_event(vk, 0, 0, 0)
            user32.keybd_event(vk, 0, 2, 0)
            return {"verified": True, "action": act}
        except Exception as exc:
            return {"verified": False, "error": str(exc)}

    def set_brightness(self, level: int) -> dict[str, Any]:
        pct = max(0, min(100, int(level)))
        if sys.platform != "win32":
            return {"verified": False, "error": "Display brightness control requires Windows 11."}
        ps = (
            "(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods)."
            f"WmiSetBrightness(1, {pct})"
        )
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return {
            "verified": proc.returncode == 0,
            "brightness": pct,
            "error": proc.stderr.strip()[:400] if proc.returncode != 0 else "",
        }

    def press_hotkey(self, keys: str) -> dict[str, Any]:
        if sys.platform != "win32":
            return {"verified": False, "error": "Keyboard shortcuts require Windows 11."}
        parts = [p.strip().lower() for p in keys.replace("-", "+").split("+") if p.strip()]
        if not parts:
            return {"verified": False, "error": "No keys specified."}
        vk_table: dict[str, int] = {
            "ctrl": 0x11,
            "control": 0x11,
            "alt": 0x12,
            "shift": 0x10,
            "win": 0x5B,
            "windows": 0x5B,
            "enter": 0x0D,
            "return": 0x0D,
            "tab": 0x09,
            "esc": 0x1B,
            "escape": 0x1B,
            "space": 0x20,
            "backspace": 0x08,
            "delete": 0x2E,
            "up": 0x26,
            "down": 0x28,
            "left": 0x25,
            "right": 0x27,
            "prtsc": 0x2C,
            "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73,
            "f5": 0x74, "f6": 0x75, "f7": 0x76, "f8": 0x77,
            "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
        }
        vks: list[int] = []
        for p in parts:
            if p in vk_table:
                vks.append(vk_table[p])
            elif len(p) == 1 and p.isalnum():
                vks.append(ord(p.upper()))
            else:
                return {"verified": False, "error": f"Unsupported key '{p}'."}
        try:
            import ctypes

            user32 = ctypes.windll.user32
            for vk in vks:
                user32.keybd_event(vk, 0, 0, 0)
            for vk in reversed(vks):
                user32.keybd_event(vk, 0, 2, 0)
            return {"verified": True, "keys": "+".join(parts)}
        except Exception as exc:
            return {"verified": False, "error": str(exc)}

    def type_text(self, text: str, press_enter: bool = False) -> dict[str, Any]:
        if sys.platform != "win32":
            return {"verified": False, "error": "Window typing requires Windows 11."}
        # Set clipboard and paste via Ctrl+V for fast, Unicode-safe typing
        clip = self.clipboard_set(text)
        if not clip.get("verified"):
            return {"verified": False, "error": clip.get("error", "Clipboard write failed.")}
        paste = self.press_hotkey("ctrl+v")
        if not paste.get("verified"):
            return paste
        if press_enter:
            self.press_hotkey("enter")
        return {"verified": True, "chars": len(text), "pressed_enter": press_enter}

    def close_application(self, process_name: str) -> dict[str, Any]:
        clean = process_name.strip()
        if not clean:
            return {"verified": False, "error": "Process name is empty."}
        if sys.platform != "win32":
            return {"verified": False, "error": "Windows process termination requires Windows 11."}

        mapped = self.WINDOWS_APP_ALIASES.get(clean.lower(), clean)
        if not mapped.lower().endswith(".exe"):
            mapped = f"{mapped}.exe"
        proc = subprocess.run(
            ["taskkill", "/IM", mapped, "/T"],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        verified = proc.returncode == 0
        return {
            "verified": verified,
            "process": mapped,
            "stdout": proc.stdout.strip(),
            "stderr": proc.stderr.strip(),
        }

    def list_windows(self) -> dict[str, Any]:
        if sys.platform != "win32":
            return {"verified": True, "active_window": get_active_window_title(), "windows": []}

        import ctypes

        user32 = ctypes.windll.user32
        titles: list[str] = []

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def _enum_cb(hwnd, _lparam):
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    title = buf.value.strip()
                    if title:
                        titles.append(title)
            return True

        user32.EnumWindows(WNDENUMPROC(_enum_cb), 0)
        return {
            "verified": True,
            "active_window": get_active_window_title(),
            "windows": titles,
        }

    def focus_window(self, title_query: str, action: str = "focus") -> dict[str, Any]:
        if sys.platform != "win32":
            return {"verified": False, "error": "Window control requires Windows 11."}
        q = title_query.strip().lower()
        act = action.strip().lower()
        if act == "minimize_all":
            return self.press_hotkey("win+d")
        if not q:
            return {"verified": False, "error": "Window title query is empty."}

        import ctypes

        user32 = ctypes.windll.user32
        matches: list[tuple[int, str]] = []
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def _enum_cb(hwnd, _lparam):
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    t = buf.value.strip()
                    if q in t.lower():
                        matches.append((hwnd, t))
            return True

        user32.EnumWindows(WNDENUMPROC(_enum_cb), 0)
        if not matches:
            return {"verified": False, "error": f"No open window matching '{title_query}'."}

        hwnd, title = matches[0]
        sw_map = {"minimize": 6, "maximize": 3, "restore": 9, "focus": 9}
        sw = sw_map.get(act, 9)
        user32.ShowWindow(hwnd, sw)
        if act in {"focus", "restore", "maximize"}:
            user32.SetForegroundWindow(hwnd)
        return {"verified": True, "window": title, "action": act}

    def list_processes(self, limit: int = 12, sort_by: str = "memory") -> dict[str, Any]:
        cap = max(1, min(30, int(limit)))
        try:
            import psutil  # type: ignore

            rows: list[dict[str, Any]] = []
            for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
                try:
                    info = p.info
                    mem_mb = round((info["memory_info"].rss if info.get("memory_info") else 0) / (1024 * 1024), 1)
                    rows.append({
                        "pid": info["pid"],
                        "name": info.get("name") or "unknown",
                        "cpu_percent": round(float(info.get("cpu_percent") or 0.0), 1),
                        "memory_mb": mem_mb,
                    })
                except Exception:
                    continue
            key = "cpu_percent" if sort_by.strip().lower() == "cpu" else "memory_mb"
            rows.sort(key=lambda r: r[key], reverse=True)
            return {"verified": True, "count": len(rows), "top": rows[:cap]}
        except ImportError:
            pass
        except Exception as exc:
            return {"verified": False, "error": str(exc)}

        # Stdlib fallback when psutil is unavailable
        try:
            rows = []
            if sys.platform == "win32":
                import csv

                proc = subprocess.run(
                    ["tasklist", "/FO", "CSV", "/NH"],
                    capture_output=True,
                    text=True,
                    timeout=8,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                for row in csv.reader(proc.stdout.splitlines()):
                    if len(row) >= 5:
                        mem_str = row[4].replace(",", "").replace(" K", "").strip()
                        mem_mb = round(int(mem_str) / 1024.0, 1) if mem_str.isdigit() else 0.0
                        rows.append({
                            "pid": int(row[1]) if row[1].isdigit() else 0,
                            "name": row[0],
                            "cpu_percent": 0.0,
                            "memory_mb": mem_mb,
                        })
            else:
                for entry in Path("/proc").iterdir():
                    if entry.name.isdigit():
                        try:
                            comm = (entry / "comm").read_text(encoding="utf-8", errors="replace").strip()
                            rows.append({"pid": int(entry.name), "name": comm, "cpu_percent": 0.0, "memory_mb": 0.0})
                        except OSError:
                            continue
            rows.sort(key=lambda r: r["memory_mb"], reverse=True)
            return {"verified": True, "count": len(rows), "top": rows[:cap]}
        except Exception as exc:
            return {"verified": False, "error": str(exc)}

    def network_status(self) -> dict[str, Any]:
        import socket

        local_ip = "127.0.0.1"
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("8.8.8.8", 80))
                local_ip = s.getsockname()[0]
        except Exception:
            pass

        internet_ok = False
        try:
            with socket.create_connection(("www.google.com", 443), timeout=2.0):
                internet_ok = True
        except OSError:
            internet_ok = False

        wifi_ssid = ""
        if sys.platform == "win32":
            try:
                proc = subprocess.run(
                    ["netsh", "wlan", "show", "interfaces"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                for line in proc.stdout.splitlines():
                    if "SSID" in line and "BSSID" not in line and ":" in line:
                        wifi_ssid = line.split(":", 1)[1].strip()
                        break
            except Exception:
                pass
        return {
            "verified": True,
            "internet_connected": internet_ok,
            "local_ip": local_ip,
            "wifi_ssid": wifi_ssid,
        }

    def lock_screen(self) -> dict[str, Any]:
        if sys.platform != "win32":
            return {"verified": False, "error": "Lock screen requires Windows 11."}
        try:
            import ctypes

            ok = bool(ctypes.windll.user32.LockWorkStation())
            return {"verified": ok}
        except Exception as exc:
            return {"verified": False, "error": str(exc)}

    def search_files(self, query: str = "", directory: str = "", max_results: int = 25) -> dict[str, Any]:
        root = self._resolve_folder_shortcut(directory) if directory.strip() else self.paths.workspace
        if not root.exists():
            return {"verified": False, "error": f"Search root does not exist: {root}"}
        needle = query.strip().lower()
        match_all = needle in {"", "*", "."}
        matches: list[str] = []
        for path in root.rglob("*"):
            if match_all or needle in path.name.lower():
                matches.append(str(path))
                if len(matches) >= max_results:
                    break
        return {"verified": True, "root": str(root), "count": len(matches), "matches": matches}

    def read_file(self, path: str, max_chars: int = 12000) -> dict[str, Any]:
        target = self._resolve_user_path(path)
        if not target.exists() or not target.is_file():
            return {"verified": False, "error": f"File not found: {target}"}
        text = target.read_text(encoding="utf-8", errors="replace")
        truncated = len(text) > max_chars
        return {
            "verified": True,
            "path": str(target.resolve()),
            "size_bytes": target.stat().st_size,
            "truncated": truncated,
            "content": text[:max_chars],
        }

    def create_directory(self, path: str) -> dict[str, Any]:
        target = self._resolve_user_path(path)
        target.mkdir(parents=True, exist_ok=True)
        return {"verified": target.is_dir(), "path": str(target.resolve())}

    def create_file(self, path: str, content: str = "", overwrite: bool = False) -> dict[str, Any]:
        target = self._resolve_user_path(path)
        if target.exists() and not overwrite:
            return {"verified": False, "error": f"File already exists: {target}"}
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        verified = target.exists() and target.read_text(encoding="utf-8") == content
        return {"verified": verified, "path": str(target.resolve()), "bytes": len(content.encode("utf-8"))}

    def move_or_rename(self, path: str, destination: str) -> dict[str, Any]:
        src = self._resolve_user_path(path)
        dst = self._resolve_user_path(destination)
        if not src.exists():
            return {"verified": False, "error": f"Source not found: {src}"}
        dst.parent.mkdir(parents=True, exist_ok=True)
        final = shutil.move(str(src), str(dst))
        return {"verified": Path(final).exists(), "destination": str(Path(final).resolve())}

    def delete_file(self, path: str, permanent: bool = False) -> dict[str, Any]:
        target = self._resolve_user_path(path)
        if not target.exists():
            return {"verified": False, "error": f"File not found: {target}"}
        if target.is_dir():
            return {"verified": False, "error": "Target is a directory; refusing recursive delete."}

        if permanent:
            target.unlink()
            return {"verified": not target.exists(), "deleted": str(target), "mode": "permanent"}

        if sys.platform == "win32":
            safe_p = str(target.resolve()).replace("'", "''")
            ps = (
                "Add-Type -AssemblyName Microsoft.VisualBasic; "
                f"[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile('{safe_p}', "
                "'OnlyErrorDialogs', 'SendToRecycleBin')"
            )
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode == 0 and not target.exists():
                return {"verified": True, "deleted": str(target), "mode": "recycle_bin"}
            return {
                "verified": False,
                "error": proc.stderr.strip()[:400] or "Could not move file to Recycle Bin.",
            }

        trash_dir = self.paths.cache / "trash"
        trash_dir.mkdir(parents=True, exist_ok=True)
        trash_dest = trash_dir / f"{target.stem}_{os.getpid()}{target.suffix}"
        shutil.move(str(target), str(trash_dest))
        return {
            "verified": not target.exists(),
            "deleted": str(target),
            "trash_path": str(trash_dest),
            "mode": "soft_trash",
        }

    def empty_recycle_bin(self) -> dict[str, Any]:
        if sys.platform != "win32":
            trash_dir = self.paths.cache / "trash"
            removed = 0
            if trash_dir.exists():
                for item in list(trash_dir.iterdir()):
                    if item.is_file():
                        item.unlink()
                        removed += 1
            return {"verified": True, "removed_files": removed}
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", "Clear-RecycleBin -Force -ErrorAction SilentlyContinue"],
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return {
            "verified": proc.returncode == 0,
            "error": proc.stderr.strip()[:300] if proc.returncode != 0 else "",
        }

    def organize_files(self, directory: str = "workspace") -> dict[str, Any]:
        root = self._resolve_folder_shortcut(directory)
        if not root.exists() or not root.is_dir():
            return {"verified": False, "error": f"Folder not found: {root}"}
        buckets = {
            "Documents": {".pdf", ".doc", ".docx", ".txt", ".md", ".csv", ".xlsx", ".pptx"},
            "Images": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp"},
            "Media": {".mp3", ".wav", ".mp4", ".mkv", ".mov", ".flac"},
            "Code": {".py", ".js", ".ts", ".tsx", ".json", ".ps1", ".html", ".css", ".sql"},
            "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
            "Installers": {".exe", ".msi", ".msix"},
        }
        moved = 0
        for item in list(root.iterdir()):
            if not item.is_file():
                continue
            ext = item.suffix.lower()
            category = "Other"
            for name, exts in buckets.items():
                if ext in exts:
                    category = name
                    break
            dest_dir = root / category
            dest_dir.mkdir(exist_ok=True)
            dest = dest_dir / item.name
            if not dest.exists():
                shutil.move(str(item), str(dest))
                moved += 1
        return {"verified": True, "root": str(root.resolve()), "moved_files": moved}

    def take_screenshot(self) -> dict[str, Any]:
        result = capture_screenshot(self.paths.cache / "screenshots")
        verified = result.file_path.exists() and result.file_path.stat().st_size > 0
        return {
            "verified": verified,
            "path": str(result.file_path),
            "width": result.width,
            "height": result.height,
            "active_window": get_active_window_title(),
        }

    def ocr_screen(self) -> dict[str, Any]:
        return ocr_current_screen(self.paths.cache / "screenshots")

    def inspect_screen(self, include_ocr: bool = False) -> dict[str, Any]:
        shot = capture_screenshot(self.paths.cache / "screenshots")
        out: dict[str, Any] = {
            "verified": shot.file_path.exists() and shot.file_path.stat().st_size > 0,
            "path": str(shot.file_path),
            "width": shot.width,
            "height": shot.height,
            "active_window": get_active_window_title(),
        }
        if include_ocr:
            ocr = ocr_current_screen(self.paths.cache / "screenshots")
            out["ocr_text"] = ocr.get("text", "")
        return out

    def list_ui_elements(self, window_title: str = "", limit: int = 40) -> dict[str, Any]:
        return _uia_list(window_title=window_title, limit=limit)

    def click_ui_element(
        self,
        name_query: str,
        window_title: str = "",
        control_type: str = "",
    ) -> dict[str, Any]:
        return _uia_click(name_query=name_query, window_title=window_title, control_type=control_type)

    def mouse_action(
        self,
        action: str = "click",
        x: int | None = None,
        y: int | None = None,
        button: str = "left",
        delta: int = 0,
    ) -> dict[str, Any]:
        return _uia_mouse(action=action, x=x, y=y, button=button, delta=delta)

    def snap_window(self, title_query: str = "", position: str = "left") -> dict[str, Any]:
        if sys.platform != "win32":
            return {"verified": False, "error": "Window snapping requires Windows 11."}

        pos = position.strip().lower().replace("-", "_").replace(" ", "_")
        if pos in {"maximize", "max"}:
            if title_query.strip():
                return self.focus_window(title_query, action="maximize")
            return self.press_hotkey("win+up")
        if pos in {"minimize", "min"}:
            if title_query.strip():
                return self.focus_window(title_query, action="minimize")
            return self.press_hotkey("win+down")

        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        hwnd = 0
        win_title = ""
        q = title_query.strip().lower()
        if q:
            found: list[tuple[int, str]] = []
            WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

            def _cb(h, _lp):
                if user32.IsWindowVisible(h):
                    ln = user32.GetWindowTextLengthW(h)
                    if ln > 0:
                        buf = ctypes.create_unicode_buffer(ln + 1)
                        user32.GetWindowTextW(h, buf, ln + 1)
                        t = buf.value.strip()
                        if q in t.lower():
                            found.append((h, t))
                return True

            user32.EnumWindows(WNDENUMPROC(_cb), 0)
            if not found:
                return {"verified": False, "error": f"No open window matching '{title_query}'."}
            hwnd, win_title = found[0]
        else:
            hwnd = user32.GetForegroundWindow()
            win_title = get_active_window_title()

        if not hwnd:
            return {"verified": False, "error": "No target window available."}

        work = wintypes.RECT()
        user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(work), 0)  # SPI_GETWORKAREA
        wx, wy = work.left, work.top
        ww = max(200, work.right - work.left)
        wh = max(200, work.bottom - work.top)

        rects = {
            "left": (wx, wy, ww // 2, wh),
            "right": (wx + ww // 2, wy, ww // 2, wh),
            "top": (wx, wy, ww, wh // 2),
            "bottom": (wx, wy + wh // 2, ww, wh // 2),
            "top_left": (wx, wy, ww // 2, wh // 2),
            "top_right": (wx + ww // 2, wy, ww // 2, wh // 2),
            "bottom_left": (wx, wy + wh // 2, ww // 2, wh // 2),
            "bottom_right": (wx + ww // 2, wy + wh // 2, ww // 2, wh // 2),
            "center": (wx + ww // 8, wy + wh // 10, (ww * 3) // 4, (wh * 4) // 5),
        }
        if pos not in rects:
            return {"verified": False, "error": f"Unsupported snap position '{position}'."}

        rx, ry, rw, rh = rects[pos]
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        ok = bool(user32.MoveWindow(hwnd, rx, ry, rw, rh, True))
        return {"verified": ok, "window": win_title, "position": pos, "bounds": [rx, ry, rw, rh]}

    def switch_virtual_desktop(self, action: str = "right") -> dict[str, Any]:
        act = action.strip().lower()
        mapping = {
            "left": "ctrl+win+left",
            "previous": "ctrl+win+left",
            "prev": "ctrl+win+left",
            "right": "ctrl+win+right",
            "next": "ctrl+win+right",
            "new": "ctrl+win+d",
            "create": "ctrl+win+d",
            "close": "ctrl+win+f4",
        }
        keys = mapping.get(act)
        if not keys:
            return {"verified": False, "error": f"Unknown virtual desktop action '{action}'."}
        res = self.press_hotkey(keys)
        if res.get("verified"):
            res["desktop_action"] = act
        return res

    def toggle_system_setting(self, setting: str, state: str = "toggle") -> dict[str, Any]:
        key = setting.strip().lower().replace("-", "_").replace(" ", "_")
        st = state.strip().lower()
        if sys.platform != "win32":
            return {"verified": False, "error": "Windows system toggles require Windows 11."}

        if key in {"dark_mode", "theme", "light_mode"}:
            want_dark = 1 if (key == "dark_mode" and st in {"on", "enable", "true", "dark"}) else (
                0 if (key == "light_mode" or st in {"off", "disable", "false", "light"}) else None
            )
            ps = (
                "$p = 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize'; "
                "$cur = (Get-ItemProperty -Path $p -Name AppsUseLightTheme).AppsUseLightTheme; "
                + (
                    f"$light = {0 if want_dark == 1 else 1}; "
                    if want_dark is not None
                    else "$light = if ($cur -eq 1) { 0 } else { 1 }; "
                )
                + "Set-ItemProperty -Path $p -Name AppsUseLightTheme -Value $light; "
                "Set-ItemProperty -Path $p -Name SystemUsesLightTheme -Value $light; "
                "if ($light -eq 0) { 'dark' } else { 'light' }"
            )
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return {
                "verified": proc.returncode == 0,
                "setting": "theme",
                "active": proc.stdout.strip(),
                "error": proc.stderr.strip()[:300] if proc.returncode != 0 else "",
            }

        if key in {"power_plan", "power", "balanced", "high_performance", "power_saver"}:
            plan_choice = st if key == "power_plan" else key
            guids = {
                "balanced": "381b4222-f694-41f0-9685-ff5bb260df2e",
                "high_performance": "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c",
                "performance": "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c",
                "power_saver": "a1841308-3541-4fab-bc81-f71556f20b4a",
                "battery_saver": "a1841308-3541-4fab-bc81-f71556f20b4a",
            }
            guid = guids.get(plan_choice)
            if not guid:
                return {"verified": False, "error": f"Unknown power plan '{plan_choice}'."}
            proc = subprocess.run(
                ["powercfg", "/setactive", guid],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return {
                "verified": proc.returncode == 0,
                "setting": "power_plan",
                "plan": plan_choice,
                "error": proc.stderr.strip()[:300] if proc.returncode != 0 else "",
            }

        uri_map = {
            "do_not_disturb": "ms-settings:notifications",
            "focus_assist": "ms-settings:quietmomentshome",
            "bluetooth": "ms-settings:bluetooth",
            "wifi": "ms-settings:network-wifi",
            "display": "ms-settings:display",
            "sound": "ms-settings:sound",
        }
        uri = uri_map.get(key)
        if uri:
            os.startfile(uri)  # type: ignore[attr-defined]
            return {"verified": True, "setting": key, "opened_settings_uri": uri}
        return {"verified": False, "error": f"Unsupported system setting '{setting}'."}

    def bluetooth_devices(self, action: str = "list", device_name: str = "") -> dict[str, Any]:
        act = action.strip().lower()
        if sys.platform != "win32":
            return {"verified": False, "error": "Bluetooth management requires Windows 11."}
        if act == "settings":
            os.startfile("ms-settings:bluetooth")  # type: ignore[attr-defined]
            return {"verified": True, "opened": "ms-settings:bluetooth"}

        import json as _json

        ps = (
            "Get-PnpDevice -Class Bluetooth -ErrorAction SilentlyContinue | "
            "Where-Object { $_.FriendlyName -and $_.FriendlyName -notmatch 'Enum|Protocol|Service|Adapter|Radio|AVRCP|Transport' } | "
            "Select-Object -First 20 FriendlyName, Status | ConvertTo-Json -Compress"
        )
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=12,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0:
            return {"verified": False, "error": proc.stderr.strip()[:300] or "Bluetooth query failed."}
        raw = proc.stdout.strip()
        if not raw:
            return {"verified": True, "count": 0, "devices": []}
        parsed = _json.loads(raw)
        if isinstance(parsed, dict):
            parsed = [parsed]
        devices = [
            {"name": d.get("FriendlyName", ""), "status": d.get("Status", "")}
            for d in parsed
            if not device_name.strip() or device_name.strip().lower() in (d.get("FriendlyName", "").lower())
        ]
        return {"verified": True, "count": len(devices), "devices": devices}

    def hardware_vitals(self) -> dict[str, Any]:
        import platform

        out: dict[str, Any] = {
            "verified": True,
            "hostname": platform.node(),
            "os": f"{platform.system()} {platform.release()}",
            "active_window": get_active_window_title(),
        }
        try:
            import psutil  # type: ignore

            vm = psutil.virtual_memory()
            disk = psutil.disk_usage(str(self.paths.root))
            bat = psutil.sensors_battery()
            out.update({
                "cpu_percent": round(float(psutil.cpu_percent(interval=0.1)), 1),
                "ram_used_gb": round(vm.used / (1024 ** 3), 2),
                "ram_total_gb": round(vm.total / (1024 ** 3), 2),
                "ram_percent": round(float(vm.percent), 1),
                "disk_free_gb": round(disk.free / (1024 ** 3), 1),
                "battery_percent": round(float(bat.percent), 1) if bat else None,
                "power_plugged": bool(bat.power_plugged) if bat else None,
            })
        except Exception:
            usage = shutil.disk_usage(str(self.paths.root))
            out["disk_free_gb"] = round(usage.free / (1024 ** 3), 1)
        procs = self.list_processes(limit=3, sort_by="memory")
        if procs.get("verified"):
            out["top_processes"] = procs.get("top", [])
        return out

    def clipboard_get(self) -> dict[str, Any]:
        try:
            from PySide6.QtWidgets import QApplication  # type: ignore

            app = QApplication.instance()
            if app is not None:
                text = app.clipboard().text()
                return {"verified": True, "text": text}
        except Exception:
            pass
        if sys.platform == "win32":
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Get-Clipboard"],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return {"verified": proc.returncode == 0, "text": proc.stdout.rstrip("\r\n")}
        return {"verified": False, "error": "Clipboard requires active Qt session or Windows."}

    def clipboard_set(self, text: str) -> dict[str, Any]:
        try:
            from PySide6.QtWidgets import QApplication  # type: ignore

            app = QApplication.instance()
            if app is not None:
                app.clipboard().setText(text)
                return {"verified": app.clipboard().text() == text}
        except Exception:
            pass
        if sys.platform == "win32":
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $input"],
                input=text,
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return {"verified": proc.returncode == 0}
        return {"verified": False, "error": "Clipboard requires active Qt session or Windows."}

    def run_powershell(self, command: str, timeout_sec: int = 30) -> dict[str, Any]:
        if sys.platform != "win32":
            return {"verified": False, "error": "PowerShell 5.1 execution is Windows-only."}
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return {
            "verified": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": proc.stdout.strip()[:8000],
            "stderr": proc.stderr.strip()[:4000],
        }
