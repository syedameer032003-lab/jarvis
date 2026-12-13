"""Resource and persistent user-data path resolution for source and PyInstaller frozen builds."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


def get_resource_root() -> Path:
    """Return the root directory containing bundled read-only application assets."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parent.parent


def get_resource_path(*parts: str) -> Path:
    """Resolve a path inside the bundled application resources."""
    return get_resource_root().joinpath(*parts)


def resolve_user_data_root() -> Path:
    """Resolve persistent per-user data directory outside temporary extraction folders.

    On Windows 11, resolves to %LOCALAPPDATA%\\JARVIS.
    Honors JARVIS_DATA_DIR for isolated testing.
    """
    override = os.environ.get("JARVIS_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()

    if sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app_data:
            return Path(local_app_data) / "JARVIS"
        return Path.home() / "AppData" / "Local" / "JARVIS"

    xdg_data = os.environ.get("XDG_DATA_HOME", "").strip()
    if xdg_data:
        return Path(xdg_data) / "JARVIS"
    return Path.home() / ".local" / "share" / "JARVIS"


@dataclass(frozen=True)
class AppPaths:
    root: Path
    config: Path
    database: Path
    conversations: Path
    memory: Path
    logs: Path
    cache: Path
    models: Path
    backups: Path
    workspace: Path

    def ensure_all(self) -> "AppPaths":
        for folder in (
            self.root,
            self.config,
            self.database,
            self.conversations,
            self.memory,
            self.logs,
            self.cache,
            self.models,
            self.backups,
            self.workspace,
        ):
            folder.mkdir(parents=True, exist_ok=True)
        return self


def get_app_paths(create: bool = True) -> AppPaths:
    root = resolve_user_data_root()
    paths = AppPaths(
        root=root,
        config=root / "config",
        database=root / "database",
        conversations=root / "conversations",
        memory=root / "memory",
        logs=root / "logs",
        cache=root / "cache",
        models=root / "models",
        backups=root / "backups",
        workspace=root / "workspace",
    )
    if create:
        paths.ensure_all()
    return paths
