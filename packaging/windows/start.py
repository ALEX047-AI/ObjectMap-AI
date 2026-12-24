"""Запуск ObjectMap из папки версии: установить пакет рядом, открыть страницу в браузере.

Работает только внутри папки версии: программа в program, база и изображения в data.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import venv
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PROGRAM, DATA = ROOT / "program", ROOT / "data"
MARK = PROGRAM / "installed.txt"


def selection(allowed: bool) -> None:
    """Выделение мышью в этом окне. Пока оно идёт, Windows останавливает вывод, и программа замирает от одного щелчка."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    system = ctypes.WinDLL("kernel32", use_last_error=True)
    system.GetStdHandle.restype = wintypes.HANDLE
    window, mode = wintypes.HANDLE(system.GetStdHandle(-10)), wintypes.DWORD()  # -10: ввод этого окна
    if system.GetConsoleMode(window, ctypes.byref(mode)):  # не окно, а файл или канал: менять нечего
        quick_edit, extended = 0x40, 0x80
        system.SetConsoleMode(window, (mode.value | quick_edit if allowed else mode.value & ~quick_edit) | extended)


def install(wheel: Path) -> Path:
    """Вернуть Python установленной программы. Повторная установка нужна только для другого пакета."""
    python = PROGRAM / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    if python.exists() and MARK.exists() and MARK.read_text(encoding="utf-8") == digest:
        return python
    print("Первый запуск: устанавливаю программу в папку program.", flush=True)
    print("Нужен интернет. Это занимает несколько минут, на медленном диске дольше.", flush=True)
    MARK.unlink(missing_ok=True)
    venv.create(PROGRAM, with_pip=True, clear=False)
    pip = [str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check"]
    subprocess.run([*pip, f"{wheel}[scan,vision]"], check=True)
    # Версия могла не измениться при новой сборке, поэтому сам пакет ставится заново всегда.
    subprocess.run([*pip, "--force-reinstall", "--no-deps", str(wheel)], check=True)
    MARK.write_text(digest, encoding="utf-8")
    return python


def main() -> int:
    wheels = sorted(HERE.glob("objectmap_ai-*.whl"))
    if len(wheels) != 1:
        print(f"В папке {HERE} должен лежать один файл objectmap_ai-*.whl. Распакуйте архив версии заново.")
        return 1
    selection(allowed=False)
    try:
        return start(wheels[0])
    finally:
        selection(allowed=True)


def start(wheel: Path) -> int:
    try:
        python = install(wheel)
    except (subprocess.CalledProcessError, OSError) as exc:
        print(f"Установить программу не удалось: {exc}\nПроверьте интернет и запустите файл ещё раз.")
        return 1
    DATA.mkdir(exist_ok=True)
    env = {
        **os.environ,
        "OBJECTMAP_DATABASE_URL": f"sqlite:///{(DATA / 'objectmap.sqlite3').as_posix()}",
        "OBJECTMAP_MEDIA_DIR": str(DATA / "media"),
    }
    command = [str(python), "-c", "from objectmap.cli import main; raise SystemExit(main())", "serve", "--open"]
    try:
        return subprocess.run(command, env=env, cwd=DATA).returncode
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
