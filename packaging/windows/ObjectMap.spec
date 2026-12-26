# Сборка программы: pyinstaller packaging/windows/ObjectMap.spec, результат в dist/ObjectMap.
# Нужен установленный пакет с дополнениями scan и vision и собранный интерфейс.
import importlib.util
import sys
import tomllib
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_delvewheel_libs_directory, collect_submodules, copy_metadata

root = Path(SPECPATH).parents[1]
version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
package = Path(importlib.util.find_spec("objectmap").origin).parent


def about_file():
    """Сведения для окна «Свойства» в Windows."""
    if sys.platform != "win32":
        return None
    from PyInstaller.utils.win32 import versioninfo as v

    numbers = (*(int(part) for part in version.split("rc")[0].split(".")), 0)
    about = {
        "CompanyName": "Сухарев Александр Алексеевич",
        "FileDescription": "ObjectMap AI",
        "FileVersion": version,
        "LegalCopyright": "© 2026 Сухарев Александр Алексеевич. Все права защищены",
        "ProductName": "ObjectMap AI",
        "ProductVersion": version,
    }
    texts = v.StringTable("041904B0", [v.StringStruct(k, t) for k, t in about.items()])
    kids = [v.StringFileInfo([texts]), v.VarFileInfo([v.VarStruct("Translation", [0x0419, 1200])])]
    return v.VSVersionInfo(ffi=v.FixedFileInfo(filevers=numbers, prodvers=numbers), kids=kids)


# Декодер меток собран для общего интерфейса Python (python3.dll), а его библиотека C++ лежит рядом с пакетом.
libraries = collect_delvewheel_libs_directory("zxingcpp", "zxing_cpp.libs")[1]
if sys.platform == "win32":
    libraries.append((str(Path(sys.base_prefix) / "python3.dll"), "."))

work = Analysis(
    [str(root / "packaging/windows/program.py")],
    binaries=libraries,
    datas=[
        (str(package / "studio"), "objectmap/studio"),
        # Alembic читает миграции как файлы, а AnyIO читает собственный исходный текст.
        (str(package / "migrations"), "objectmap/migrations"),
        *collect_data_files("anyio", include_py_files=True),
        *copy_metadata("objectmap-ai"),
        *copy_metadata("zxing-cpp"),
        *copy_metadata("opentelemetry-api"),
        (str(root / "LICENSE"), "."),
        (str(root / "THIRD_PARTY_NOTICES.md"), "."),
    ],
    hiddenimports=["zxingcpp", "zxingcpp.zxingcpp", "cv2", "sqlite3", "logging.config", *collect_submodules("anyio"), *collect_submodules("uvicorn")],
    excludes=["tkinter", "pytest", "psycopg", "psycopg_binary", "mypy"],
)
EXE_NAME = "ObjectMap"
exe = EXE(
    PYZ(work.pure), work.scripts, [], exclude_binaries=True, name=EXE_NAME, console=False, version=about_file(),
    icon=str(root / "packaging/windows/objectmap.ico"),
)
COLLECT(exe, work.binaries, work.datas, name=EXE_NAME)
