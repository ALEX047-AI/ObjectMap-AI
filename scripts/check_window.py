"""Проверка собранной программы вместе с окном. Только Windows: python scripts/check_window.py путь\\к\\ObjectMap.exe снимок.png

Программа открывается на новой временной папке данных, окно находится по заголовку, снимается и закрывается.
После закрытия окна программа должна остановиться сама.
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path

from PIL import ImageGrab


def wait(what: str, ready: Callable[[], object], seconds: int = 90) -> object:
    for _ in range(seconds * 2):
        value = ready()
        if value:
            return value
        time.sleep(0.5)
    raise SystemExit(f"Не дождались: {what}")


def windows() -> list[int]:
    """Видимые окна с заголовком ObjectMap."""
    user = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(handle: int, _: int) -> bool:
        title = ctypes.create_unicode_buffer(200)
        user.GetWindowTextW(handle, title, 200)
        if user.IsWindowVisible(handle) and title.value.startswith("ObjectMap"):
            found.append(handle)
        return True

    user.EnumWindows(visit, 0)
    return found


def main() -> int:
    program, picture = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
    others = windows()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        env = {**os.environ, "OBJECTMAP_HOME": folder}
        started = time.monotonic()
        process = subprocess.Popen([str(program)], env=env)
        mark = Path(folder, "running.json")
        wait("запуск программы", mark.is_file)
        port = json.loads(mark.read_text(encoding="utf-8"))["port"]
        handle = wait("окно программы", lambda: next((w for w in windows() if w not in others), 0))
        print(f"Окно открылось за {time.monotonic() - started:.1f} с, порт {port}")
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v1/health", timeout=10) as reply:
            print(reply.read().decode())
        time.sleep(6)
        picture.parent.mkdir(parents=True, exist_ok=True)
        ImageGrab.grab().save(picture)
        assert process.poll() is None, "программа остановилась раньше окна"
        ctypes.windll.user32.PostMessageW(wintypes.HWND(handle), 0x10, 0, 0)  # WM_CLOSE, как крестик
        closed = time.monotonic()
        code = process.wait(40)
        print(f"После закрытия окна программа остановилась за {time.monotonic() - closed:.1f} с, код {code}")
        return code


if __name__ == "__main__":
    raise SystemExit(main())
