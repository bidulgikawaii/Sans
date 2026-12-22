"""Build the Sans client, leaderboard, and server with PyInstaller.

Run from the project directory:
    python build.py
"""

# 클라이언트와 서버를 각각 빌드해 GUI 실행 정책과 콘솔 진단을 분리합니다.
from __future__ import annotations

import json
import os
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

from NetworkConfig import ONLINE_FILE, read_online_profile


ROOT = Path(__file__).resolve().parent
DIST_DIR = ROOT / "dist"
BUILD_DIR = ROOT / "build"
APP_NAME = "TEMU"
LEADERBOARD_NAME = "TEMU_Leaderboard"
SERVER_NAME = "TEMU_Server"
DATA_DIRECTORIES = ("Image", "Font", "Sound")


def pyinstaller_data_arg(directory: str) -> str:
    """Return a platform-correct PyInstaller --add-data argument."""
    return f"{ROOT / directory}{os.pathsep}{directory}"


def ensure_required_paths() -> None:
    required = [
        ROOT / "TheTest.py",
        ROOT / "LeaderboardClient.py",
        ROOT / "Server.py",
    ]
    required.extend(ROOT / directory for directory in DATA_DIRECTORIES)
    missing = [str(path.relative_to(ROOT)) for path in required if not path.exists()]
    if missing:
        raise FileNotFoundError("Missing build input: " + ", ".join(missing))


def ensure_pyinstaller_available() -> None:
    if find_spec("PyInstaller") is None:
        raise ModuleNotFoundError(
            f"PyInstaller is not installed for {sys.executable}. "
            f'Install it with: "{sys.executable}" -m pip install pyinstaller'
        )


def ensure_no_server_secret(destination: Path) -> None:
    secret_file = destination / "admin.private.json"
    if secret_file.exists():
        raise FileExistsError(
            "서버 비밀 파일을 보존하려면 빌드 전에 안전한 곳으로 옮기세요. "
            f"빌드 후 서버 EXE 옆에 다시 복사하세요: {secret_file}"
        )


def run_pyinstaller(entry_point: str, name: str, windowed: bool) -> None:
    standalone = name == LEADERBOARD_NAME
    destination = DIST_DIR / name
    ensure_no_server_secret(destination)
    profile = read_online_profile()
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile" if standalone else "--onedir",
        "--name",
        name,
        "--distpath",
        str(destination if standalone else DIST_DIR),
        "--workpath",
        str(BUILD_DIR / name),
        "--specpath",
        str(BUILD_DIR),
        "--paths",
        str(ROOT),
    ]
    if windowed:
        command.append("--windowed")
    else:
        command.append("--console")

    directories = ("Font",) if standalone else DATA_DIRECTORIES
    for directory in directories:
        command.extend(("--add-data", pyinstaller_data_arg(directory)))

    command.append(str(ROOT / entry_point))
    print("Running:", " ".join(command))
    subprocess.run(command, cwd=ROOT, check=True)
    if profile:
        (destination / ONLINE_FILE.name).write_text(json.dumps(profile, indent=2), encoding="utf-8")


def main() -> int:
    try:
        ensure_pyinstaller_available()
        ensure_required_paths()
        ensure_no_server_secret(DIST_DIR / SERVER_NAME)
        run_pyinstaller("TheTest.py", APP_NAME, windowed=True)
        run_pyinstaller(
            "LeaderboardClient.py",
            LEADERBOARD_NAME,
            windowed=True,
        )
        run_pyinstaller("Server.py", SERVER_NAME, windowed=False)
    except FileExistsError as error:
        print(f"Build failed: {error}", file=sys.stderr)
        return 1
    except FileNotFoundError as error:
        print(f"Build failed: {error}", file=sys.stderr)
        return 1
    except ModuleNotFoundError as error:
        print(f"Build failed: {error}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as error:
        print(f"PyInstaller failed with exit code {error.returncode}.", file=sys.stderr)
        return error.returncode or 1

    print()
    print(f"Client: {DIST_DIR / APP_NAME / (APP_NAME + '.exe')}")
    print(
        "Leaderboard: "
        f"{DIST_DIR / LEADERBOARD_NAME / (LEADERBOARD_NAME + '.exe')}"
    )
    print(f"Server: {DIST_DIR / SERVER_NAME / (SERVER_NAME + '.exe')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
