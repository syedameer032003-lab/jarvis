"""Developer intelligence skill for repository inspection, building, testing, and Android/WSA verification."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.paths import AppPaths

GITHUB_URL_RE = re.compile(r"^https://github\.com/[\w\.-]+/[\w\.-]+(?:\.git)?/?$")


@dataclass(frozen=True)
class RepoInspection:
    repo_dir: Path
    framework: str
    build_system: str
    has_tests: bool
    is_android: bool
    detected_files: list[str]


class DeveloperIntelligenceSkill:
    """Safely inspects, checkpoints, builds, and tests software repositories in the JARVIS workspace."""

    def __init__(self, paths: AppPaths) -> None:
        self.paths = paths
        self.repos_root = paths.workspace / "repos"
        self.repos_root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def validate_github_url(url: str) -> bool:
        return bool(GITHUB_URL_RE.match(url.strip()))

    def clone_repository(self, repo_url: str) -> dict[str, Any]:
        cleaned = repo_url.strip().rstrip("/")
        if not self.validate_github_url(cleaned):
            return {
                "verified": False,
                "error": "Only HTTPS GitHub repository URLs (https://github.com/owner/repo) are permitted.",
            }
        if not shutil.which("git"):
            return {"verified": False, "error": "Git is not installed on PATH."}

        repo_name = cleaned.split("/")[-1].removesuffix(".git")
        dest = self.repos_root / repo_name
        if dest.exists() and (dest / ".git").exists():
            proc = subprocess.run(
                ["git", "-C", str(dest), "status", "--porcelain"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            return {
                "verified": proc.returncode == 0,
                "repo_dir": str(dest),
                "existing": True,
                "dirty": bool(proc.stdout.strip()),
            }

        proc = subprocess.run(
            ["git", "clone", "--depth", "1", cleaned, str(dest)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        return {
            "verified": proc.returncode == 0 and (dest / ".git").exists(),
            "repo_dir": str(dest),
            "stdout": proc.stdout.strip(),
            "error": proc.stderr.strip() if proc.returncode != 0 else "",
        }

    def create_git_checkpoint(self, repo_dir: str, message: str = "JARVIS checkpoint") -> dict[str, Any]:
        target = Path(repo_dir).resolve()
        if not (target / ".git").exists():
            return {"verified": False, "error": "Not a Git repository."}
        rev = subprocess.run(
            ["git", "-C", str(target), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return {
            "verified": rev.returncode == 0,
            "head_commit": rev.stdout.strip(),
            "note": message,
        }

    def inspect_project(self, repo_dir: str) -> RepoInspection:
        root = Path(repo_dir).resolve()
        files = [p.name for p in root.iterdir()] if root.exists() else []
        is_android = (root / "gradlew").exists() or (root / "gradlew.bat").exists() or (root / "app" / "build.gradle").exists() or (root / "app" / "build.gradle.kts").exists()

        if is_android:
            framework = "Android"
            build_system = "Gradle"
        elif (root / "pyproject.toml").exists() or (root / "requirements.txt").exists():
            framework = "Python"
            build_system = "pip/pytest"
        elif (root / "package.json").exists():
            framework = "Node.js / TypeScript"
            build_system = "npm"
        elif (root / "Cargo.toml").exists():
            framework = "Rust"
            build_system = "cargo"
        else:
            framework = "Unknown"
            build_system = "Manual"

        has_tests = any(
            (root / candidate).exists() for candidate in ("tests", "test", "__tests__")
        )
        if not has_tests and (root / "package.json").exists():
            try:
                pkg = json.loads((root / "package.json").read_text(encoding="utf-8"))
                has_tests = "test" in pkg.get("scripts", {})
            except Exception:
                pass

        return RepoInspection(
            repo_dir=root,
            framework=framework,
            build_system=build_system,
            has_tests=has_tests,
            is_android=is_android,
            detected_files=sorted(files),
        )

    def check_android_toolchain(self) -> dict[str, Any]:
        adb_path = shutil.which("adb")
        devices: list[str] = []
        if adb_path:
            proc = subprocess.run([adb_path, "devices"], capture_output=True, text=True, timeout=10)
            for line in proc.stdout.splitlines()[1:]:
                if line.strip() and "device" in line:
                    devices.append(line.strip())
        return {
            "adb_available": bool(adb_path),
            "adb_path": adb_path or "",
            "connected_devices": devices,
        }
