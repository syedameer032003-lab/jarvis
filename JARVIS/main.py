"""JARVIS Desktop Assistant Entry Point."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from core.assistant import JarvisController
from core.logging_setup import configure_logging, install_crash_hook
from core.paths import get_app_paths
from core.single_instance import SingleInstanceGuard
from core.startup import StartupManager


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="PROJECT JARVIS Native Desktop Assistant")
    parser.add_argument(
        "--minimized",
        action="store_true",
        help="Start minimized to the system tray (used by Windows login startup).",
    )
    parser.add_argument(
        "--check-env",
        action="store_true",
        help="Run non-GUI environment & subsystem health diagnostics and exit.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    paths = get_app_paths(create=True)
    configure_logging(paths)
    install_crash_hook(paths)

    if args.check_env:
        controller = JarvisController(paths)
        snap = controller.router.status_snapshot()
        print(f"Data root: {paths.root}")
        print(f"Ollama: {snap['ollama'].available} ({snap['ollama'].detail})")
        print(f"Gemini: {snap['gemini'].available} ({snap['gemini'].detail})")
        controller.shutdown()
        return 0

    guard = SingleInstanceGuard()
    if not guard.acquire(lock_dir=paths.cache):
        guard.signal_existing_instance()
        return 0

    startup_mgr = StartupManager()
    controller = JarvisController(paths, startup_manager=startup_mgr)

    try:
        from interface.main_window import launch_desktop_app

        start_min = args.minimized or controller.settings.ui.start_minimized
        # Sync Windows startup entry only after core initialization succeeds
        startup_mgr.sync(
            enabled=controller.settings.ui.launch_at_startup,
            minimized=controller.settings.ui.start_minimized,
        )
        return launch_desktop_app(controller, start_minimized=start_min, instance_guard=guard)
    finally:
        guard.release()


if __name__ == "__main__":
    raise SystemExit(main())
