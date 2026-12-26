"""Программа для Windows: своё окно вместо консоли и браузера.

Сервер работает внутри этого процесса и принимает запросы только с этого компьютера. Окно рисует
Microsoft Edge, который есть в Windows 10 и 11: без адресной строки и с отдельным профилем.
Закрыли окно, программа остановилась. Данные лежат в папке пользователя и не удаляются вместе с программой.

ObjectMap.exe                   открыть программу
ObjectMap.exe копия.zip         вернуть копию; прежние данные откладываются в соседнюю папку
ObjectMap.exe --no-window       только сервер, для проверки установленной программы; порт задаёт --port=8000
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from threading import Thread

import uvicorn

from . import cli
from .config import Settings
from .main import app_version, create_app

PORT = 8000
TITLE = "ObjectMap"
WINDOW_WAIT = 180  # секунд до первого окна: на занятом компьютере Edge открывается долго
QUESTION, WARNING = 0x24, 0x30  # значки и кнопки MessageBox: «Да/Нет» и «ОК»


def home() -> Path:
    base = os.environ.get("OBJECTMAP_HOME") or os.path.join(os.environ.get("LOCALAPPDATA") or str(Path.home()), "ObjectMap")
    return Path(base)


def settings_in(folder: Path) -> Settings:
    data = folder / "data"
    return Settings(database_url=f"sqlite:///{(data / 'objectmap.sqlite3').as_posix()}", media_dir=data / "media")


def tell(text: str, kind: int = WARNING) -> bool:
    """Окно с сообщением. True, если человек нажал «Да» или «ОК»."""
    print(text, flush=True)
    if sys.platform != "win32" or os.environ.get("OBJECTMAP_HOME"):
        return True
    import ctypes

    return ctypes.windll.user32.MessageBoxW(None, text, TITLE, kind) in (1, 6)


def edge() -> str | None:
    folders = (os.environ.get(name) for name in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"))
    places = (Path(f) / "Microsoft/Edge/Application/msedge.exe" for f in folders if f)
    return next((str(p) for p in places if p.is_file()), None)


def windows() -> set[int]:
    """Открытые окна ObjectMap. Окно самого Edge с такой же вкладкой не считается: его заголовок кончается на «Edge»."""
    if sys.platform != "win32":
        return set()
    import ctypes
    from ctypes import wintypes

    user = ctypes.windll.user32
    found: set[int] = set()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(handle: int, _: int) -> bool:
        title, kind = ctypes.create_unicode_buffer(200), ctypes.create_unicode_buffer(100)
        user.GetWindowTextW(handle, title, 200)
        user.GetClassNameW(handle, kind, 100)
        ours = title.value.startswith(TITLE) and not title.value.endswith("Edge")
        if ours and kind.value.startswith("Chrome_WidgetWin") and user.IsWindowVisible(handle):
            found.add(handle)
        return True

    user.EnumWindows(visit, 0)
    return found


def is_open(window: int) -> bool:
    """Заголовок при обновлении страницы на миг меняется, поэтому открытое окно узнаётся по номеру."""
    if sys.platform != "win32":
        return False
    import ctypes

    return bool(ctypes.windll.user32.IsWindow(window) and ctypes.windll.user32.IsWindowVisible(window))


def show(port: int, folder: Path) -> None:
    """Показать окно и вернуться, когда его закроют.

    Ждать конца процесса Edge нельзя: на занятом компьютере он остаётся в памяти ещё несколько минут.
    """
    url = f"http://127.0.0.1:{port}/"
    browser = edge()
    if browser:
        options = [f"--app={url}", f"--user-data-dir={folder / 'window'}", "--window-size=1440,920", "--no-first-run"]
        extra = ["--no-default-browser-check", "--disable-background-mode", "--disable-sync", "--disable-features=Translate"]
        others = windows()
        process = subprocess.Popen([browser, *options, *extra])
        handed, patience = False, time.monotonic() + WINDOW_WAIT
        while time.monotonic() < patience:
            ours = windows() - others
            while ours:  # второй запуск открывает ещё одно окно этой же программы
                time.sleep(0.5)
                ours = {w for w in ours | (windows() - others) if is_open(w)}
                if not ours:
                    return
            if process.poll() is not None and not handed:  # окно передано уже работающему Edge и вот-вот появится
                handed, patience = True, time.monotonic() + 15
            time.sleep(0.2)
    webbrowser.open(url)
    tell("ObjectMap открыт в браузере и работает, пока открыто это сообщение.\n\nНажмите «ОК», чтобы остановить программу.")


def running(folder: Path) -> int | None:
    """Порт уже работающей программы с этой же папкой данных."""
    try:
        port = int(json.loads((folder / "running.json").read_text(encoding="utf-8"))["port"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return port if cli._health(port) else None


def bring_back(archive: Path, folder: Path) -> bool:
    """Вернуть копию. Прежние данные не удаляются, а переименовываются."""
    if not tell(f"Вернуть данные из копии {archive.name}?\n\nНынешние данные останутся в соседней папке.", QUESTION):
        return False
    data, aside = folder / "data", folder / f"data-{datetime.now():%Y-%m-%d-%H%M%S}"
    if data.exists():
        data.rename(aside)
    try:
        cli.restore(settings_in(folder), archive)
    except (SystemExit, Exception) as exc:  # чужой или повреждённый архив ломается по-разному
        if data.exists():
            data.rename(folder / f"{aside.name}-failed")
        if aside.exists():
            aside.rename(data)
        tell(f"Вернуть копию не удалось, данные остались прежними.\n\n{exc}")
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    folder = home()
    folder.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None or getattr(sys, "frozen", False):
        # У программы без консоли нет вывода, а сведения об ошибке нужны.
        sys.stdout = sys.stderr = (folder / "log.txt").open("w", encoding="utf-8", buffering=1)
    archive = next((Path(a) for a in args if a.lower().endswith(".zip")), None)
    port = running(folder)
    if port:
        if archive:
            tell("Сначала закройте ObjectMap, затем верните копию.")
            return 1
        browser = edge()
        if browser:
            subprocess.Popen([browser, f"--app=http://127.0.0.1:{port}/", f"--user-data-dir={folder / 'window'}"])
        else:
            webbrowser.open(f"http://127.0.0.1:{port}/")
        return 0
    if archive and not bring_back(archive, folder):
        return 1

    settings = settings_in(folder)
    settings.media_dir.mkdir(parents=True, exist_ok=True)
    first = next((int(a.partition("=")[2]) for a in args if a.startswith("--port=")), PORT)
    port = next((p for p in range(first, first + 20) if not cli._busy(p)), 0)
    if not port:
        tell("Не нашлось свободного порта. Закройте другие программы и запустите ObjectMap ещё раз.")
        return 1
    cli._copy_today(settings)  # до запуска: новая версия программы может обновить базу
    Thread(target=cli._copy_every_day, args=(settings,), daemon=True).start()
    app = create_app(Settings(database_url=settings.database_url, media_dir=settings.media_dir, port=port))
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, proxy_headers=False, log_config=None, timeout_graceful_shutdown=5)
    )
    work = Thread(target=server.run)
    work.start()
    while work.is_alive() and not cli._health(port):
        time.sleep(0.1)
    if not work.is_alive():
        tell(f"Программа не запустилась. Подробности в файле {folder / 'log.txt'}")
        return 1
    mark = folder / "running.json"
    mark.write_text(json.dumps({"port": port, "version": app_version()}), encoding="utf-8")
    try:
        if "--no-window" in args:
            work.join()
        else:
            show(port, folder)
    finally:
        mark.unlink(missing_ok=True)
        server.should_exit = True
        work.join(15)
    return 0


if __name__ == "__main__":
    sys.exit(main())
