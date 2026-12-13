"""Logging configuration with secret redaction and crash diagnostics."""
from __future__ import annotations

import logging
import re
import sys
import traceback
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .paths import AppPaths

_SECRET_PATTERNS = [
    re.compile(r"(AIza[0-9A-Za-z\-_]{20,})"),
    re.compile(r"(Bearer\s+[0-9A-Za-z\-_\.]{12,})", re.IGNORECASE),
    re.compile(r"(api[_-]?key\s*[=:]\s*['\"]?)([^'\"\s,}]+)", re.IGNORECASE),
]


def redact_secrets(text: str) -> str:
    masked = text
    masked = _SECRET_PATTERNS[0].sub("[REDACTED_API_KEY]", masked)
    masked = _SECRET_PATTERNS[1].sub("Bearer [REDACTED_TOKEN]", masked)
    masked = _SECRET_PATTERNS[2].sub(r"\1[REDACTED]", masked)
    return masked


class SecretRedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg)
        if record.args:
            safe_args = []
            for arg in record.args if isinstance(record.args, tuple) else (record.args,):
                safe_args.append(redact_secrets(arg) if isinstance(arg, str) else arg)
            record.args = tuple(safe_args)
        return True


def configure_logging(paths: AppPaths, level: str = "INFO") -> Path:
    paths.logs.mkdir(parents=True, exist_ok=True)
    log_file = paths.logs / "jarvis.log"

    root_logger = logging.getLogger("jarvis")
    root_logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    root_logger.handlers.clear()

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        log_file, maxBytes=2 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(SecretRedactingFilter())

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    console_handler.addFilter(SecretRedactingFilter())

    root_logger.addHandler(file_handler)
    root_logger.addHandler(console_handler)
    return log_file


def write_crash_report(
    paths: AppPaths,
    exc_type: type[BaseException],
    exc_value: BaseException,
    exc_tb: object,
) -> Path:
    paths.logs.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    report_path = paths.logs / f"crash_{stamp}.log"
    trace_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    report_path.write_text(redact_secrets(trace_text), encoding="utf-8")
    return report_path


def install_crash_hook(paths: AppPaths) -> None:
    logger = logging.getLogger("jarvis.crash")

    def _hook(exc_type: type[BaseException], exc_value: BaseException, exc_tb: object) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        report_path = write_crash_report(paths, exc_type, exc_value, exc_tb)
        logger.critical("Unhandled exception captured; crash report written to %s", report_path)
        sys.__excepthook__(exc_type, exc_value, exc_tb)

    sys.excepthook = _hook
